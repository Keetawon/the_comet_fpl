"""Private, same-origin, single-operator console. Public dashboard never mounts these routes."""

import base64
import json
import os
import secrets
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from . import assets, metrics, render
from .config import ROOT, Settings
from .engine import Engine
from .sources import Json, utc
from .store import connect, event, image, migrate, setting
from .worker import worker


def summary(engine: Engine) -> Json:
    db = engine.db
    cfg = engine.cfg
    jobs = []
    for j in db.execute(
        "SELECT * FROM jobs WHERE scope=? ORDER BY kickoff DESC LIMIT 150", (cfg.scope,)
    ):
        v = engine.version(j) if j["version"] else None
        ms = json.loads(v["facts"] if v else j["fixtures"])
        # Keep the administrator response bounded. No complete input records in the browser.
        for m in ms:
            for side in ("home", "away"):
                t = m[side]
                t.pop("history", None)
                for player in t.get("players", []) + t.get("candidates", []):
                    player.pop("appearances", None)
        post = db.execute("SELECT * FROM posts WHERE job=?", (j["id"],)).fetchone()
        jobs.append(
            {
                **{
                    k: j[k]
                    for k in (
                        "id",
                        "version",
                        "state",
                        "kickoff",
                        "due",
                        "attempts",
                        "error",
                        "stage",
                    )
                },
                "matches": ms,
                "checked_official_at": json.loads(j["fixtures"])[0]["official_at"],
                "images": ["/api/image/" + h for h in json.loads(v["images"])] if v else [],
                "caption": v["caption"] if v else "",
                "options": json.loads(j["options"]),
                "blocks": sorted({s for m in ms for s in m["blocks"]}),
                "warnings": sorted({s for m in ms for s in m["warnings"]}),
                "receipt": json.loads(post["receipt"]) if post else None,
                "published": post["published"] if post else None,
            }
        )
    usage = db.execute("SELECT count(*),coalesce(sum(cost),0) FROM ai").fetchone()
    return {
        "mode": cfg.policy.mode,
        "enabled": cfg.enabled,
        "stop": cfg.stop,
        "paused": setting(db, "pause") == "1",
        "demo": cfg.demo,
        "now": utc(engine.clock()),
        "last_tick": setting(db, "last_tick"),
        "error": setting(db, "last_error"),
        "ai_cost": usage[1],
        "ai_requests": usage[0],
        "themes": list(render.THEMES),
        "layouts": list(render.LAYOUTS),
        "jobs": jobs,
        "events": [dict(r) for r in db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 250")],
        "assets": [{**r, "url": "/api/asset/" + r["id"]} for r in assets.catalog(cfg.registry)],
        "metrics": metrics.report(db),
    }


def mutate(engine: Engine, body: Json) -> None:
    a = body["action"]
    reg = engine.cfg.registry
    if a == "upload":
        row = assets.register(
            reg,
            base64.b64decode(body["png"], validate=True),
            **{
                k: body[k]
                for k in (
                    "kind",
                    "season",
                    "team_code",
                    "player_code",
                    "name",
                    "position",
                    "kit",
                    "pose",
                    "facing",
                    "source",
                    "rights",
                )
                if k in body
            },
        )
    elif a in ("verify", "retire"):
        row = assets.review(reg, body["asset"], verified=a == "verify")
    else:
        engine.action(body)
        return
    with engine.db:
        event(engine.db, engine.clock(), None, "asset_" + a, row["id"])


def create_app(
    cfg: Settings, *, with_worker: bool = False, clock: Callable[[], datetime] | None = None
) -> Starlette:
    token = os.environ.get("CONTENT_ADMIN_TOKEN", "")
    origin = os.environ.get("CONTENT_ORIGIN", "http://127.0.0.1:8787")
    u = urlsplit(origin)
    if (
        len(token) < 32
        or not token.isascii()
        or not u.hostname
        or u.username
        or u.password
        or u.path
        or u.query
        or u.fragment
        or (
            u.scheme != "https"
            and not (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1"))
        )
    ):
        raise ValueError(
            "Configure a private origin and a random admin token of at least 32 characters"
        )
    if with_worker and cfg.demo:
        raise ValueError("Demo cannot run worker")
    migrate(cfg.directory)
    active: dict[str, float] = {}
    failures: deque[float] = deque(maxlen=10)
    cookie = "__Host-comet" if u.scheme == "https" else "comet_local"
    stop = threading.Event()

    @asynccontextmanager
    async def lifetime(app: Starlette) -> AsyncIterator[None]:
        thread = None
        if with_worker:
            thread = threading.Thread(target=worker, args=(cfg, stop), daemon=True)
            thread.start()
        try:
            yield
        finally:
            stop.set()
            if thread:
                await run_in_threadpool(thread.join, 25)

    def handle(path: str, body: Json | None) -> Response:
        with closing(connect(cfg.directory)) as db:
            engine = Engine(db, cfg, clock)
            if path == "/api/state":
                return JSONResponse(summary(engine))
            if path == "/api/action" and body is not None:
                try:
                    mutate(engine, body)
                    return JSONResponse({"ok": True})
                except (ValueError, TypeError, KeyError, OSError, AttributeError) as exc:
                    detail = str(exc)
                    reason = (
                        detail
                        if detail.isascii() and detail.replace("_", "").isalnum()
                        else "invalid_input_or_layout"
                    )
                    return JSONResponse({"error": reason[:80]}, 409)
            if path.startswith(("/api/image/", "/api/asset/")):
                key = path.split("/")[-1]
                try:
                    blob = (
                        image(db, key)
                        if path.startswith("/api/image/")
                        else assets.read_png(cfg.registry, key)
                    )
                except (ValueError, OSError):
                    return Response(status_code=404)
                return Response(blob, media_type="image/png")
            return Response(status_code=404)

    async def endpoint(req: Request) -> Response:
        path = req.url.path
        session = req.cookies.get(cookie, "")
        now = time.monotonic()
        if path == "/health":
            with closing(connect(cfg.directory)) as db:
                healthy = not setting(db, "last_error")
                if with_worker:
                    from .sources import instant

                    stamp = setting(db, "last_tick")
                    healthy = (
                        healthy
                        and bool(stamp)
                        and (datetime.now(UTC) - instant(stamp)).total_seconds()
                        < 3 * int(os.getenv("CONTENT_TICK_MINUTES", "10")) * 60
                    )
                if db.execute(
                    """SELECT 1 FROM jobs WHERE scope=? AND (
                    state IN ('uncertain','failed') OR
                    (state='blocked' AND stage='final' AND ?)) LIMIT 1""",
                    (cfg.scope, int(cfg.enabled and cfg.policy.mode != "DRY_RUN")),
                ).fetchone():
                    healthy = False
            return JSONResponse({"ok": healthy}, status_code=200 if healthy else 503)
        if req.headers.get("host") != u.netloc or (
            req.method == "POST" and req.headers.get("origin") != origin
        ):
            return Response(status_code=403)
        payload = bytearray()
        if req.method == "POST":
            limit = 11_000_000 if path == "/api/action" and session in active else 1024
            async for chunk in req.stream():
                if len(payload) + len(chunk) > limit:
                    return Response(status_code=413)
                payload.extend(chunk)
        if path == "/login" and req.method == "POST":
            if len(failures) == 10 and now - failures[0] < 300:
                return Response("Please wait five minutes.", 429)
            secret = parse_qs(payload.decode(errors="replace")).get("token", [""])[0]
            if not secrets.compare_digest(secret.encode(), token.encode()):
                failures.append(now)
                return Response("Sign-in failed", 401)
            failures.clear()
            active.clear()
            key = secrets.token_urlsafe(40)
            active[key] = now + 28800
            res = RedirectResponse("/admin/content-studio", 303)
            res.set_cookie(
                cookie,
                key,
                max_age=28800,
                httponly=True,
                secure=u.scheme == "https",
                samesite="strict",
                path="/",
            )
            return res
        if active.get(session, 0) <= now:
            if path in ("/", "/admin/content-studio", "/login"):
                return HTMLResponse("""<!doctype html><html lang="en"><meta charset="utf-8">
                <meta name="viewport" content="width=device-width, initial-scale=1"><title>Sign in · THE COMET FPL</title>
                <link rel="stylesheet" href="/login.css"><main><strong>★ THE COMET FPL</strong>
                <h1>Content Studio</h1><form method="post" action="/login"><label>Admin token
                <input type="password" name="token" autocomplete="current-password" required autofocus></label>
                <button>Sign in</button></form></main></html>""")
            if path == "/login.css":
                return FileResponse(ROOT / "studio/login.css")
            return Response(status_code=401)
        if path == "/logout" and req.method == "POST":
            active.pop(session, None)
            res = RedirectResponse("/", 303)
            res.delete_cookie(cookie, secure=u.scheme == "https", httponly=True, samesite="strict")
            return res
        files = {
            "/": "studio/index.html",
            "/admin/content-studio": "studio/index.html",
            "/studio/app.js": "studio/app.js",
            "/studio/style.css": "studio/style.css",
            "/studio/Kanit-Regular.ttf": "assets/fonts/Kanit-Regular.ttf",
        }
        if path in files:
            return FileResponse(ROOT / files[path])
        body = None
        if req.method == "POST":
            if (
                path != "/api/action"
                or req.headers.get("x-studio") != "1"
                or req.headers.get("content-type", "").split(";")[0] != "application/json"
            ):
                return Response(status_code=403)
            try:
                body = json.loads(payload)
                if not isinstance(body, dict):
                    raise ValueError
            except (ValueError, RecursionError):
                return Response(status_code=400)
        return await run_in_threadpool(handle, path, body)

    app = Starlette(
        routes=[Route("/{rest:path}", endpoint, methods=["GET", "POST"])], lifespan=lifetime
    )

    async def headers(request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            response = await call_next(request)
        except Exception:
            response = JSONResponse({"error": "operation_failed"}, 500)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
                "Referrer-Policy": "same-origin",
                "X-Frame-Options": "DENY",
            }
        )
        return response

    app.add_middleware(BaseHTTPMiddleware, dispatch=headers)
    return app
