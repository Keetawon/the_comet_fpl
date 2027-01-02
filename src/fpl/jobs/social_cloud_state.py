"""Encrypted R2 state & private asset vault for stateless cloud Content Studio ticks.

Encrypts every byte before leaving the runner with a 256-bit key (BLAKE2b-512 CTR +
Encrypt-then-HMAC-SHA256), verifies readback, enforces ETag optimistic concurrency on
SQLite updates, and prunes retired PNG blobs so cloud state remains compact forever.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import struct
import tarfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fpl.publish.r2_dashboard import R2Config, _read, load_config, s3_client

MAGIC = b"CSENC01\x00"
NONCE_LEN = 32
TAG_LEN = 32
MAX_STATE_BYTES = 128_000_000
MAX_ASSETS_BYTES = 192_000_000
_KEY_HEX = re.compile(r"^[0-9a-f]{64}$")
_PREFIX_RE = re.compile(r"^[a-z0-9][a-z0-9/_-]{15,127}$")
_META_FILE = ".r2-state-meta.json"


def _parse_key(raw: str) -> bytes:
    clean = raw.strip().lower()
    if not _KEY_HEX.fullmatch(clean):
        raise ValueError("SOCIAL_STATE_KEY must be 64 hex characters (256 bits)")
    return bytes.fromhex(clean)


def _validate_prefix(raw: str) -> str:
    clean = raw.strip().strip("/")
    if not _PREFIX_RE.fullmatch(clean) or ".." in clean or "//" in clean:
        raise ValueError("invalid SOCIAL_STATE_PREFIX")
    return clean


def _keystream(enc_key: bytes, length: int) -> bytes:
    blocks = (length + 63) // 64
    chunks = [
        hashlib.blake2b(struct.pack("<Q", idx), key=enc_key, person=b"cometctr").digest()
        for idx in range(blocks)
    ]
    return b"".join(chunks)[:length]


def _xor_bytes(a: bytes, b: bytes) -> bytes:
    if not a:
        return b""
    val = int.from_bytes(a, "little") ^ int.from_bytes(b, "little")
    return val.to_bytes(len(a), "little")


def encrypt_blob(plaintext: bytes, master_key: bytes, *, context: bytes) -> bytes:
    if len(master_key) != 32:
        raise ValueError("256-bit master key required")
    nonce = secrets.token_bytes(NONCE_LEN)
    enc_key = hmac.digest(master_key, b"comet-enc-v1:" + context + b":" + nonce, "sha256")
    mac_key = hmac.digest(master_key, b"comet-mac-v1:" + context + b":" + nonce, "sha256")
    stream = _keystream(enc_key, len(plaintext))
    ciphertext = _xor_bytes(plaintext, stream)
    body = MAGIC + nonce + ciphertext
    tag = hmac.digest(mac_key, context + b"\x00" + body, "sha256")
    return body + tag


def decrypt_blob(payload: bytes, master_key: bytes, *, context: bytes) -> bytes:
    if len(master_key) != 32 or len(payload) < len(MAGIC) + NONCE_LEN + TAG_LEN:
        raise ValueError("authenticated decryption failed")
    if payload[: len(MAGIC)] != MAGIC:
        raise ValueError("authenticated decryption failed")
    body = payload[:-TAG_LEN]
    tag = payload[-TAG_LEN:]
    nonce = body[len(MAGIC) : len(MAGIC) + NONCE_LEN]
    ciphertext = body[len(MAGIC) + NONCE_LEN :]
    mac_key = hmac.digest(master_key, b"comet-mac-v1:" + context + b":" + nonce, "sha256")
    expected_tag = hmac.digest(mac_key, context + b"\x00" + body, "sha256")
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("authenticated decryption failed")
    enc_key = hmac.digest(master_key, b"comet-enc-v1:" + context + b":" + nonce, "sha256")
    stream = _keystream(enc_key, len(ciphertext))
    return _xor_bytes(ciphertext, stream)


def prune_sqlite_pngs(db_path: Path, *, keep_published: int = 1) -> dict[str, int]:
    """Checkpoint WAL and prune retired PNG blobs & unreferenced draft revisions."""
    if not db_path.is_file():
        raise FileNotFoundError(db_path)
    with closing(sqlite3.connect(db_path, timeout=15, isolation_level=None)) as db:
        db.execute("PRAGMA busy_timeout=15000")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        tables = {
            r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if not {"jobs", "versions", "png"} <= tables:
            return {"kept_pngs": 0, "deleted_pngs": 0}

        pinned_versions: set[str] = {
            str(r[0])
            for r in db.execute("SELECT version FROM jobs WHERE version IS NOT NULL").fetchall()
        }
        for ref_tbl in ("posts", "reviews", "attempts"):
            if ref_tbl in tables:
                pinned_versions.update(
                    str(r[0])
                    for r in db.execute(
                        f"SELECT version FROM {ref_tbl} WHERE version IS NOT NULL"
                    ).fetchall()
                )
        all_versions = {str(r[0]) for r in db.execute("SELECT id FROM versions").fetchall()}
        stale_versions = sorted(all_versions - pinned_versions)
        if stale_versions:
            db.execute("BEGIN IMMEDIATE")
            db.executemany("DELETE FROM versions WHERE id=?", [(v,) for v in stale_versions])
            db.execute("COMMIT")

        keep_versions: set[str] = {
            str(r[0])
            for r in db.execute(
                "SELECT version FROM jobs WHERE version IS NOT NULL AND state NOT IN "
                "('published','expired','superseded','rejected','failed')"
            ).fetchall()
        }
        recent_pub = db.execute(
            "SELECT version FROM jobs WHERE state='published' "
            "AND version IS NOT NULL ORDER BY updated DESC LIMIT ?",
            (keep_published,),
        ).fetchall()
        for (vid,) in recent_pub:
            keep_versions.add(str(vid))

        keep_shas: set[str] = set()
        for vid in keep_versions:
            row = db.execute("SELECT images FROM versions WHERE id=?", (vid,)).fetchone()
            if row and row[0]:
                for sha in json.loads(row[0]):
                    if isinstance(sha, str):
                        keep_shas.add(sha)

        all_shas = {str(r[0]) for r in db.execute("SELECT sha FROM png").fetchall()}
        to_delete = sorted(all_shas - keep_shas)
        if to_delete or stale_versions:
            if to_delete:
                db.execute("BEGIN IMMEDIATE")
                db.executemany("DELETE FROM png WHERE sha=?", [(s,) for s in to_delete])
                db.execute("COMMIT")
            db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    for sidecar in (Path(str(db_path) + "-wal"), Path(str(db_path) + "-shm")):
        if sidecar.exists() and sidecar.stat().st_size == 0:
            sidecar.unlink(missing_ok=True)
    return {"kept_pngs": len(keep_shas & all_shas), "deleted_pngs": len(to_delete)}


def pack_assets(assets_dir: Path) -> bytes:
    reg = assets_dir / "registry.json"
    if not reg.is_file():
        raise ValueError("missing assets/registry.json")
    buf = io.BytesIO()
    with (
        gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=6) as gz,
        tarfile.open(mode="w", fileobj=gz) as tar,
    ):
        for path in sorted(assets_dir.rglob("*")):
            if not path.is_file() or path.suffix == ".lock":
                continue
            rel = path.relative_to(assets_dir).as_posix()
            info = tarfile.TarInfo(name=rel)
            data = path.read_bytes()
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o600
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def unpack_assets(archive_gz: bytes, assets_dir: Path) -> int:
    assets_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    raw_tar = gzip.decompress(archive_gz)
    if len(raw_tar) > MAX_ASSETS_BYTES:
        raise ValueError("oversized assets archive")
    count = 0
    with tarfile.open(mode="r:", fileobj=io.BytesIO(raw_tar)) as tar:
        for member in tar.getmembers():
            if not member.isfile():
                raise ValueError("assets archive must contain regular files only")
            rel = Path(member.name)
            if rel.is_absolute() or ".." in rel.parts or not rel.parts:
                raise ValueError("unsafe path in assets archive")
            target = (assets_dir / rel).resolve()
            if not target.is_relative_to(assets_dir.resolve()):
                raise ValueError("assets member escapes destination")
            extracted = tar.extractfile(member)
            if extracted is None:
                raise ValueError("unreadable assets member")
            data = extracted.read(MAX_ASSETS_BYTES + 1)
            if len(data) > MAX_ASSETS_BYTES:
                raise ValueError("oversized asset file")
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            target.write_bytes(data)
            count += 1
    if not (assets_dir / "registry.json").is_file():
        raise ValueError("unpacked assets missing registry.json")
    return count


def pack_sqlite(db_path: Path) -> tuple[bytes, str]:
    prune_sqlite_pngs(db_path)
    raw = db_path.read_bytes()
    if not raw.startswith(b"SQLite format 3\x00") or len(raw) > MAX_STATE_BYTES:
        raise ValueError("invalid or oversized SQLite state")
    sha = hashlib.sha256(raw).hexdigest()
    return gzip.compress(raw, mtime=0, compresslevel=6), sha


def unpack_sqlite(compressed: bytes, db_path: Path) -> str:
    raw = gzip.decompress(compressed)
    if not raw.startswith(b"SQLite format 3\x00") or len(raw) > MAX_STATE_BYTES:
        raise ValueError("invalid decrypted SQLite database")
    db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    db_path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _put_verified(
    client: Any,
    bucket: str,
    key: str,
    body: bytes,
    *,
    if_match: str | None = None,
    if_none_match: bool = False,
) -> str:
    cond: dict[str, str] = {}
    if if_match is not None:
        cond["IfMatch"] = if_match
    elif if_none_match:
        cond["IfNoneMatch"] = "*"
    client.put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="application/octet-stream",
        CacheControl="private, no-store",
        **cond,
    )
    retained = _read(client, bucket, key, len(body) + 1024)
    if retained is None or retained[0] != body:
        raise ValueError("encrypted cloud state readback mismatch")
    etag = retained[1].get("ETag")
    if not isinstance(etag, str) or not etag:
        raise ValueError("cloud state missing ETag concurrency token")
    return etag


def seed_to_cloud(
    client: Any,
    bucket: str,
    prefix: str,
    master_key: bytes,
    state_dir: Path,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    assets_key = f"{prefix}/assets.tar.gz.enc"
    state_key = f"{prefix}/state.sqlite3.gz.enc"

    assets_plain = pack_assets(state_dir / "assets")
    assets_enc = encrypt_blob(assets_plain, master_key, context=b"assets")
    if decrypt_blob(assets_enc, master_key, context=b"assets") != assets_plain:
        raise ValueError("local assets encryption self-check failed")

    state_plain, state_sha = pack_sqlite(state_dir / "social.sqlite3")
    state_enc = encrypt_blob(state_plain, master_key, context=b"sqlite")
    if decrypt_blob(state_enc, master_key, context=b"sqlite") != state_plain:
        raise ValueError("local sqlite encryption self-check failed")

    assets_etag = _put_verified(client, bucket, assets_key, assets_enc, if_none_match=not overwrite)
    state_etag = _put_verified(client, bucket, state_key, state_enc, if_none_match=not overwrite)
    return {
        "status": "SEEDED",
        "assets_enc_bytes": len(assets_enc),
        "state_enc_bytes": len(state_enc),
        "state_sha256": state_sha,
        "assets_etag": assets_etag,
        "state_etag": state_etag,
    }


def pull_from_cloud(
    client: Any,
    bucket: str,
    prefix: str,
    master_key: bytes,
    workspace: Path,
) -> dict[str, Any]:
    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.mkdir(mode=0o700, parents=True)

    assets_obj = _read(client, bucket, f"{prefix}/assets.tar.gz.enc", MAX_ASSETS_BYTES)
    state_obj = _read(client, bucket, f"{prefix}/state.sqlite3.gz.enc", MAX_STATE_BYTES)
    if assets_obj is None or state_obj is None:
        raise ValueError("encrypted cloud state or assets missing from R2")
    etag = state_obj[1].get("ETag")
    if not isinstance(etag, str) or not etag:
        raise ValueError("cloud state missing ETag concurrency token")

    assets_plain = decrypt_blob(assets_obj[0], master_key, context=b"assets")
    file_count = unpack_assets(assets_plain, workspace / "assets")

    state_plain = decrypt_blob(state_obj[0], master_key, context=b"sqlite")
    state_sha = unpack_sqlite(state_plain, workspace / "social.sqlite3")

    meta = {"etag": etag, "sha256": state_sha}
    (workspace / _META_FILE).write_text(json.dumps(meta), encoding="utf-8")
    return {"status": "PULLED", "asset_files": file_count, "state_sha256": state_sha}


def push_to_cloud(
    client: Any,
    bucket: str,
    prefix: str,
    master_key: bytes,
    workspace: Path,
) -> dict[str, Any]:
    meta_path = workspace / _META_FILE
    db_path = workspace / "social.sqlite3"
    if not meta_path.is_file() or not db_path.is_file():
        raise ValueError("cannot push without a pulled cloud workspace")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    etag = meta.get("etag")
    if not isinstance(etag, str) or not etag:
        raise ValueError("missing pulled ETag concurrency token")

    state_plain, new_sha = pack_sqlite(db_path)
    if new_sha == meta.get("sha256"):
        return {"status": "UNCHANGED", "state_sha256": new_sha}

    state_enc = encrypt_blob(state_plain, master_key, context=b"sqlite")
    new_etag = _put_verified(
        client, bucket, f"{prefix}/state.sqlite3.gz.enc", state_enc, if_match=etag
    )
    meta_path.write_text(json.dumps({"etag": new_etag, "sha256": new_sha}), encoding="utf-8")
    return {
        "status": "PUSHED",
        "state_enc_bytes": len(state_enc),
        "state_sha256": new_sha,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_seed = sub.add_parser("seed")
    p_seed.add_argument("--state", required=True, type=Path)
    p_seed.add_argument("--r2-config", type=Path)
    p_seed.add_argument("--overwrite", action="store_true")

    p_pull = sub.add_parser("pull")
    p_pull.add_argument("--workspace", required=True, type=Path)
    p_pull.add_argument("--r2-config", type=Path)

    p_push = sub.add_parser("push")
    p_push.add_argument("--workspace", required=True, type=Path)
    p_push.add_argument("--r2-config", type=Path)

    args = parser.parse_args()
    try:
        master_key = _parse_key(os.environ["SOCIAL_STATE_KEY"])
        prefix = _validate_prefix(os.environ["SOCIAL_STATE_PREFIX"])
        with TemporaryDirectory(prefix="comet-social-r2-") as temporary:
            if args.r2_config is not None:
                config = load_config(args.r2_config)
            else:
                profile = Path(temporary) / "credentials"
                profile.write_text(
                    "[comet-r2]\naws_access_key_id="
                    + os.environ["R2_ACCESS_KEY_ID"]
                    + "\naws_secret_access_key="
                    + os.environ["R2_SECRET_ACCESS_KEY"]
                    + "\n",
                    encoding="utf-8",
                )
                profile.chmod(0o600)
                config = R2Config(
                    os.environ["R2_BUCKET"],
                    os.environ["R2_ENDPOINT_URL"],
                    "https://data.thecometfpl.com",
                    profile,
                )
            client = s3_client(config)
            if args.command == "seed":
                result = seed_to_cloud(
                    client,
                    config.bucket,
                    prefix,
                    master_key,
                    args.state,
                    overwrite=args.overwrite,
                )
            elif args.command == "pull":
                result = pull_from_cloud(client, config.bucket, prefix, master_key, args.workspace)
            else:
                result = push_to_cloud(client, config.bucket, prefix, master_key, args.workspace)
        print(json.dumps(result))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
