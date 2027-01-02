"""Offline tests for encrypted R2 cloud Content Studio state & PNG pruning."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from fpl.jobs.social_cloud_state import (
    decrypt_blob,
    encrypt_blob,
    prune_sqlite_pngs,
    pull_from_cloud,
    push_to_cloud,
    seed_to_cloud,
)

from .test_r2_dashboard import FakeS3

KEY = bytes.fromhex("a1" * 32)
PREFIX = "social-vault/0123456789abcdef0123456789abcdef"


def _make_state(root: Path) -> Path:
    state = root / "state"
    (state / "assets/library").mkdir(parents=True)
    (state / "assets/registry.json").write_text(
        '{"schema":"comet.assets.v1","assets":[]}\n', encoding="utf-8"
    )
    (state / "assets/library/sample.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    db_path = state / "social.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE jobs(
                id TEXT PRIMARY KEY, state TEXT NOT NULL, version TEXT, updated TEXT NOT NULL
            );
            CREATE TABLE versions(id TEXT PRIMARY KEY, job TEXT NOT NULL, images TEXT NOT NULL);
            CREATE TABLE png(sha TEXT PRIMARY KEY, data BLOB NOT NULL);
            INSERT INTO jobs VALUES('j-active', 'review', 'v-active', '2027-01-02T10:00:00Z');
            INSERT INTO jobs VALUES('j-expired', 'expired', 'v-expired', '2026-12-29T10:00:00Z');
            INSERT INTO versions VALUES('v-active', 'j-active', '["sha-keep"]');
            INSERT INTO versions VALUES('v-expired', 'j-expired', '["sha-drop"]');
            INSERT INTO png VALUES('sha-keep', X'89504E47');
            INSERT INTO png VALUES('sha-drop', X'89504E470000');
            """
        )
    return state


def test_authenticated_encryption_rejects_tampering_and_wrong_context() -> None:
    ct = encrypt_blob(b"secret state bytes", KEY, context=b"sqlite")
    assert b"secret state bytes" not in ct
    assert decrypt_blob(ct, KEY, context=b"sqlite") == b"secret state bytes"

    with pytest.raises(ValueError, match="authenticated decryption failed"):
        decrypt_blob(ct, KEY, context=b"assets")

    tampered = bytearray(ct)
    tampered[len(tampered) // 2] ^= 0x01
    with pytest.raises(ValueError, match="authenticated decryption failed"):
        decrypt_blob(bytes(tampered), KEY, context=b"sqlite")

    wrong_key = bytes.fromhex("b2" * 32)
    with pytest.raises(ValueError, match="authenticated decryption failed"):
        decrypt_blob(ct, wrong_key, context=b"sqlite")


def test_seed_pull_prune_and_optimistic_push_roundtrip(tmp_path: Path) -> None:
    state = _make_state(tmp_path)
    stats = prune_sqlite_pngs(state / "social.sqlite3")
    assert stats == {"kept_pngs": 1, "deleted_pngs": 1}

    client = FakeS3()
    seeded = seed_to_cloud(client, "bucket", PREFIX, KEY, state)
    assert seeded["status"] == "SEEDED"
    for obj in client.objects.values():
        assert b"SQLite format 3" not in obj["Body"]
        assert b"comet.assets.v1" not in obj["Body"]

    work = tmp_path / "runner"
    pulled = pull_from_cloud(client, "bucket", PREFIX, KEY, work)
    assert pulled["status"] == "PULLED" and pulled["asset_files"] == 2

    # Unmodified DB skips network write
    unchanged = push_to_cloud(client, "bucket", PREFIX, KEY, work)
    assert unchanged["status"] == "UNCHANGED"

    # Modify DB (simulate a published or uncertain job update) and push
    with sqlite3.connect(work / "social.sqlite3") as db:
        db.execute(
            "UPDATE jobs SET state='published', updated='2027-01-02T11:00:00Z' WHERE id='j-active'"
        )
    pushed = push_to_cloud(client, "bucket", PREFIX, KEY, work)
    assert pushed["status"] == "PUSHED"

    # Concurrent writer changing ETag must block stale push
    state_key = f"{PREFIX}/state.sqlite3.gz.enc"
    meta_path = work / ".r2-state-meta.json"
    stale_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    stale_meta["etag"] = "stale-etag"
    stale_meta["sha256"] = "force-write"
    meta_path.write_text(json.dumps(stale_meta), encoding="utf-8")

    put_orig = client.put_object

    def enforce_if_match(**kwargs: Any) -> None:
        if "IfMatch" in kwargs and kwargs["IfMatch"] != client.objects[state_key]["ETag"]:
            raise RuntimeError("PreconditionFailed")
        put_orig(**kwargs)

    client.put_object = enforce_if_match  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="PreconditionFailed"):
        push_to_cloud(client, "bucket", PREFIX, KEY, work)
