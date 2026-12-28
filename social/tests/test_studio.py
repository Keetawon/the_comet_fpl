"""Offline HTTP tests of the private ASGI application, temporary state only."""

import base64
import io
from contextlib import closing
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from comet_social import demo, studio
from comet_social.engine import Engine
from comet_social.store import connect, set_value

ORIGIN = "https://studio.test"
SECRET = "fictional-local-studio-secret-for-tests"
HEADERS = {"origin": ORIGIN, "x-studio": "1"}
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTENT_ADMIN_TOKEN", SECRET)
    monkeypatch.setenv("CONTENT_ORIGIN", ORIGIN)
    monkeypatch.setenv("FACEBOOK_PAGE_ACCESS_TOKEN", "mock-private-page")
    monkeypatch.setenv("OPENAI_API_KEY", "mock-private-ai")
    return demo.settings(tmp_path)


@pytest.fixture
async def client(cfg):
    app = studio.create_app(cfg, clock=lambda: demo.AS_OF)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as c:
        yield c


async def login(c):
    response = await c.post("/login", data={"token": SECRET}, headers={"origin": ORIGIN})
    assert response.status_code == 303 and response.headers["location"] == "/admin/content-studio"
    return response.headers["set-cookie"]


async def state(c):
    r = await c.get("/api/state")
    assert r.status_code == 200
    for secret in (SECRET, "mock-private-page", "mock-private-ai"):
        assert secret not in r.text
    return r.json()


async def action(c, name, job=None, expected=200, **data):
    if job:
        data.update(job=job["id"], version=job["version"])
    r = await c.post("/api/action", headers=HEADERS, json={"action": name, **data})
    assert r.status_code == expected, r.text
    return r.json()


@pytest.mark.parametrize(
    "token,origin",
    [
        ("short", ORIGIN),
        (SECRET, "http://studio.test"),
        (SECRET, "https://studio.test/admin/content-studio"),
        (SECRET, "https://operator@studio.test"),
    ],
)
async def test_refuse_unsafe_setup(cfg, monkeypatch, token, origin):
    monkeypatch.setenv("CONTENT_ADMIN_TOKEN", token)
    monkeypatch.setenv("CONTENT_ORIGIN", origin)
    with pytest.raises(ValueError):
        studio.create_app(cfg)


async def test_demo_never_mounts_worker(cfg):
    with pytest.raises(ValueError):
        studio.create_app(cfg, with_worker=True)


async def test_loopback_ssh_tunnel(cfg, monkeypatch):
    local = "http://127.0.0.1:8787"
    monkeypatch.setenv("CONTENT_ORIGIN", local)
    app = studio.create_app(cfg)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=local) as c:
        r = await c.post("/login", headers={"origin": local}, data={"token": SECRET})
        assert "comet_local=" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]
        assert (await state(c))["demo"]


async def test_protected_routes_and_health(client, cfg):
    assert (await client.get("/health")).json() == {"ok": True}
    assert 'type="password"' in (await client.get("/admin/content-studio")).text
    for path in ("/api/state", "/api/image/test", "/api/asset/test", "/studio/app.js"):
        response = await client.get(path)
        assert response.status_code == 401
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert SECRET not in response.text
    assert (
        await client.post("/api/action", json={"action": "pause"}, headers=HEADERS)
    ).status_code == 401
    with closing(connect(cfg.directory)) as db, db:
        set_value(db, "last_error", "internal_error")
    bad = await client.get("/health")
    assert bad.status_code == 503 and bad.json() == {"ok": False}


async def test_origin_headers_and_request_limits(client):
    assert (await client.post("/login", data={"token": SECRET})).status_code == 403
    assert (
        await client.post("/login", data={"token": "a" * 1025}, headers=HEADERS)
    ).status_code == 413
    await login(client)
    assert (await client.get("/api/state", headers={"host": "other.test"})).status_code == 403
    for headers in (
        {"origin": ORIGIN},
        {"x-studio": "1"},
        {**HEADERS, "origin": "https://other.test"},
        {**HEADERS, "content-type": "text/plain"},
    ):
        r = await client.post("/api/action", headers=headers, json={"action": "pause"})
        assert r.status_code == 403
    assert not (await state(client))["paused"]
    assert (await client.post("/api/action", headers=HEADERS, json=[])).status_code == 400
    await action(client, "pause")
    assert (await state(client))["paused"]
    await action(client, "resume")
    after = await state(client)
    assert not after["paused"] and after["stop"] and not after["enabled"]


async def test_rotated_cookie_expiry_and_logout(client, monkeypatch):
    clock = SimpleNamespace(monotonic=lambda: 1000.0)
    monkeypatch.setattr(studio, "time", clock)
    cookie = await login(client)
    for part in (
        "__Host-comet=",
        "HttpOnly",
        "Secure",
        "SameSite=strict",
        "Path=/",
        "Max-Age=28800",
    ):
        assert part in cookie
    assert SECRET not in cookie and "Domain=" not in cookie
    old = cookie.split(";")[0]
    assert (await login(client)) != cookie
    assert (await client.get("/api/state", headers={"cookie": old})).status_code == 401
    for path in ("/admin/content-studio", "/studio/app.js"):
        r = await client.get(path)
        assert r.status_code == 200 and SECRET not in r.text
    assert (await client.post("/logout", headers=HEADERS)).status_code == 303
    assert (await client.get("/api/state")).status_code == 401
    await login(client)
    clock.monotonic = lambda: 1000.0 + 28801
    assert (await client.get("/api/state")).status_code == 401


async def test_login_throttle(client):
    for _ in range(10):
        r = await client.post("/login", headers=HEADERS, data={"token": "incorrect"})
        assert r.status_code == 401 and "set-cookie" not in r.headers
    r = await client.post("/login", headers=HEADERS, data={"token": SECRET})
    assert r.status_code == 429 and "set-cookie" not in r.headers


async def test_review_uses_exact_version_and_real_png(client, cfg):
    m = next(m for m in demo.sample() if m["fixture"] == 168)
    with closing(connect(cfg.directory)) as db:
        Engine(db, cfg, lambda: demo.AS_OF).plan([m], demo.AS_OF, preview=True)
    await login(client)
    before = await state(client)
    assert before["mode"] == "DRY_RUN" and before["demo"]
    (job,) = before["jobs"]
    assert job["state"] == "review" and job["receipt"] is None
    assert "history" not in job["matches"][0]["home"]
    assert "appearances" not in job["matches"][0]["home"]["players"][0]
    png = await client.get(job["images"][0])
    assert png.headers["content-type"] == "image/png"
    with Image.open(io.BytesIO(png.content)) as img:
        assert img.size == (1080, 1350) and img.format == "PNG"
        img.verify()
    assert (await client.get("/api/image/missing")).status_code == 404
    await action(client, "publish", job, 409)
    await action(client, "edit", job, 409, caption=job["caption"] + "\nunverified claim")
    await action(client, "approve", job)
    assert (await state(client))["jobs"][0]["state"] == "approved"
    edited = job["caption"].replace("\n\n", "\n")
    await action(client, "edit", job, caption=edited)
    changed = (await state(client))["jobs"][0]
    assert changed["version"] != job["version"] and changed["state"] == "review"
    assert changed["caption"] == edited
    await action(client, "approve", job, 409)
    await action(client, "reschedule", changed, 409, due=job["kickoff"])
    await action(client, "regenerate", changed, options={**changed["options"], "style": "short"})
    revised = (await state(client))["jobs"][0]
    assert revised["version"] != changed["version"] and revised["options"]["style"] == "short"
    await action(client, "reject", revised)
    await action(client, "approve", revised, 409)
    result = (await state(client))["jobs"][0]
    assert result["state"] == "rejected" and not result["attempts"]


async def test_private_asset_review_and_retirement(client):
    await login(client)
    buf = io.BytesIO()
    Image.new("RGBA", (16, 16), "gold").save(buf, "PNG")
    body = dict(
        kind="badge", season="2026-27", team_code=123, source="synthetic", rights="test-only"
    )
    await action(client, "upload", expected=409, png="aW52YWxpZA==", **body)
    await action(
        client, "upload", png=base64.b64encode(buf.getvalue()).decode(), verified=True, **body
    )
    row = (await state(client))["assets"][0]
    assert row["status"] == "pending"
    assert (await client.get(row["url"])).headers["content-type"] == "image/png"
    assert (await client.get("/api/asset/missing")).status_code == 404
    await action(client, "verify", asset=row["id"])
    assert (await state(client))["assets"][0]["status"] == "verified"
    await action(client, "retire", asset=row["id"])
    assert (await state(client))["assets"][0]["status"] == "rejected"
    await client.post("/logout", headers=HEADERS)
    assert (await client.get(row["url"])).status_code == 401
