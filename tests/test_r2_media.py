"""Offline unit tests for R2 club badge and player photo media mirroring."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from fpl.publish.r2_dashboard import R2Config
from fpl.publish.r2_media import (
    PNG_SIGNATURE,
    badge_r2_key,
    collect_media_codes,
    is_valid_png,
    player_r2_key,
    sync_r2_media,
)

VALID_PNG = PNG_SIGNATURE + (b"\x00" * 128)


class _FakeS3:
    def __init__(self, existing_keys: set[str] | None = None) -> None:
        self.keys = set(existing_keys or ())
        self.uploads: dict[str, dict[str, Any]] = {}

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        prefix = kwargs.get("Prefix", "")
        contents = [{"Key": k} for k in sorted(self.keys) if k.startswith(prefix)]
        return {"Contents": contents, "IsTruncated": False}

    def put_object(self, **kwargs: Any) -> None:
        key = kwargs["Key"]
        self.keys.add(key)
        self.uploads[key] = kwargs


def test_collect_media_codes_and_png_validation(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "players.json").write_text(
        json.dumps(
            {
                "players": [
                    {
                        "code": 141746,
                        "team_code": 1,
                        "fixtures": [{"opponent_team_code": 31}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    teams, players = collect_media_codes(data_dir)
    assert 1 in teams and 31 in teams
    assert players == {141746}
    assert badge_r2_key(3) == "media/badges/70/t3.png"
    assert player_r2_key(141746) == "media/players/110x140/141746.png"
    assert is_valid_png(VALID_PNG)
    assert not is_valid_png(b"not-a-png")


def test_sync_r2_media_skips_existing_and_falls_back_to_legacy_bucket(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "players.json").write_text(
        json.dumps(
            {
                "players": [
                    {"code": 141746, "team_code": 1},
                    {"code": 555555, "team_code": 3},
                    {"code": 999999, "team_code": 3},
                ]
            }
        ),
        encoding="utf-8",
    )
    pre_existing = {badge_r2_key(c) for c in range(1, 105)}
    fake_s3 = _FakeS3(existing_keys=pre_existing)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/premierleague25/photos/players/110x140/141746.png":
            return httpx.Response(200, headers={"Content-Type": "image/png"}, content=VALID_PNG)
        if path == "/premierleague25/photos/players/110x140/555555.png":
            return httpx.Response(
                403, headers={"Content-Type": "application/xml"}, content=b"<Error/>"
            )
        if path == "/premierleague/photos/players/110x140/p555555.png":
            return httpx.Response(200, headers={"Content-Type": "image/png"}, content=VALID_PNG)
        return httpx.Response(403, headers={"Content-Type": "application/xml"}, content=b"<Error/>")

    config = R2Config(
        bucket="the-comet-dashboard",
        endpoint_url="https://example.r2.cloudflarestorage.com",
        public_base_url="https://data.thecometfpl.com",
        credentials_file=tmp_path / "unused",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        report = sync_r2_media(data_dir, config, s3=fake_s3, http_client=http, max_workers=2)

    assert report["status"] == "COMPLETE"
    assert report["uploaded"] == 2
    assert report["not_found"] == 1
    assert report["failed"] == 0
    assert "media/players/110x140/141746.png" in fake_s3.uploads
    assert "media/players/110x140/555555.png" in fake_s3.uploads
    assert "media/players/110x140/999999.png" not in fake_s3.uploads
