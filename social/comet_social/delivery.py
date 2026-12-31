"""Durable outbox for one Page. Never replay an ambiguous write."""

import json
import os
from datetime import datetime, timedelta
from sqlite3 import Row

from . import metrics
from .config import BKK
from .engine import Conflict, Engine
from .facebook import FacebookPublisher, MockPublisher, Publisher, PublishError
from .series import content_key, minutes
from .sources import Json, instant, utc
from .store import digest, encode, event, image, write


class Delivery(Engine):
    def live(self) -> FacebookPublisher:
        return FacebookPublisher(
            self.cfg.page, os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", ""), self.cfg.version
        )

    def allowed(self, j: Row | None, now: datetime) -> bool:
        if (
            j is None
            or self.paused()
            or not self.cfg.enabled
            or self.p.mode == "DRY_RUN"
            or not self.p.in_window(now)
            or j["stage"] != "final"
            or now < instant(j["due"])
            or now >= instant(j["kickoff"]) - minutes(self.p.cutoff)
            or (j["retry_at"] and instant(j["retry_at"]) > now)
        ):
            return False
        if j["state"] not in {"approved", "review", "retry"}:
            return False
        if self.p.mode == "FULL_AUTO" and not j["edited"]:
            return True
        return bool(
            self.db.execute(
                """SELECT 1 FROM reviews WHERE job=? AND version=?
                AND due=? AND decision='approve'""",
                (j["id"], j["version"], j["due"]),
            ).fetchone()
        )

    def capacity(self, now: datetime) -> bool:
        active = list(
            self.db.execute(
                """SELECT state,updated FROM jobs WHERE scope=? AND
                state IN ('published','publishing','uncertain')""",
                (self.cfg.scope,),
            ).fetchall()
        )
        if not self.cfg.demo:
            active.extend(
                self.db.execute(
                    """SELECT state,updated FROM recaps WHERE page=? AND
                    state IN ('published','publishing','uncertain')""",
                    (self.cfg.page,),
                ).fetchall()
            )
        if any(
            j["state"] != "published" or now - instant(j["updated"]) < minutes(self.p.gap)
            for j in active
        ):
            return False
        day = now.astimezone(BKK).date()
        return (
            sum(instant(j["updated"]).astimezone(BKK).date() == day for j in active)
            < self.p.max_per_day
        )

    def claim(self, jid: str, version: str, proof: list[Json]) -> int | None:
        with write(self.db):
            now = self.clock()
            j = self.job(jid)
            if (
                not j
                or j["version"] != version
                or not self.allowed(j, now)
                or not self.capacity(now)
            ):
                return None
            ms = json.loads(j["fixtures"])
            if any(self.held(m) for m in ms):
                return None
            attempt = self.db.execute(
                """INSERT INTO attempts(job,version,started,outcome,evidence)
                VALUES(?,?,?,'dispatching',?)""",
                (jid, version, utc(now), encode(proof)),
            ).lastrowid
            self.db.executemany(
                "INSERT INTO reservations VALUES (?,?)", [(key, attempt) for key in self.keys(ms)]
            )
            self.db.execute("UPDATE jobs SET attempts=attempts+1 WHERE id=?", (jid,))
            self.record(jid, "publishing", now)
            return attempt

    def failure(self, jid: str, aid: int, exc: PublishError) -> None:
        with write(self.db):
            now = self.clock()
            j = self.require_job(jid)
            if j["state"] != "publishing":
                return
            if exc.ambiguous:
                state = "uncertain"
            else:
                self.db.execute("DELETE FROM reservations WHERE attempt=?", (aid,))
                state = "retry" if exc.retryable and j["attempts"] < 3 else "failed"
                if state == "retry":
                    self.db.execute(
                        "UPDATE jobs SET retry_at=? WHERE id=?",
                        (utc(now + minutes(5 * j["attempts"])), jid),
                    )
            self.db.execute(
                "UPDATE attempts SET outcome=?,detail=? WHERE id=?",
                (state, encode({"reason": str(exc), "receipt": exc.receipt}), aid),
            )
            self.record(jid, state, now, str(exc))
            event(self.db, now, jid, "alert", state)

    def success(self, jid: str, aid: int, receipt: Json) -> None:
        now = self.clock()
        with write(self.db):
            j = self.require_job(jid)
            if j["state"] not in {"publishing", "uncertain"}:
                raise Conflict("not_reserved")
            self.db.execute(
                "INSERT INTO posts VALUES(?,?,?,?,?,?,?)",
                (
                    jid,
                    j["version"],
                    self.cfg.page,
                    receipt["post_id"],
                    receipt.get("published_at") or utc(now),
                    encode(receipt),
                    int(receipt["simulated"]),
                ),
            )
            self.db.execute(
                "UPDATE attempts SET outcome='published',detail=? WHERE id=?",
                (encode(receipt), aid),
            )
            self.record(jid, "published", now)

    def reconcile(self, jid: str, post_id: str, publisher: Publisher) -> None:
        """Only a positively identified publication can resolve an uncertain dispatch."""
        j = self.job(jid)
        if (
            not j
            or j["state"] != "uncertain"
            or publisher.page_id != self.cfg.page
            or publisher.simulated != self.cfg.demo
        ):
            raise Conflict("not_reconcilable")
        receipt = publisher.get_post_status(post_id)
        expected = digest(self.version(j)["caption"].encode())
        if (
            not receipt["published"]
            or receipt["caption_sha256"] != expected
            or receipt["page_id"] != self.cfg.page
        ):
            raise Conflict("post_verification_failed")
        aid = self.db.execute("SELECT max(id) FROM attempts WHERE job=?", (jid,)).fetchone()[0]
        self.success(jid, aid, {**receipt, "simulated": publisher.simulated, "reconciled": True})

    def send(
        self,
        jid: str,
        group: list[Json],
        publisher: FacebookPublisher | MockPublisher,
        checked_at: datetime,
    ) -> bool:
        j = self.job(jid)
        if not j or not self.allowed(j, self.clock()):
            return False
        if publisher.page_id != self.cfg.page or publisher.simulated != self.cfg.demo:
            raise Conflict("publisher_mismatch")
        v = self.version(j)
        opts = json.loads(v["options"])
        selected = self.series.select(group, opts)
        if (
            not selected
            or any(m["blocks"] or m["status"] != "scheduled" for m in selected)
            or any(m["provenance"].get("offline") is not self.cfg.demo for m in selected)
            or self.job_id(selected) != jid
            or content_key(selected, opts, self.cfg, "final") != j["fingerprint"]
            or not self.series.validate(v["caption"], selected, layout=opts["layout"])
        ):
            return False
        blobs = [image(self.db, key) for key in json.loads(v["images"])]
        if not blobs:
            return False
        alts = self.series.describe(selected, len(blobs), layout=opts["layout"])
        aid = self.claim(jid, j["version"], [m["provenance"] for m in selected])
        if not aid:
            return False

        def guard() -> None:
            now = self.clock()
            if (
                self.paused()
                or not self.cfg.enabled
                or self.p.mode == "DRY_RUN"
                or not self.p.in_window(now)
                or self.require_job(jid)["state"] != "publishing"
                or not timedelta(0) <= now - checked_at <= minutes(3)
                or now >= instant(j["kickoff"]) - minutes(self.p.cutoff)
                or content_key(selected, opts, self.cfg, "final") != j["fingerprint"]
                or any(not self.current(m, now) for m in selected)
            ):
                raise PublishError("dispatch_guard")

        try:
            publisher.before_write = guard
            guard()
            receipt = publisher.publish(blobs, v["caption"], alts)
            if not receipt.get("post_id") or receipt["page_id"] != self.cfg.page:
                raise PublishError("receipt_mismatch", ambiguous=True)
        except PublishError as exc:
            self.failure(jid, aid, exc)
            return False
        except Exception:
            self.failure(jid, aid, PublishError("unknown_dispatch_result", ambiguous=True))
            return False
        self.success(jid, aid, receipt)
        return True

    def current(self, match: Json, now: datetime) -> bool:
        p = self.p
        clocks = [
            (match["official_at"], min(p.max_official_minutes, p.max_availability_minutes)),
            (match["as_of"], 60 * p.max_forecast_hours),
            (match["updated_at"], 60 * p.max_export_hours),
            (match["provenance"]["schedule_exported_at"], 60 * p.max_export_hours),
            (match["provenance"]["published_at"], 60 * p.max_export_hours),
        ]
        return all(
            timedelta(0) <= now - instant(stamp) <= minutes(limit) for stamp, limit in clocks
        )

    def measure(self, publisher: Publisher) -> None:
        now = self.clock()
        if self.paused() or not self.cfg.enabled or self.p.mode == "DRY_RUN":
            return
        rows = self.db.execute(
            """SELECT post_id,published FROM posts WHERE page=? AND simulated=?
            ORDER BY published DESC LIMIT 100""",
            (publisher.page_id, int(publisher.simulated)),
        ).fetchall()
        if not rows:
            return
        for row in [None, *rows]:
            try:
                metrics.collect(
                    self.db,
                    publisher,
                    row["post_id"] if row else None,
                    now,
                    published_at=instant(row["published"]) if row else None,
                )
            except PublishError as exc:
                self.notify("metrics_" + str(exc))
                break
