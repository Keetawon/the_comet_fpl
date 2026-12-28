"""Plan and persist immutable draft revisions. A pending job is never a delivery receipt."""

import json
import sqlite3
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from .config import Settings
from .series import SERIES, content_key, minutes, options
from .sources import Json, instant, utc
from .store import digest, encode, event, set_value, setting, write

LOCKED = {"publishing", "uncertain", "published"}
IMMUTABLE = LOCKED | {"rejected", "failed"}


class Conflict(ValueError):
    pass


class Engine:
    def __init__(
        self, db: sqlite3.Connection, cfg: Settings, clock: Callable[[], datetime] | None = None
    ) -> None:
        self.db = db
        self.cfg = cfg
        self.p = cfg.policy
        self.series = SERIES[cfg.series]
        self.clock = clock or (lambda: datetime.now(UTC))

    def key(self, match: Json) -> str:
        return f"{self.cfg.scope}:{match['season']}:{match['fixture']}"

    def keys(self, ms: list[Json]) -> list[str]:
        return sorted(self.key(m) for m in ms)

    def job_id(self, ms: list[Json]) -> str:
        return digest(self.keys(ms))[:32]

    def job(self, jid: str) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self.db.execute(
            "SELECT * FROM jobs WHERE id=? AND scope=?", (jid, self.cfg.scope)
        ).fetchone()

        return row

    def require_job(self, jid: str) -> sqlite3.Row:
        row = self.job(jid)
        if row is None:
            raise Conflict("unknown_job")
        return row

    def version(self, j: sqlite3.Row) -> sqlite3.Row:
        row: sqlite3.Row | None = self.db.execute(
            "SELECT * FROM versions WHERE id=? AND job=?", (j["version"], j["id"])
        ).fetchone()

        if row is None:
            raise Conflict("no_version")
        return row

    def check(self, jid: str, version: str | None) -> sqlite3.Row:
        j = self.job(jid)
        if (
            not j
            or j["version"] != version
            or j["state"] in LOCKED | {"superseded", "expired", "rejected"}
        ):
            raise Conflict("job_changed_or_locked")
        return j

    def held(self, m: Json) -> bool:
        return (
            self.db.execute(
                "SELECT 1 FROM reservations WHERE fixture_key=? UNION ALL SELECT 1 FROM excluded WHERE fixture_key=?",
                (self.key(m), self.key(m)),
            ).fetchone()
            is not None
        )

    def record(self, jid: str, state: str, now: datetime, error: str | None = None) -> None:
        self.db.execute(
            "UPDATE jobs SET state=?,error=?,updated=? WHERE id=?", (state, error, utc(now), jid)
        )
        event(self.db, now, jid, state, error or "")

    def _followups(self, rows: list[Json], now: datetime) -> None:
        for m in rows:
            if not m.get("kickoff_time"):
                continue
            kickoff = instant(m["kickoff_time"])
            stage = None
            if kickoff - minutes(self.p.lineup) <= now < kickoff and m["status"] == "scheduled":
                stage = "lineups_unavailable"
            elif now >= kickoff + minutes(self.p.finished) and m["status"] == "finished":
                stage = "final_confirmed_for_future_recap"
            if (
                stage
                and self.db.execute(
                    "INSERT OR IGNORE INTO checkpoints VALUES(?,?,?,?)",
                    (self.key(m), stage, utc(kickoff), utc(now)),
                ).rowcount
            ):
                event(self.db, now, None, stage, self.key(m))

    def _stage(self, kickoff: datetime, now: datetime) -> str:
        if now >= kickoff - minutes(self.p.final):
            return "final"
        if now >= kickoff - minutes(self.p.draft):
            return "draft"
        return "planned"

    def plan(self, rows: list[Json], now: datetime, *, preview: bool = False) -> list[str]:
        """Rescan the entire discovery window on each tick. Rebuild groups without held members."""
        if preview and not self.cfg.demo:
            raise ValueError("preview_requires_isolated_state")
        now = instant(now)
        db = self.db
        if len(set(self.keys(rows))) != len(rows):
            raise ValueError("duplicate_fixture")
        with write(db):
            self._followups(rows, now)
            groups = self.series.groups([m for m in rows if not self.held(m)], now, self.p)
            ids = {self.job_id(ms) for ms in groups}
            for j in db.execute("SELECT * FROM jobs WHERE scope=?", (self.cfg.scope,)).fetchall():
                if j["state"] == "publishing" and instant(j["updated"]) < now - minutes(10):
                    db.execute(
                        "UPDATE attempts SET outcome='uncertain' WHERE job=? AND outcome='dispatching'",
                        (j["id"],),
                    )
                    self.record(j["id"], "uncertain", now, "worker_interrupted")
                elif j["id"] not in ids and j["state"] not in IMMUTABLE | {"superseded", "expired"}:
                    state = (
                        "expired"
                        if now >= instant(j["kickoff"]) - minutes(self.p.cutoff)
                        else "superseded"
                    )
                    self.record(j["id"], state, now, "no_longer_eligible")
            for ms in groups:
                jid = self.job_id(ms)
                kickoff = instant(ms[0]["kickoff_time"])
                due = kickoff - minutes(self.p.publish)
                if not self.job(jid):
                    db.execute(
                        """INSERT INTO jobs(id,scope,state,kickoff,due,stage,fixtures,options,updated)
                        VALUES(?,?,'planned',?,?,'planned',?,?,?)""",
                        (
                            jid,
                            self.cfg.scope,
                            utc(kickoff),
                            utc(due),
                            encode(ms),
                            encode(options(self.p)),
                            utc(now),
                        ),
                    )
                    event(db, now, jid, "planned", self.keys(ms))
            set_value(db, "last_scan:" + self.cfg.scope, utc(now))
        eligible = []
        for ms in groups:
            jid = self.job_id(ms)
            j = self.require_job(jid)
            if j["state"] in IMMUTABLE:
                continue
            stage = "final" if preview else self._stage(instant(ms[0]["kickoff_time"]), now)
            try:
                self.revise(j, ms, stage, now)
                eligible.append(jid)
            except Conflict:
                continue
            except Exception as exc:
                with write(db):
                    fresh = self.require_job(jid)
                    if fresh["updated"] == j["updated"] and fresh["state"] not in IMMUTABLE:
                        self.record(jid, "blocked", now, "generation_" + type(exc).__name__)
        return eligible

    def revise(
        self,
        j: sqlite3.Row,
        ms: list[Json],
        stage: str,
        now: datetime,
        *,
        edits: Json | None = None,
        text: str | None = None,
        due: datetime | None = None,
    ) -> None:
        db = self.db
        jid = j["id"]
        old = self.version(j) if j["version"] else None
        manual = edits is not None or text is not None or due is not None
        # Unedited drafts follow current defaults, including jobs saved before
        # poster support. Keep explicit selections across scans and partial edits.
        saved = json.loads(j["options"]) if manual or j["edited"] else {}
        if edits is not None:
            if not isinstance(edits, dict):
                raise ValueError("invalid_options")
            saved.update(edits)
        opts = options(self.p, saved)
        try:
            selected = self.series.select(ms, opts)
        except ValueError as exc:
            if manual or str(exc) not in {
                "player_no_longer_eligible",
                "insight_no_longer_available",
            }:
                raise
            # Remove a stale override as soon as it becomes ineligible. An earlier
            # manual intervention keeps this job review-only even under FULL_AUTO.
            opts = {**opts, "players": {}, "insights": {}}
            selected = self.series.select(ms, opts)
            manual = True
        kickoff = instant(selected[0]["kickoff_time"])
        moved = instant(j["kickoff"]) != kickoff
        override = utc(due) if due else (None if moved else j["override_due"])
        target = override or utc(kickoff - minutes(self.p.publish))
        fp = content_key(selected, opts, self.cfg, stage)
        if (
            not manual
            and fp == j["fingerprint"]
            and j["state"] not in {"superseded", "expired"}
            and not (j["state"] == "blocked" and j["error"])
        ):
            # Update only the mutable scan view. Retain the evidence and exact bytes
            # that the administrator approved in the immutable version.
            refreshed = encode(ms)
            if refreshed != j["fixtures"]:
                with write(db):
                    db.execute(
                        "UPDATE jobs SET fixtures=? WHERE id=? AND version=? AND state=?",
                        (refreshed, jid, j["version"], j["state"]),
                    )
            return
        blocked = any(m["blocks"] for m in selected)
        state = (
            "blocked"
            if blocked
            else {"planned": "planned", "draft": "draft", "final": "review"}[stage]
        )
        blobs = []
        message = ""
        if not blocked and stage != "planned":
            blobs = self.series.graphics(selected, opts, self.cfg)
            if text is None and due and old and old["caption"]:
                text = old["caption"]
            if text is None:
                message = self.series.compose(
                    db, self.cfg, selected, opts["style"], now, fp, layout=opts["layout"]
                )
            else:
                message = text
            if not self.series.validate(message, selected, layout=opts["layout"]):
                raise ValueError("unsupported_caption")
        elif (edits is not None or text is not None) and not due:
            raise Conflict("draft_not_ready")
        images = [digest(b) for b in blobs]
        evidence = [m["provenance"] for m in selected]
        policy = encode(self.p.model_dump())
        # Keep revisions distinct, even if a user reverts a previous change.
        version = digest([jid, fp, target, images, message, policy, uuid.uuid4().hex])
        with write(db):
            fresh = self.require_job(jid)
            if (
                fresh["version"] != j["version"]
                or fresh["state"] != j["state"]
                or fresh["state"] in IMMUTABLE
                or any(self.held(m) for m in ms)
            ):
                raise Conflict("stale_draft")
            db.executemany("INSERT OR IGNORE INTO png VALUES(?,?)", zip(images, blobs, strict=True))
            db.execute(
                "INSERT INTO versions VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    version,
                    jid,
                    utc(now),
                    encode(selected),
                    message,
                    encode(images),
                    encode(opts),
                    encode(evidence),
                    policy,
                ),
            )
            db.execute(
                """UPDATE jobs SET version=?,kickoff=?,due=?,override_due=?,fingerprint=?,stage=?,
                fixtures=?,options=?,edited=?,state=?,updated=?,error=NULL,retry_at=NULL WHERE id=?""",
                (
                    version,
                    utc(kickoff),
                    target,
                    override,
                    fp,
                    stage,
                    encode(ms),
                    encode(opts),
                    int(manual or j["edited"]),
                    state,
                    utc(now),
                    jid,
                ),
            )
            event(
                db,
                now,
                jid,
                "revision",
                {"version": version, "state": state, "stage": stage, "manual": manual},
            )
            if blocked and stage == "final":
                event(db, now, jid, "alert", sorted({b for m in selected for b in m["blocks"]}))

    def action(self, payload: Json) -> None:
        action = payload["action"]
        now = self.clock()
        db = self.db
        if action in ("pause", "resume"):
            with write(db):
                set_value(db, "pause", "1" if action == "pause" else "0")
                event(db, now, None, action)
            return
        jid = payload["job"]
        version = payload["version"]
        if action in {"regenerate", "reschedule", "edit"}:
            j = self.check(jid, version)
            due = instant(payload["due"]) if action == "reschedule" else None
            if due and not (now < due < instant(j["kickoff"]) - minutes(self.p.cutoff)):
                raise Conflict("invalid_schedule")
            self.revise(
                j,
                json.loads(j["fixtures"]),
                j["stage"],
                now,
                edits=payload["options"] if action == "regenerate" else None,
                text=payload["caption"] if action == "edit" else None,
                due=due,
            )
            return
        with write(db):
            j = self.check(jid, version)
            ms = json.loads(j["fixtures"])
            if action == "exclude":
                keys = [self.key(m) for m in ms if m["fixture"] == payload["fixture"]]
                if len(keys) != 1:
                    raise ValueError("unknown_fixture")
                db.execute("INSERT OR IGNORE INTO excluded VALUES(?)", (keys[0],))
                self.record(jid, "superseded", now, "fixture_excluded")
                return
            if action == "reopen":
                if j["state"] != "failed" or any(self.held(m) for m in ms):
                    raise Conflict("not_a_confirmed_failure")
                if now >= instant(j["kickoff"]) - minutes(self.p.cutoff):
                    self.record(jid, "expired", now, "closed_failure")
                    return
                # Require a new revision on fresh data and a new explicit approval even
                # when operating in automatic mode. Preserve every previous attempt.
                db.execute("UPDATE jobs SET edited=1,fingerprint=NULL WHERE id=?", (jid,))
                self.record(jid, "blocked", now, "reopened_awaiting_scan")
                return
            if action not in {"approve", "reject"}:
                raise ValueError("unknown_action")
            if action == "approve":
                if j["state"] != "review" or j["stage"] != "final" or any(self.held(m) for m in ms):
                    raise Conflict("approval_requires_final_draft")
                if now >= instant(j["due"]):
                    raise Conflict("approval_late_reschedule_first")
            if not version:
                raise Conflict("no_version")
            db.execute(
                "INSERT INTO reviews(job,version,decision,time,due) VALUES(?,?,?,?,?)",
                (jid, version, action, utc(now), j["due"]),
            )
            if action == "reject":
                db.executemany(
                    "INSERT OR IGNORE INTO excluded VALUES(?)", [(k,) for k in self.keys(ms)]
                )
            self.record(jid, "approved" if action == "approve" else "rejected", now)

    def paused(self) -> bool:
        return self.cfg.stop or setting(self.db, "pause", "0") == "1"

    def notify(self, kind: str) -> None:
        """Local operator inbox. Health checks can alert without sharing football or credentials."""
        with self.db:
            event(self.db, self.clock(), None, "alert", kind)
