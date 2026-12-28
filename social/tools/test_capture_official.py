"""Run from the root with .venv/Scripts/python -m pytest social/tools/test_capture_official.py."""

import gzip
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytest.importorskip("fpl", reason="The manual capture helper uses the root project environment")

from social.tools import capture_official  # noqa: E402
from tests.test_refresh_official_fpl import official_payloads  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    factory = MagicMock()
    api = factory.return_value.__enter__.return_value
    bootstrap, fixtures = official_payloads()
    api.raw_bootstrap_static.return_value = bootstrap
    api.raw_fixtures.return_value = fixtures
    monkeypatch.setattr(capture_official, "FplApiClient", factory)
    return api


def test_capture_retains_one_exact_pair_and_cannot_overwrite(tmp_path, client):
    path = tmp_path / "capture"
    start = datetime.now(UTC)
    result = capture_official.capture(path)
    assert start <= datetime.fromisoformat(result["captured_at"]) <= datetime.now(UTC)
    assert {p.name for p in path.iterdir()} == {
        "reporting.json",
        "bootstrap-static.json.gz",
        "fixtures.json.gz",
    }
    receipt = (path / "reporting.json").read_bytes()
    document = json.loads(receipt)
    assert document["capture_id"] == result["capture_id"]
    assert document["season"] == "2026-27"
    for name, getter in (
        ("bootstrap-static", client.raw_bootstrap_static),
        ("fixtures", client.raw_fixtures),
    ):
        raw = gzip.decompress((path / f"{name}.json.gz").read_bytes())
        assert json.loads(raw) == getter.return_value
        assert hashlib.sha256(raw).hexdigest() == document["sources"][name]
    with pytest.raises(FileExistsError):
        capture_official.capture(path)
    assert (path / "reporting.json").read_bytes() == receipt
    client.raw_bootstrap_static.assert_called_once_with()
    client.raw_fixtures.assert_called_once_with()


def test_missing_fixture_rejects_whole_capture(tmp_path, client):
    client.raw_fixtures.return_value.pop()
    with pytest.raises(ValueError, match="coverage"):
        capture_official.capture(tmp_path / "capture")
    assert not list(tmp_path.iterdir())


def test_second_read_fails_without_output(tmp_path, client):
    client.raw_fixtures.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        capture_official.capture(tmp_path / "capture")
    assert not list(tmp_path.iterdir())


def test_mid_write_failure_leaves_no_partial_directory(tmp_path, monkeypatch, client):
    write_bytes = Path.write_bytes

    def fail_second(path, blob):
        if path.name == "fixtures.json.gz":
            raise OSError("out of space")
        return write_bytes(path, blob)

    monkeypatch.setattr(Path, "write_bytes", fail_second)
    with pytest.raises(OSError, match="out of space"):
        capture_official.capture(tmp_path / "capture")
    assert not list(tmp_path.iterdir())
