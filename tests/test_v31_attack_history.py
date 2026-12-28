"""Synthetic checked FPL packages with an own goal and a transferred goalscorer."""

import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path
from typing import Any

import pytest
from scripts.v31_attack_history import _read, audit


@pytest.fixture
def sample() -> dict[str, Any]:
    kickoff = "2026-08-21T19:00:00Z"
    elements = [
        {
            "id": i,
            "code": 1500 + i,
            "element_type": 4 if i == 1 else 3,
            "team": 1 if 1 < i <= 11 else 2,
        }
        for i in range(1, 23)
    ]
    legs = [
        {
            "element": i,
            "fixture": 17,
            "round": 1,
            "was_home": i <= 11,
            "opponent_team": 2 if i <= 11 else 1,
            "kickoff_time": kickoff,
            "team_h_score": 2,
            "team_a_score": 0,
            "minutes": 90,
            "starts": 1,
            "goals_scored": int(i == 1),
            "assists": int(i in {1, 2}),
            "own_goals": int(i == 22),
            "expected_assists": "0.25" if i == 1 else "0.01",
            "creativity": "9.3",
        }
        for i in range(1, 23)
    ]
    return {
        "manifest": {
            "schema_version": "1",
            "captured_at": "2026-08-25T19:00:00Z",
            "season": "2026-27",
            "mode": "player-history",
            "history_through_gw": 1,
            "element_payloads": 22,
            "player_fixture_rows": 22,
        },
        "boot": {
            "teams": [{"id": 1, "code": 44}, {"id": 2, "code": 77}],
            "events": [{"id": 1, "finished": True, "data_checked": True}],
            "elements": elements,
        },
        "fixture": {
            "id": 17,
            "event": 1,
            "finished": True,
            "team_h": 1,
            "team_a": 2,
            "team_h_score": 2,
            "team_a_score": 0,
            "kickoff_time": kickoff,
            "stats": [
                {"identifier": "goals_scored", "h": [{"element": 1, "value": 1}], "a": []},
                {
                    "identifier": "assists",
                    "h": [{"element": 1, "value": 1}, {"element": 2, "value": 1}],
                    "a": [],
                },
                {"identifier": "own_goals", "a": [{"element": 22, "value": 1}], "h": []},
            ],
        },
        "legs": legs,
    }


def _pack(folder: Path, sample: dict[str, Any]) -> str:
    manifest = json.dumps(sample["manifest"]).encode()
    (folder / "manifest.json").write_bytes(manifest)
    for payload, name in ((sample["boot"], "bootstrap-static"), ([sample["fixture"]], "fixtures")):
        (folder / f"{name}.json.gz").write_bytes(gzip.compress(json.dumps(payload).encode()))
    with tarfile.open(folder / "element-summary.tar.gz", "w:gz") as tar:
        for i, leg in enumerate(sample["legs"], 1):
            payload = json.dumps({"history": [leg]}).encode()
            item = tarfile.TarInfo(f"./{i}.json")
            item.size = len(payload)
            tar.addfile(item, io.BytesIO(payload))
    sums = "".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
        for p in sorted(folder.glob("*.gz"))
    ).encode()
    (folder / "SHA256SUMS").write_bytes(sums)
    return hashlib.sha256(manifest + sums).hexdigest()


def test_scoreboard_includes_own_goal_and_uses_club_at_kickoff(
    tmp_path: Path, sample: dict[str, Any]
) -> None:
    report = _read(tmp_path, _pack(tmp_path, sample))
    home, away = report["sides"]
    assert (home["team_code"], away["team_code"]) == (44, 77)
    assert (home["team_goals"], home["player_goals"], home["opponent_own_goals"]) == (2, 1, 1)
    assert home["assists"] == 2
    assert away["team_goals"] == away["assists"] == away["player_goals"] == 0
    assert home["kickoff_time"] == "2026-08-21T19:00:00+00:00"
    assert report["by_position"]["FWD"]["two_plus"] == 1
    assert report["by_position"]["FWD"]["xa_hundredths"] == 25
    assert report["by_position"]["MID"]["xa_hundredths"] == 21
    assert report["by_position"]["FWD"]["minutes"] == 90
    assert report["by_position"]["FWD"]["creativity_tenths"] == 93
    assert report["by_position"]["MID"]["assists"] == 1
    assert report["summary"]["two_plus"] == 1
    assert report["summary"]["one_plus"] == 2
    assert report["summary"]["different_club_rows"] == 1
    assert report["summary"]["fixtures"] == 1
    assert report["summary"]["player_rows"] == 22


def test_replaced_capture_and_checksum_mismatch_fail(
    tmp_path: Path, sample: dict[str, Any]
) -> None:
    digest = _pack(tmp_path, sample)
    with pytest.raises(ValueError, match="digest"):
        audit(tmp_path)
    (tmp_path / "fixtures.json.gz").write_bytes(b"bad")
    with pytest.raises(ValueError, match="checksum"):
        _read(tmp_path, digest)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("element", 2),
        ("fixture", 19),
        ("round", 2),
        ("opponent_team", 1),
        ("was_home", False),
        ("kickoff_time", "2026-08-20T20:00:00Z"),
        ("team_h_score", 3),
        ("goals_scored", True),
        ("assists", None),
        ("own_goals", -1),
        ("starts", 0),
    ],
)
def test_reject_malformed_or_wrong_leg(
    tmp_path: Path, sample: dict[str, Any], key: str, value: Any
) -> None:
    sample["legs"][0][key] = value
    with pytest.raises(ValueError, match=r"identity|score|validation|starters"):
        _read(tmp_path, _pack(tmp_path, sample))


@pytest.mark.parametrize(
    "bad",
    [
        "season",
        "partial",
        "unchecked",
        "future",
        "unplayed",
        "unknown",
        "duplicate",
        "count",
        "missing",
        "repeated",
        "miscredited",
        "scoreboard",
    ],
)
def test_reject_unverified_fixture_or_credit(
    tmp_path: Path, sample: dict[str, Any], bad: str
) -> None:
    fixture = sample["fixture"]
    stats = fixture["stats"]
    if bad == "season":
        sample["manifest"]["season"] = "2025-26"
    elif bad == "partial":
        fixture["finished"] = False
    elif bad == "unchecked":
        sample["boot"]["events"][0]["data_checked"] = False
    elif bad == "future":
        sample["manifest"]["captured_at"] = "2026-08-20T10:00:00Z"
    elif bad == "unplayed":
        sample["boot"]["events"][0]["finished"] = False
    elif bad == "unknown":
        fixture["team_a"] = 4
    elif bad == "duplicate":
        sample["boot"]["elements"][1]["code"] = 1501
    elif bad == "count":
        sample["manifest"]["player_fixture_rows"] = 21
    elif bad == "missing":
        stats.pop()
    elif bad == "repeated":
        stats[0]["h"].append({"element": 1, "value": 1})
    elif bad == "miscredited":
        stats[1]["h"][1]["element"] = 3
    else:
        fixture["team_h_score"] = 3
        for leg in sample["legs"]:
            leg["team_h_score"] = 3
    with pytest.raises(ValueError, match=r"validation|identity|final|count|credit|score"):
        _read(tmp_path, _pack(tmp_path, sample))


@pytest.mark.parametrize(
    ("field", "value"),
    [("expected_assists", None), ("expected_assists", "0.105"), ("creativity", "nan")],
)
def test_unmeasured_or_invalid_creation(
    tmp_path: Path, sample: dict[str, Any], field: str, value: Any
) -> None:
    sample["legs"][0][field] = value
    digest = _pack(tmp_path, sample)
    with pytest.raises(ValueError, match=r"expected_assists|creativity"):
        _read(tmp_path, digest)


def test_official_assist_is_retained_when_recorded_xa_is_zero(
    tmp_path: Path, sample: dict[str, Any]
) -> None:
    sample["legs"][0]["expected_assists"] = "0.00"
    report = _read(tmp_path, _pack(tmp_path, sample))
    assert report["by_position"]["FWD"]["assists_with_zero_xa"] == 1
    assert report["by_position"]["MID"]["assists_with_zero_xa"] == 0
