"""Same scheduler for one-off runs and the persistent private container."""

import logging
import os
import threading
from contextlib import closing
from time import monotonic

from . import recap, sources
from .config import Settings
from .delivery import Delivery
from .store import connect, event, set_value, write


def tick(cfg: Settings) -> sources.Json:
    if cfg.demo:
        raise ValueError("Demo cannot run the public worker")
    with closing(connect(cfg.directory)) as db:
        svc = Delivery(db, cfg)
        now = svc.clock()
        try:
            data = sources.load_public()
            if data.get("offline") is not False:
                raise ValueError("untrusted_source")
            now = svc.clock()
            rows = svc.series.discover(data, now, cfg.policy)
            jobs = svc.plan(rows, now)
            if cfg.enabled and cfg.policy.mode != "DRY_RUN" and not svc.paused():
                if db.execute(
                    "SELECT 1 FROM jobs WHERE scope=? AND state='blocked' AND stage='final' LIMIT 1",
                    (cfg.scope,),
                ).fetchone():
                    logging.warning("Matchday held at final validation. Review Studio notes.")
                publisher = svc.live()
                for jid in jobs:
                    if not svc.allowed(svc.job(jid), svc.clock()) or not svc.capacity(svc.clock()):
                        continue
                    # Reread all authorities after rendering and immediately before claiming.
                    fresh = sources.load_public()
                    if fresh.get("offline") is not False:
                        raise ValueError("untrusted_source")
                    checked = svc.clock()
                    rows = svc.series.discover(fresh, checked, cfg.policy)
                    svc.plan(rows, checked)
                    groups = svc.series.groups(
                        [m for m in rows if not svc.held(m)], checked, cfg.policy
                    )
                    group = next((g for g in groups if svc.job_id(g) == jid), None)
                    if group:
                        svc.send(jid, group, publisher, checked)
                svc.measure(publisher)
                if cfg.policy.mode == "FULL_AUTO" and "official" in data:
                    recap.run_scheduled_recaps(
                        db, svc, data["official"], publisher, svc.clock(), matches=rows
                    )
            with write(db):
                set_value(db, "last_tick", sources.utc(svc.clock()))
                set_value(db, "last_error", "")
            return {"jobs": len(jobs), "mode": cfg.policy.mode, "paused": svc.paused()}
        except Exception as exc:
            with write(db):
                set_value(db, "last_error", type(exc).__name__)
                event(db, svc.clock(), None, "alert", "tick_failed_" + type(exc).__name__)
            raise RuntimeError("Matchday tick blocked") from None


def worker(cfg: Settings, stop: threading.Event) -> None:
    seconds = int(os.getenv("CONTENT_TICK_MINUTES", "10")) * 60
    if not 60 <= seconds <= 3600:
        raise ValueError("invalid_tick_interval")
    while not stop.is_set():
        start = monotonic()
        try:
            tick(cfg)
        except RuntimeError:
            logging.error("Content worker stopped this cycle. Check Studio history.")
        stop.wait(max(5, seconds - (monotonic() - start)))
