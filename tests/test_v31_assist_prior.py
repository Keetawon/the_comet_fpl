"""Synthetic season archives for the historical FPL assist totals."""

import csv
import hashlib
from pathlib import Path

import pytest
from scripts import v31_assist_prior as archive


def _sample(root: Path, change: str = "") -> str:
    digests: list[bytes] = []
    for index, season in enumerate(("2023-24", "2024-25", "2025-26")):
        folder = root / season
        folder.mkdir()
        fixtures = folder / "fixtures.csv"
        players = folder / "players_raw.csv"
        # Home wins 2-0 with one opposing own goal and two FPL assists for element 2.
        with fixtures.open("w", newline="", encoding="utf-8") as out:
            writer = csv.writer(out)
            writer.writerow(["id", "finished", "team_h_score", "team_a_score", "stats"])
            for number in range(1, 381):
                first = number == 1
                scorer = [{"element": 4, "value": 1}] if first else []
                own = [{"element": 1, "value": 1}] if first else []
                assists = [{"element": 2, "value": 2}] if first else []
                stats = [
                    {"identifier": "goals_scored", "h": scorer, "a": []},
                    {"identifier": "own_goals", "h": [], "a": own},
                    {"identifier": "assists", "h": assists, "a": []},
                ]
                if first and change == "team":
                    stats[-1] = {"identifier": "assists", "a": assists, "h": []}
                if first and change == "missing":
                    stats.pop()
                writer.writerow([number, True, 2 if first else 0, 0, stats])
        # The same element is a defender in the first season and a midfielder thereafter.
        players.write_text(
            "id,element_type,minutes,goals_scored,own_goals,assists,expected_assists,creativity\n"
            "1,1,90,0,1,0,0.00,0.0\n"
            f"2,{3 if index else 2},{0 if change == 'minutes' else 180},0,0,"
            f"{0 if change == 'credit' else 2},{'' if change == 'xa' else '0.21'},"
            f"{'NaN' if change == 'creativity' else '12.1'}\n"
            f"3,{2 if index else 3},90,0,0,{2 if change == 'credit' else 0},0.10,3.1\n"
            f"4,4,270,{0 if change == 'goals' else 1},0,0,0.00,0.0\n"
            f"5,5,0,0,0,0,0.00,{'1.0' if change == 'manager' else '0.0'}\n"
            f"6,{3 if index else 2},{90 if change == 'minutes' else 0},0,0,0,0.00,0.0\n",
            encoding="utf-8",
        )
        digests.extend(hashlib.sha256(p.read_bytes()).digest() for p in (fixtures, players))
    return hashlib.sha256(b"".join(digests)).hexdigest()


def test_pools_assists_and_measured_exposure_at_each_seasons_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin = _sample(tmp_path)
    monkeypatch.setattr(archive, "_SHA256", pin)
    (tmp_path / "2026-27").mkdir()
    result = archive.prior(tmp_path)
    assert result["sha256"] == pin
    assert result["fixtures"] == 1140
    assert result["goals"] == 6
    assert result["assists"] == 6
    assert result["seasons"]["2023-24"]["by_position"]["DEF"]["assists"] == 2
    assert result["seasons"]["2024-25"]["by_position"]["DEF"]["assists"] == 0
    assert result["by_position"] == {
        "GK": {"minutes": 270, "assists": 0, "xa": 0.0, "creativity": 0.0},
        "DEF": {"minutes": 360, "assists": 2, "xa": 0.41, "creativity": 18.3},
        "MID": {"minutes": 450, "assists": 4, "xa": 0.52, "creativity": 27.3},
        "FWD": {"minutes": 810, "assists": 0, "xa": 0.0, "creativity": 0.0},
    }


def test_unpinned_files_are_refused(tmp_path: Path) -> None:
    _sample(tmp_path)
    with pytest.raises(ValueError, match="SHA-256"):
        archive.prior(tmp_path)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("goals", "player totals"),
        ("team", "score"),
        ("credit", "player assists"),
        ("minutes", "minutes"),
        ("xa", "expected_assists"),
        ("creativity", "creativity"),
        ("manager", "manager"),
        ("missing", "assist records"),
    ],
)
def test_rejects_inconsistent_assists_and_missing_measurements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str, reason: str
) -> None:
    monkeypatch.setattr(archive, "_SHA256", _sample(tmp_path, change))
    with pytest.raises(ValueError, match=reason):
        archive.prior(tmp_path)
