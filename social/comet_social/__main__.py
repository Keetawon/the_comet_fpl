"""Run with python -m comet_social from the social project directory."""

import argparse
import json
import os
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import demo, metrics
from .config import load_settings
from .delivery import Delivery
from .store import connect, image, migrate, setting
from .worker import tick


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("tick", "pause", "resume", "status", "metrics", "migrate", "check-page"):
        sub.add_parser(name)
    preview = sub.add_parser("demo")
    preview.add_argument("--output", required=True, type=Path)
    inspect = sub.add_parser("export")
    inspect.add_argument("job")
    inspect.add_argument("--output", required=True, type=Path)
    fix = sub.add_parser("reconcile")
    fix.add_argument("job")
    fix.add_argument("post_id")
    server = sub.add_parser("serve")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8787)
    server.add_argument("--worker", action="store_true")
    server.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    if args.command == "demo":
        demo.export(args.output)
        print("Offline GW17 replay and mock receipts written.")
        return
    cfg = load_settings()
    if args.command == "serve":
        import uvicorn

        from .studio import create_app

        clock = None
        if args.demo:
            if args.worker or args.host not in ("127.0.0.1", "::1"):
                parser.error("Historical Studio runs on loopback without a worker")
            cfg = demo.seed(cfg.directory / "demo-form")

            def clock() -> datetime:
                return demo.AS_OF

        if not 1 <= int(os.environ.get("CONTENT_TICK_MINUTES", "10")) <= 60:
            parser.error("Invalid tick interval")
        uvicorn.run(
            create_app(cfg, with_worker=args.worker, clock=clock),
            host=args.host,
            port=args.port,
            proxy_headers=False,
            access_log=False,
            server_header=False,
        )
        return
    migrate(cfg.directory)
    with closing(connect(cfg.directory)) as db:
        svc = Delivery(db, cfg)
        if args.command == "tick":
            result = tick(cfg)
        elif args.command == "migrate":
            result = {"schema": db.execute("PRAGMA user_version").fetchone()[0]}
        elif args.command in ("pause", "resume"):
            svc.action({"action": args.command})
            result = {"paused": svc.paused()}
        elif args.command == "status":
            result = {
                "mode": cfg.policy.mode,
                "paused": svc.paused(),
                "enabled": cfg.enabled,
                "last_tick": setting(db, "last_tick"),
                "error": setting(db, "last_error"),
                "jobs": [
                    {k: r[k] for k in ("id", "state", "kickoff", "due", "error")}
                    | {
                        "blocks": sorted(
                            {b for m in json.loads(r["fixtures"]) for b in m["blocks"]}
                        )
                    }
                    for r in db.execute(
                        "SELECT id,state,kickoff,due,error,fixtures FROM jobs WHERE scope=? ORDER BY kickoff",
                        (cfg.scope,),
                    )
                ],
            }
        elif args.command == "metrics":
            result = metrics.report(db)
        elif args.command == "check-page":
            result = svc.live().validate_permissions()
        elif args.command == "reconcile":
            svc.reconcile(args.job, args.post_id, svc.live())
            result = {"verified": True}
        elif args.command == "export":
            j = svc.job(args.job)
            if not j or not j["version"]:
                raise SystemExit("No version for this job")
            version = svc.version(j)
            args.output.mkdir(parents=True, exist_ok=False)
            for n, k in enumerate(json.loads(version["images"])):
                (args.output / f"{n + 1}.png").write_bytes(image(db, k))
            (args.output / "caption.txt").write_text(version["caption"], "utf-8")
            (args.output / "facts.json").write_text(version["facts"], "utf-8")
            result = {"version": j["version"]}
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
