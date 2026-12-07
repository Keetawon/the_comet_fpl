"""Idempotent mirror of official Premier League club badges and player photos to R2."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from fpl.publish.export import _strict_json_loads
from fpl.publish.r2_dashboard import R2Config, load_config, s3_client

PL_CDN_ORIGIN = "https://resources.premierleague.com"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MIN_PNG_BYTES = 64
MAX_PNG_BYTES = 512_000
MEDIA_CACHE_CONTROL = "public, max-age=31536000, immutable"

# Include recent historical Premier League club codes alongside active-season codes so
# switching forecast vintages or multi-season views retains club crests during capture.
HISTORICAL_EPL_TEAM_CODES: frozenset[int] = frozenset(
    {
        1,
        2,
        3,
        4,
        6,
        7,
        8,
        9,
        11,
        13,
        14,
        17,
        20,
        21,
        31,
        36,
        39,
        40,
        43,
        45,
        49,
        52,
        54,
        56,
        57,
        88,
        90,
        91,
        94,
        102,
    }
)

_TEAM_CODE_FIELDS = frozenset(
    {"team_code", "opponent_team_code", "home_team_code", "away_team_code"}
)
_PLAYER_CODE_FIELDS = frozenset({"code", "player_code"})


def badge_r2_key(team_code: int) -> str:
    if type(team_code) is not int or team_code <= 0 or team_code > 99_999:
        raise ValueError("team_code must be a bounded positive int")
    return f"media/badges/70/t{team_code}.png"


def player_r2_key(player_code: int) -> str:
    if type(player_code) is not int or player_code <= 0 or player_code > 999_999_999:
        raise ValueError("player_code must be a bounded positive int")
    return f"media/players/110x140/{player_code}.png"


def badge_upstream_urls(team_code: int) -> tuple[str, ...]:
    if type(team_code) is not int or team_code <= 0 or team_code > 99_999:
        raise ValueError("team_code must be a bounded positive int")
    return (f"{PL_CDN_ORIGIN}/premierleague/badges/70/t{team_code}.png",)


def player_upstream_urls(player_code: int) -> tuple[str, ...]:
    if type(player_code) is not int or player_code <= 0 or player_code > 999_999_999:
        raise ValueError("player_code must be a bounded positive int")
    return (
        f"{PL_CDN_ORIGIN}/premierleague25/photos/players/110x140/{player_code}.png",
        f"{PL_CDN_ORIGIN}/premierleague/photos/players/110x140/p{player_code}.png",
    )


def _walk_codes(node: Any, team_codes: set[int], player_codes: set[int]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _TEAM_CODE_FIELDS and type(value) is int and 0 < value <= 99_999:
                team_codes.add(value)
            elif key in _PLAYER_CODE_FIELDS and type(value) is int and 0 < value <= 999_999_999:
                player_codes.add(value)
            elif isinstance(value, (dict, list)):
                _walk_codes(value, team_codes, player_codes)
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                _walk_codes(item, team_codes, player_codes)


def collect_media_codes(data_dir: Path, sdp_dir: Path | None = None) -> tuple[set[int], set[int]]:
    """Extract all positive team and player codes referenced by published JSON documents."""
    team_codes: set[int] = set(HISTORICAL_EPL_TEAM_CODES)
    player_codes: set[int] = set()
    directories = [data_dir]
    if sdp_dir is not None and sdp_dir.is_dir():
        directories.append(sdp_dir)
    for directory in directories:
        if not directory.is_dir():
            continue
        for json_file in sorted(directory.glob("*.json")):
            document = _strict_json_loads(json_file.read_text(encoding="utf-8"))
            _walk_codes(document, team_codes, player_codes)
    return team_codes, player_codes


def list_existing_media_keys(client: Any, bucket: str) -> set[str]:
    """List already-mirrored keys under media/ so sync only fetches missing assets."""
    keys: set[str] = set()
    token: str | None = None
    while True:
        params: dict[str, Any] = {"Bucket": bucket, "Prefix": "media/"}
        if token is not None:
            params["ContinuationToken"] = token
        response = client.list_objects_v2(**params)
        for item in response.get("Contents", []):
            key = item.get("Key")
            if isinstance(key, str):
                keys.add(key)
        if not response.get("IsTruncated"):
            break
        next_token = response.get("NextContinuationToken")
        if not isinstance(next_token, str) or not next_token:
            break
        token = next_token
    return keys


def is_valid_png(body: bytes) -> bool:
    return MIN_PNG_BYTES <= len(body) <= MAX_PNG_BYTES and body.startswith(PNG_SIGNATURE)


def _fetch_and_upload_one(
    http: httpx.Client,
    s3: Any,
    bucket: str,
    key: str,
    upstream_urls: tuple[str, ...],
) -> str:
    saw_transient_failure = False
    for upstream_url in upstream_urls:
        try:
            response = http.get(upstream_url)
        except httpx.HTTPError:
            saw_transient_failure = True
            continue
        # Premier League's S3/CloudFront origin returns 403 XML when an asset does not exist.
        if response.status_code in (403, 404):
            continue
        if response.status_code != 200:
            saw_transient_failure = True
            continue
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        body = response.content
        if content_type != "image/png" or not is_valid_png(body):
            saw_transient_failure = True
            continue
        try:
            s3.put_object(
                Bucket=bucket,
                Key=key,
                Body=body,
                ContentType="image/png",
                CacheControl=MEDIA_CACHE_CONTROL,
            )
        except Exception:
            return "failed"
        return "uploaded"
    return "failed" if saw_transient_failure else "not_found"


def sync_r2_media(
    data_dir: Path,
    config_or_path: R2Config | Path,
    *,
    sdp_dir: Path | None = None,
    s3: Any = None,
    http_client: httpx.Client | None = None,
    max_workers: int = 12,
) -> dict[str, Any]:
    """Upload any missing club badge or player photo PNGs referenced by dashboard data."""
    started_at = datetime.now(UTC).isoformat()
    config = config_or_path if isinstance(config_or_path, R2Config) else load_config(config_or_path)
    client = s3 if s3 is not None else s3_client(config)
    resolved_sdp = sdp_dir if sdp_dir is not None else data_dir.parent / "sdp"
    team_codes, player_codes = collect_media_codes(data_dir, resolved_sdp)

    desired: list[tuple[str, tuple[str, ...]]] = [
        (badge_r2_key(code), badge_upstream_urls(code)) for code in sorted(team_codes)
    ] + [(player_r2_key(code), player_upstream_urls(code)) for code in sorted(player_codes)]
    existing = list_existing_media_keys(client, config.bucket)
    missing = [(key, urls) for key, urls in desired if key not in existing]

    counts = {
        "desired": len(desired),
        "already_present": len(desired) - len(missing),
        "uploaded": 0,
        "not_found": 0,
        "failed": 0,
    }

    if missing:
        owns_http = http_client is None
        http = (
            http_client
            if http_client is not None
            else httpx.Client(
                timeout=httpx.Timeout(10.0),
                follow_redirects=False,
                headers={"Accept": "image/png"},
            )
        )
        try:
            workers = max(1, min(max_workers, len(missing)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [
                    pool.submit(
                        _fetch_and_upload_one,
                        http,
                        client,
                        config.bucket,
                        key,
                        urls,
                    )
                    for key, urls in missing
                ]
                for future in as_completed(futures):
                    outcome = future.result()
                    counts[outcome] += 1
        finally:
            if owns_http:
                http.close()

    return {
        "status": "COMPLETE" if counts["failed"] == 0 else "PARTIAL",
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "team_codes": len(team_codes),
        "player_codes": len(player_codes),
        **counts,
    }
