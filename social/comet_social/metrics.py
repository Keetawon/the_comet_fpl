"""Private aggregate-only Facebook observations, isolated from football models."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime
from statistics import median
from typing import Any

from .facebook import Publisher, PublishError

# These aliases are deliberately unverified on live data. Promote only after
# reconciling a real Page capture to an independent Business Suite report.
METRICS: dict[str, dict[str, Any]] = {
    key: {"aliases": [name], "verified_semantics": False}
    for key, name in (
        ("views", "post_media_view"),
        ("viewers", "post_total_media_view_unique"),
        ("reactions", "reactions"),
        ("comments", "comments"),
        ("shares", "shares"),
        ("page_views", "page_media_view"),
        ("page_viewers", "page_total_media_view_unique"),
    )
}
_ERRORS = {
    "invalid_metric",
    "invalid_parameter",
    "permission_denied",
    "invalid_timestamp",
    "unverified_post",
    "graph_rejected",
    "api_version_mismatch",
    "oversized_response",
}


def init_db(db: sqlite3.Connection) -> None:
    """Idempotent migration. No implicit commits of the caller's work."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS social_captures (
            id INTEGER PRIMARY KEY, page_id TEXT NOT NULL, target TEXT NOT NULL,
            simulated INTEGER NOT NULL, version TEXT NOT NULL, poll TEXT NOT NULL,
            captured_at TEXT NOT NULL, age_hours REAL, payload_sha256 TEXT NOT NULL,
            UNIQUE (page_id, target, simulated, poll)
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS social_metrics (
            capture INTEGER NOT NULL REFERENCES social_captures(id),
            field TEXT NOT NULL, period TEXT NOT NULL, end_time TEXT NOT NULL,
            value INTEGER CHECK (value >= 0), unavailable TEXT,
            PRIMARY KEY(capture, field, period, end_time)
        )"""
    )


def _utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("metrics require timezone-aware instants")
    return value.astimezone(UTC)


def _rows(data: dict[str, Any], page: bool) -> list[tuple[str, str, str, int | None, str | None]]:
    rows: list[tuple[str, str, str, int | None, str | None]] = []
    period = "day" if page else "lifetime"
    for field, items in sorted(data.items()):
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", field):
            raise PublishError("invalid_metric")
        if isinstance(items, dict) and items.get("error") in _ERRORS:
            rows.append((field, period, "", None, items["error"]))
            continue
        if not isinstance(items, list):
            raise PublishError("invalid_metric")
        if not items:
            rows.append((field, period, "", None, "no_data"))
        for item in items:
            if not isinstance(item, dict):
                raise PublishError("invalid_metric")
            count, end = item.get("value"), item.get("end_time")
            if count is not None and (type(count) is not int or not 0 <= count < 2**63):
                raise PublishError("invalid_metric")
            when = ""
            if end is not None or page:
                if not isinstance(end, str):
                    raise PublishError("invalid_metric")
                when = _utc(datetime.fromisoformat(end)).isoformat()
            rows.append((field, period, when, count, None if count is not None else "missing"))
    if not rows:
        raise PublishError("empty_capture")
    return rows


def collect(
    db: sqlite3.Connection,
    publisher: Publisher,
    post_id: str | None,
    now: datetime,
    *,
    published_at: datetime | None = None,
) -> dict[str, Any]:
    """Sample one linked post or use None for one Page capture per UTC date.

    Supplying publication time enables 24/72/168h polling. A delayed worker
    never asserts it measured an earlier window. Calls without it dedupe hourly.
    """
    stamp = _utc(now)
    page = post_id is None
    age: float | None = None
    if page:
        poll = stamp.date().isoformat()
    elif published_at is None:
        poll = stamp.replace(minute=0, second=0, microsecond=0).isoformat()
    else:
        age = (stamp - _utc(published_at)).total_seconds() / 3600
        if age < 24:
            return {"status": "not_due"}
        poll = f"{max(h for h in (24, 72, 168) if age >= h)}h"
    key = (publisher.page_id, publisher.page_id if page else post_id, publisher.simulated, poll)
    if db.execute(
        """SELECT 1 FROM social_captures
           WHERE page_id=? AND target=? AND simulated=? AND poll=?""",
        key,
    ).fetchone():
        return {"status": "already_captured", "poll": poll}
    # HTTP outside the transaction. Only numerical observations survive this boundary.
    data = (
        publisher.get_page_insights() if post_id is None else publisher.get_post_insights(post_id)
    )
    rows = _rows(data, page)
    digest = hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
    db.execute("SAVEPOINT social_capture")
    try:
        capture = db.execute(
            """INSERT INTO social_captures
               (page_id,target,simulated,poll,version,captured_at,age_hours,payload_sha256)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(page_id,target,simulated,poll) DO NOTHING RETURNING id""",
            (*key, publisher.version, stamp.isoformat(), age, digest),
        ).fetchone()
        if capture:
            db.executemany(
                "INSERT INTO social_metrics VALUES (?,?,?,?,?,?)",
                [(capture[0], *row) for row in rows],
            )
    except Exception:
        db.execute("ROLLBACK TO social_capture")
        raise
    finally:
        db.execute("RELEASE social_capture")
    if not capture:
        return {"status": "already_captured", "poll": poll}
    return {
        "status": "captured",
        "poll": poll,
        "id": capture[0],
        "missing": sum(row[3] is None for row in rows),
    }


def report(db: sqlite3.Connection) -> dict[str, Any]:
    """One snapshot per post at like ages, no summing lifetime counters across polls."""
    captures: dict[int, dict[str, Any]] = {}
    for row in db.execute(
        """SELECT c.*,m.field,m.period,m.end_time,m.value,m.unavailable
           FROM social_captures c JOIN social_metrics m ON m.capture=c.id
           ORDER BY c.captured_at DESC,c.id,m.field,m.end_time"""
    ):
        item = captures.setdefault(
            row["id"],
            {
                key: row[key]
                for key in (
                    "id",
                    "page_id",
                    "target",
                    "version",
                    "simulated",
                    "poll",
                    "captured_at",
                    "age_hours",
                )
            },
        )
        item.setdefault("samples", []).append(
            {key: row[key] for key in ("field", "period", "end_time", "value", "unavailable")}
        )
    groups: dict[tuple[str, str, bool, str], list[float | None]] = defaultdict(list)
    for item in captures.values():
        age = item["age_hours"]
        if age is None or age >= int(item["poll"][:-1]) + 6:
            continue
        bucket = groups[item["page_id"], item["version"], bool(item["simulated"]), item["poll"]]
        observed = {sample["field"]: sample["value"] for sample in item["samples"]}
        keys = ("reactions", "comments", "shares", "viewers")
        verified = item["simulated"] or all(METRICS[k]["verified_semantics"] for k in keys)
        counts = [
            count for k in keys if (count := observed.get(METRICS[k]["aliases"][0])) is not None
        ]
        if verified and len(counts) == len(keys) and counts[-1] > 0:
            bucket.append(1000 * sum(counts[:3]) / counts[-1])
        else:
            bucket.append(None)
    cohorts = []
    for (page_id, version, simulated, poll), values in sorted(groups.items()):
        measured = [v for v in values if v is not None]
        cohorts.append(
            {
                "page_id": page_id,
                "version": version,
                "simulated": simulated,
                "poll": poll,
                "posts": len(values),
                "eligible": len(measured),
                "median_interactions_per_1000_viewers": median(measured) if measured else None,
            }
        )
    return {"definitions": METRICS, "captures": list(captures.values()), "cohorts": cohorts}
