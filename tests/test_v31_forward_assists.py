"""Offline forward-assist study on tiny checksummed FPL packages."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from scripts.v31_forward_assists import _read, _tables, report

from tests.test_v31_attack_history import _pack
from tests.test_v31_attack_history import sample as sample

type Row = dict[str, Any]


def _source(folder: Path, sample: Row) -> tuple[str, Row]:
    for p in sample["boot"]["elements"]:
        p["web_name"] = f"Player {p['id']}"
    for t in sample["boot"]["teams"]:
        t["short_name"] = f"T{t['code']}"
    sample["legs"][0]["expected_assists"] = "0.00"
    digest = _pack(folder, sample)
    return digest, {
        "season": "2026-27",
        "audit_version": "v3.1-penalties",
        "as_of": "2026-08-24T18:00:00Z",
        "fixtures": [
            {
                "fixture": 17,
                "gw": 1,
                "finished": True,
                "kickoff_time": "2026-08-21T19:00:00Z",
                "home_code": 44,
                "away_code": 77,
                "team_h_score": 2,
                "team_a_score": 0,
                "sides": [
                    {
                        "side": "home",
                        "team_code": 44,
                        "baseline_goals": 0,
                        "baseline_attempts": 0,
                        "corrected_attempts": None,
                        "attempts_reconciled": True,
                    },
                    {
                        "side": "away",
                        "team_code": 77,
                        "baseline_goals": 0,
                        "baseline_attempts": 0,
                        "corrected_attempts": 1,
                        "attempts_reconciled": True,
                    },
                ],
            }
        ],
    }


def _run(folder: Path, digest: str, data: Row) -> Row:
    path = folder / "penalties.json"
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    return _read(folder, path, digest, hashlib.sha256(raw).hexdigest())


def test_verified_leg_uses_club_at_kickoff_and_keeps_own_goal_context(
    tmp_path: Path, sample: Row
) -> None:
    h, p = _source(tmp_path, sample)
    result = _run(tmp_path, h, p)
    (case,) = result["cases"]
    assert (case["name"], case["code"], case["team"], case["team_code"]) == (
        "Player 1",
        1501,
        "T44",
        44,
    )
    assert case["opponent"] == "T77"
    assert case["xa"] == 0
    assert case["opponent_own_goals"] == 1
    assert case["penalty_goals"] == case["penalty_attempts"] == 0
    assert case["match_penalty_attempts"] == 1
    assert result["summary"]["zero_xa_assists"] == 1
    assert result["summary"]["neither_assists"] == 0
    assert result["by_position"]["MID"]["xa"] == 0.21


def test_rechecks_both_pins(tmp_path: Path, sample: Row) -> None:
    h, p = _source(tmp_path, sample)
    _run(tmp_path, h, p)
    path = tmp_path / "penalties.json"
    with pytest.raises(ValueError, match="penalty digest"):
        _read(tmp_path, path, h, "0" * 64)
    with pytest.raises(ValueError, match="digest"):
        report(tmp_path, path)


@pytest.mark.parametrize(
    "bad", ["season", "version", "game", "team", "duplicate", "partial", "attempts"]
)
def test_rejects_mismatched_or_partial_evidence(tmp_path: Path, sample: Row, bad: str) -> None:
    h, p = _source(tmp_path, sample)
    g = p["fixtures"][0]
    if bad == "season":
        p["season"] = "2025-26"
    elif bad == "version":
        p["audit_version"] = "old"
    elif bad == "game":
        g["gw"] = 3
    elif bad == "team":
        g["sides"][0]["team_code"] = 88
    elif bad == "duplicate":
        p["fixtures"].append(g)
    elif bad == "partial":
        g["sides"][0]["attempts_reconciled"] = False
    else:
        g["sides"][0]["baseline_attempts"] = None
    with pytest.raises(ValueError, match=r"penalty|attempt"):
        _run(tmp_path, h, p)


def _leg(code: int, gw: int, xa: int, assists: int, position: str = "FWD") -> Row:
    return {
        "code": code,
        "name": "Smith",
        "position": position,
        "team": "ABC",
        "team_code": 11,
        "gw": gw,
        "fixture": gw * 10,
        "minutes": 45,
        "xa_hundredths": xa,
        "assists": assists,
        "opponent_own_goals": 0,
        "penalty_goals": 0,
        "penalty_attempts": 0,
        "match_own_goals": 0,
        "match_penalty_goals": 0,
        "match_penalty_attempts": 0,
    }


def test_credits_are_distinct_from_legs_repeats_and_identical_names() -> None:
    rows = [
        _leg(100, 1, 0, 2),
        _leg(200, 5, 5, 1),
        _leg(200, 6, 6, 1),
        _leg(200, 10, 10, 0),
        _leg(300, 11, 11, 0),
        _leg(400, 15, 1, 1, "MID"),
    ]
    rows[2].update(match_penalty_goals=1, match_penalty_attempts=1)
    study = _tables(rows)
    s = study["summary"]
    assert s["assists"] == 4
    assert s["assist_rows"] == 3
    assert s["assisting_players"] == 2
    assert s["repeat_players"] == 1
    assert s["repeat_assists"] == 2
    assert s["neither_assists"] == 4
    assert s["match_neither_assists"] == 3
    assert s["xa"] == 0.32
    assert [r["assists"] for r in study["by_period"]] == [3, 1, 0]
    assert [r["assists"] for r in study["by_xa"]] == [2, 1, 1, 0]
    assert [r["league_assists"] for r in study["by_xa"]] == [2, 2, 1, 0]
    assert [r["code"] for r in study["by_player"]] == [100, 200, 300]
    assert len(study["cases"]) == 3


def test_low_xa_repeats_count_only_qualifying_credited_fixtures() -> None:
    study = _tables(
        [
            _leg(100, 1, 0, 1),
            _leg(100, 8, 5, 1),
            _leg(200, 6, 6, 1),
            _leg(200, 8, 2, 1),
            _leg(300, 8, 1, 0),
            _leg(400, 4, 3, 1, "MID"),
        ]
    )
    low = study["low_xa"]
    assert low["assisting_players"] == 2
    assert low["repeat_players"] == 1
    assert low["repeat_assists"] == 2
    assert low["assists"] == 3
    assert low["appearances"] == 4
    assert low["league_assists"] == 4
    assert low["league_appearances"] == 5
    assert low["xa"] == 0.08
    assert low["league_xa"] == 0.11
    assert study["by_position"]["FWD"]["le_005_appearances"] == 4
    assert study["by_position"]["MID"]["le_005_appearances"] == 1
