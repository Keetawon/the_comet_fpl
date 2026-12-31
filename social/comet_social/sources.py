"""Read-only adapters for the public dashboard, official captures and optional news.

No FPL production dependency, database connection, R2 credentials or arbitrary URLs.
The returned dictionaries are internal. Only Match Facts leave this module's caller.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

BASE = "https://data.thecometfpl.com/"
Json = dict[str, Any]
Reader = Callable[[str, int], bytes]
SHA = re.compile(r"[a-f0-9]{64}")
LIMITS = {
    "data/manifest.json": 512_000,
    "data/summary.json": 1_000_000,
    "data/fixture_matrix.json": 2_000_000,
    "data/players.json": 15_000_000,
    "data/team_actuals.json": 4_000_000,
    "data/team_provisional_actuals.json": 4_000_000,
    "data/player_actuals.json": 15_000_000,
    "data/player_provisional_actuals.json": 8_000_000,
    "sdp/publication_status.json": 128_000,
    "sdp/rest_summary.json": 5_000_000,
}
REST = "sdp/rest_summary.json"
INVENTORY = set(LIMITS) | {
    "data/next_gw.json",
    "data/optimizer_audit.json",
    "data/player_horizons.json",
    "data/player_forecast_vs_actual.json",
    "data/team_forecast_vs_actual.json",
    "sdp/sdp_stats.json",
    "sdp/competitive_schedule.json",
}


def instant(value: str | datetime) -> datetime:
    t = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("Timezone required")
    return t.astimezone(UTC)


def utc(value: str | datetime) -> str:
    return instant(value).isoformat().replace("+00:00", "Z")


def _sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _encoded(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def _digest(value: Any) -> str:
    # Public inventory and dashboard manifests include a terminal LF.
    return _sha(_encoded(value) + b"\n")


def _unique(pairs: list[tuple[str, Any]]) -> Json:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def _invalid(value: str) -> None:
    raise ValueError("Non-finite JSON number")


def _parse(content: bytes) -> Any:
    return json.loads(content.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid)


def _decoded(content: bytes, limit: int) -> bytes:
    if content.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(content)) as stream:
            content = stream.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Oversized public object")
    return content


def _reader(client: httpx.Client) -> Reader:
    def read(name: str, limit: int) -> bytes:
        for attempt in range(3):
            try:
                with client.stream(
                    "GET",
                    BASE + name,
                    timeout=20,
                    follow_redirects=False,
                    headers={"Cache-Control": "no-cache", "Accept-Encoding": "identity"},
                ) as r:
                    if r.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                        time.sleep(1 << attempt)
                        continue
                    r.raise_for_status()
                    body = bytearray()
                    chunks = [r.content] if r.is_stream_consumed else r.iter_raw()
                    for part in chunks:
                        if len(body) + len(part) > limit + 4096:
                            raise ValueError("Wire size exceeds limit")
                        body.extend(part)
                    return _decoded(bytes(body), limit)
            except httpx.TransportError:
                if attempt >= 2:
                    raise
                time.sleep(1 << attempt)
        raise RuntimeError("Public source unavailable")

    return read


def _validate_pointer(p: Json) -> None:
    files = p.get("files")
    if (
        p.get("schema") != "fpl.public-dashboard-current"
        or p.get("schema_version") != 1
        or not isinstance(files, dict)
        or set(files) not in (INVENTORY, INVENTORY - {REST})
    ):
        raise ValueError("Unexpected dashboard inventory")
    for key, row in files.items():
        if (
            set(row) != {"size_bytes", "sha256"}
            or not SHA.fullmatch(row["sha256"])
            or type(row["size_bytes"]) is not int
            or not 0 < row["size_bytes"] <= LIMITS.get(key, 100_000_000)
        ):
            raise ValueError("Invalid dashboard inventory entry")
    digest = _digest(files)
    if p.get("generation_sha256") != digest or p.get("base_path") != f"generations/{digest}":
        raise ValueError("Mismatched dashboard generation")
    instant(p["published_at"])


def _dashboard(read: Reader, pointer: Json | None) -> Json:
    docs: Json = {}
    hashes = {}
    prefix = ""
    if pointer:
        _validate_pointer(pointer)
        prefix = pointer["base_path"] + "/"
    for rel, limit in LIMITS.items():
        if pointer and rel not in pointer["files"]:
            continue
        try:
            blob = read(prefix + rel, limit)
        except FileNotFoundError:
            if rel == REST and not pointer:
                continue
            raise
        hashes[rel] = _sha(blob)
        if pointer and pointer["files"][rel] != {"sha256": hashes[rel], "size_bytes": len(blob)}:
            raise ValueError(f"Public digest mismatch for {rel}")
        key = Path(rel).stem
        doc = _parse(blob)
        if rel.startswith("data/"):
            expected = "fpl.dashboard-" + (
                "read-models" if key == "manifest" else key.replace("_", "-")
            )
            if doc.get("schema") != expected or doc.get("json_schema_version") != (
                1 if "provisional" in key else 9
            ):
                raise ValueError(f"Unsupported public schema for {key}")
        docs[key] = doc
    manifest = docs["manifest"]
    status = docs["publication_status"]
    digest = _digest(
        {k: v for k, v in manifest.items() if k not in ("generated_at", "content_sha256")}
    )
    if (
        manifest["content_sha256"] != digest
        or status.get("schema") != "fpl.dashboard-publication-status/v1"
        or status["data_manifest_sha256"] != digest
        or instant(manifest["generated_at"]) != instant(status["exported_at"])
    ):
        raise ValueError("Inconsistent dashboard manifest or status")
    for rel, sha in hashes.items():
        if (
            rel.startswith("data/")
            and rel != "data/manifest.json"
            and manifest["files"][Path(rel).name]["sha256"] != sha
        ):
            raise ValueError("Mismatched dashboard data file")
    docs["offline"] = not pointer
    docs["provenance"] = {
        "generation": pointer["generation_sha256"] if pointer else _digest(hashes),
        "published_at": utc(pointer["published_at"] if pointer else status["exported_at"]),
        "manifest": digest,
        "files": hashes,
        "offline": not pointer,
    }
    docs["warnings"] = []
    # The summary can contain plans. Keep only run metadata.
    docs["summary"] = {"latest_run": docs["summary"].get("latest_run")}
    return docs


def _official(read: Reader, local_snapshot: bool = False) -> Json:
    if local_snapshot:
        receipt = _parse(read("manifest.json", 256_000))
        prefix = ""
    else:
        receipt = _parse(read("live-fpl/current.json", 4_000_000))
        expected_id = _sha(_encoded([receipt["captured_at"], receipt["sources"]]))
        if (
            receipt.get("schema") != "fpl.current-official-reporting"
            or receipt.get("schema_version") != 1
            or receipt.get("capture_id") != expected_id
        ):
            raise ValueError("Invalid hourly FPL receipt")
        prefix = f"live-fpl/captures/{expected_id}/"
    raw = {}
    digests = {}
    for endpoint in ("bootstrap-static", "fixtures"):
        blob = read(prefix + endpoint + ".json.gz", 10_000_000)
        digests[endpoint] = _sha(blob)
        if not local_snapshot and receipt["sources"][endpoint] != digests[endpoint]:
            raise ValueError("Official replay digest mismatch")
        raw[endpoint] = _parse(blob)
    event_live: dict[int, Any] = {}
    if not local_snapshot:
        for endpoint, expected_sha in receipt.get("sources", {}).items():
            if endpoint in ("bootstrap-static", "fixtures"):
                continue
            m = re.fullmatch(r"event-([1-9][0-9]?)-live", str(endpoint))
            if not m:
                raise ValueError(f"Unsupported official source key: {endpoint}")
            gw_id = int(m.group(1))
            if not 1 <= gw_id <= 38:
                raise ValueError("Invalid event-live gameweek")
            blob = read(prefix + endpoint + ".json.gz", 10_000_000)
            digests[endpoint] = _sha(blob)
            if expected_sha != digests[endpoint]:
                raise ValueError("Official replay digest mismatch")
            event_live[gw_id] = _parse(blob)
    bootstrap = raw["bootstrap-static"]
    year = min(instant(event["deadline_time"]) for event in bootstrap["events"]).year
    season = f"{year}-{(year + 1) % 100:02d}"
    if (
        season != receipt.get("season")
        or len(bootstrap["teams"]) != 20
        or len(raw["fixtures"]) != 380
        or len(bootstrap["elements"]) < 400
        or {e["id"] for e in bootstrap["events"]} != set(range(1, 39))
    ):
        raise ValueError("Incomplete or wrong-season official capture")
    stamp = utc(receipt["captured_at"])
    current = [e["id"] for e in bootstrap["events"] if e.get("is_current") is True]
    if len(current) > 1:
        raise ValueError("Ambiguous official gameweek")
    return {
        "season": season,
        "current_gw": current[0] if current else None,
        "captured_at": stamp,
        "capture_id": receipt.get("capture_id") or _digest([stamp, digests]),
        "hashes": digests,
        "events": bootstrap["events"],
        "teams": bootstrap["teams"],
        "players": bootstrap["elements"],
        "fixtures": raw["fixtures"],
        **({"event_live": event_live} if event_live else {}),
    }


def _optional_news(docs: Json, read: Reader, path: str) -> None:
    try:
        blob = read(path, 1_000_000)
        news = _parse(blob)
        if (
            news.get("schema") != "fpl.public-news"
            or news.get("schema_version") not in {1, 2}
            or news.get("semantics") != "reported_news_not_forecast"
            or news.get("demo") is not False
            or not isinstance(news["sources"], list)
            or not isinstance(news["stories"], list)
        ):
            raise ValueError("Unverified news feed")
        docs["news"] = news
        docs["provenance"]["news_sha256"] = _sha(blob)
    except (httpx.HTTPError, ValueError, KeyError, AttributeError, TypeError, OSError, EOFError):
        docs["warnings"].append("news_unavailable")


def load_public(client: httpx.Client | None = None) -> Json:
    """Pin the dashboard and separate hourly capture. No fallback to local data."""
    if client is None:
        with httpx.Client() as http:
            return load_public(http)
    read = _reader(client)
    pointer = _parse(read("current.json", 128_000))
    _validate_pointer(pointer)
    docs = _dashboard(read, pointer)
    docs["official"] = _official(read)
    _optional_news(docs, read, "news/current.json")
    return docs


def load_local(path: Path, official: Path | None = None) -> Json:
    """Offline evidence only. Point at a sanitized export and a retained daily snapshot."""

    def files(root: Path, checks: dict[str, str] | None = None) -> Reader:
        def read(name: str, limit: int) -> bytes:
            with (root / name).open("rb") as stream:
                raw = stream.read(limit + 4097)
            if checks is not None and name.endswith(".gz") and _sha(raw) != checks.get(name):
                raise ValueError("Local snapshot digest mismatch")
            return _decoded(raw, limit)

        return read

    root = Path(path)
    read = files(root)
    docs = _dashboard(read, None)
    snapshot = Path(official) if official else root / "official"
    if (snapshot / "manifest.json").is_file():
        sums = files(snapshot)("SHA256SUMS", 128_000).decode("utf-8")
        checks = {}
        for line in sums.splitlines():
            sha, filename = line.split(maxsplit=1)
            name = Path(filename).name
            if not SHA.fullmatch(sha) or name in checks:
                raise ValueError("Invalid snapshot checksums")
            checks[name] = sha
        docs["official"] = _official(files(snapshot, checks), True)
    elif (root / "live-fpl/current.json").is_file():
        docs["official"] = _official(read)
    else:
        raise ValueError("Offline preview needs a retained official capture")
    _optional_news(docs, read, "news.json")
    return docs
