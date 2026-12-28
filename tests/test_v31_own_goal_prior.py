"""Synthetic full schedules and season totals. No database or network access."""

import csv
import hashlib
from pathlib import Path

import pytest
from scripts import v31_own_goal_prior as archive

_SEASONS = ("2023-24", "2024-25", "2025-26")


def _sample(root: Path, *, change: str = "") -> str:
    digests: list[bytes] = []
    for index, season in enumerate(_SEASONS):
        folder = root / season
        folder.mkdir()
        fixtures = folder / "fixtures.csv"
        players = folder / "players_raw.csv"
        # Home wins 3-0, including two away own goals in one game.
        scorer = {"value": 1, "element": 4}
        own = {"value": 2, "element": 2}
        with fixtures.open("w", newline="", encoding="utf-8") as out:
            writer = csv.writer(out)
            writer.writerow(["id", "finished", "team_h_score", "team_a_score", "stats"])
            for number in range(1, 381):
                first = number == 1
                stats = [
                    {"identifier": "goals_scored", "h": [scorer] if first else [], "a": []},
                    {"identifier": "own_goals", "h": [], "a": [own] if first else []},
                ]
                if change == "missing" and number == 380:
                    continue
                fixture = 1 if change == "duplicate" and number == 2 else number
                finished = change != "open" or not first
                score = (1, 2) if change == "wrong side" else (3, 0)
                writer.writerow([fixture, finished, *(score if first else (0, 0)), stats])
        # Element 2 switches positions between seasons. Type 5 is an assistant manager.
        players.write_text(
            "id,element_type,minutes,goals_scored,own_goals\n"
            "1,1,90,0,0\n"
            f"2,{3 if index else 2},180,0,{0 if change == 'roster' else 2}\n"
            f"3,{2 if index else 3},90,0,{2 if change == 'roster' else 0}\n"
            "4,4,270,1,0\n"
            "5,5,0,0,0\n" + ("1,1,90,0,0\n" if change == "player" else ""),
            encoding="utf-8",
        )
        digests.extend(hashlib.sha256(p.read_bytes()).digest() for p in (fixtures, players))
    return hashlib.sha256(b"".join(digests)).hexdigest()


def test_prior_preserves_team_goals_and_season_specific_positions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin = _sample(tmp_path)
    monkeypatch.setattr(archive, "_SHA256", pin)
    (tmp_path / "2026-27").mkdir()
    result = archive.prior(tmp_path)
    assert result["fixtures"] == 1140
    assert result["goals"] == 9
    assert result["own_goals"] == 6
    assert result["sha256"] == pin
    assert tuple(result["seasons"]) == _SEASONS
    assert result["seasons"]["2023-24"]["by_position"]["DEF"] == {"minutes": 180, "own_goals": 2}
    assert result["by_position"] == {
        "GK": {"minutes": 270, "own_goals": 0},
        "DEF": {"minutes": 360, "own_goals": 2},
        "MID": {"minutes": 450, "own_goals": 4},
        "FWD": {"minutes": 810, "own_goals": 0},
    }


def test_source_bytes_must_match_the_historical_pin(tmp_path: Path) -> None:
    _sample(tmp_path)
    with pytest.raises(ValueError, match="SHA-256"):
        archive.prior(tmp_path)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("missing", "380"),
        ("duplicate", "duplicate fixture"),
        ("open", "unfinished"),
        ("wrong side", "score"),
        ("roster", "player totals"),
        ("player", "duplicate player"),
    ],
)
def test_reject_inconsistent_evidence_even_with_valid_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str, reason: str
) -> None:
    monkeypatch.setattr(archive, "_SHA256", _sample(tmp_path, change=change))
    with pytest.raises(ValueError, match=reason):
        archive.prior(tmp_path)
