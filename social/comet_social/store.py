"""One durable SQLite volume. Transactions never encompass network calls."""

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import metrics
from .sources import utc


def encode(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def digest(value: object) -> str:
    return hashlib.sha256(value if isinstance(value, bytes) else encode(value).encode()).hexdigest()


def connect(directory: Path) -> sqlite3.Connection:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "social.sqlite3", timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA synchronous=FULL")
    return db


def migrate(directory: Path) -> None:
    db = connect(directory)
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] > 1:
            raise ValueError("Database newer than this application")
        db.executescript(Path(__file__).with_name("schema.sql").read_text("utf-8"))
        with db:
            metrics.init_db(db)
    finally:
        db.close()


@contextmanager
def write(db: sqlite3.Connection) -> Iterator[None]:
    with db:
        db.execute("BEGIN IMMEDIATE")
        yield


def event(
    db: sqlite3.Connection, now: datetime, job: str | None, kind: str, detail: object = ""
) -> None:
    db.execute(
        "INSERT INTO events(time,job,kind,detail) VALUES(?,?,?,?)",
        (utc(now), job, kind, detail if isinstance(detail, str) else encode(detail)),
    )


def setting(db: sqlite3.Connection, key: str, default: str = "") -> str:
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return str(row[0]) if row else default


def set_value(db: sqlite3.Connection, key: str, value: str) -> None:
    db.execute(
        "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def image(db: sqlite3.Connection, sha: str) -> bytes:
    row = db.execute("SELECT data FROM png WHERE sha=?", (sha,)).fetchone()
    if not row or digest(row[0]) != sha:
        raise ValueError("Image missing or damaged")
    return bytes(row[0])
