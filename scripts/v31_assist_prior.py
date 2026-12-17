"""Offline historical V3.1 FPL assist, xA and Creativity totals by season position."""

import ast
import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Any

from scripts.v31_own_goal_prior import _POSITIONS, _SEASONS, _SHA256, _rows
from scripts.v31_own_goal_prior import _season as _reconcile_goals


def _assists(fixtures: bytes) -> Counter[int]:
    totals: Counter[int] = Counter()
    for fixture in _rows(fixtures):
        stats = ast.literal_eval(fixture["stats"])
        records = [stat for stat in stats if stat["identifier"] == "assists"]
        if len(records) != 1:
            raise ValueError("missing or duplicate assist records")
        for side in ("h", "a"):
            assisted = 0
            for event in records[0][side]:
                value = event["value"]
                if type(value) is not int or value <= 0:
                    raise ValueError("invalid assist credit")
                totals[event["element"]] += value
                assisted += value
            if assisted > int(fixture[f"team_{side}_score"]):
                raise ValueError("assists exceed the team's score")
    return totals


def _units(player: dict[str, str], field: str, places: int) -> int:
    """Keep provider hundredths of xA and tenths of Creativity exact until export."""
    raw = player.get(field)
    if not raw or not re.fullmatch(rf"[0-9]+\.[0-9]{{{places}}}", raw):
        raise ValueError(f"missing or invalid {field}")
    return int(raw.replace(".", ""))


def _season(fixtures: bytes, players: bytes) -> dict[str, Any]:
    # Reuse the same verified bytes for fixture completeness, score and roster checks.
    goals = _reconcile_goals(fixtures, players)
    counts = _assists(fixtures)
    by_position = {
        position: {"minutes": row["minutes"], "assists": 0, "xa": 0, "creativity": 0}
        for position, row in goals["by_position"].items()
    }
    for player in _rows(players):
        assists = int(player["assists"])
        if counts.pop(int(player["id"]), 0) != assists:
            raise ValueError("player assists disagree with fixture credits")
        xa = _units(player, "expected_assists", 2)
        creativity = _units(player, "creativity", 1)
        role = int(player["element_type"])
        if role == 5:
            if assists or xa or creativity:
                raise ValueError("assistant manager has player statistics")
            continue
        minutes = int(player["minutes"])
        if not minutes and (assists or xa or creativity):
            raise ValueError("invalid minutes for player statistics")
        exposure = by_position[_POSITIONS[role]]
        exposure["assists"] += assists
        exposure["xa"] += xa
        exposure["creativity"] += creativity
    if counts:
        raise ValueError("assist credited to unknown player")
    return {
        "fixtures": goals["fixtures"],
        "goals": goals["goals"],
        "assists": sum(row["assists"] for row in by_position.values()),
        "by_position": by_position,
    }


def prior(folder: Path) -> dict[str, Any]:
    """Describe FPL assists in the pinned six CSVs. Team goals include own goals."""
    inputs = {
        season: (
            (folder / season / "fixtures.csv").read_bytes(),
            (folder / season / "players_raw.csv").read_bytes(),
        )
        for season in _SEASONS
    }
    digest = hashlib.sha256()
    for pair in inputs.values():
        for raw in pair:
            digest.update(hashlib.sha256(raw).digest())
    if digest.hexdigest() != _SHA256:
        raise ValueError("historical assist archive SHA-256 mismatch")

    seasons = {season: _season(*pair) for season, pair in inputs.items()}
    pooled = {
        position: {
            key: sum(s["by_position"][position][key] for s in seasons.values())
            for key in ("minutes", "assists", "xa", "creativity")
        }
        for position in _POSITIONS.values()
    }
    for group in [pooled, *(s["by_position"] for s in seasons.values())]:
        for row in group.values():
            row["xa"] /= 100
            row["creativity"] /= 10
    return {
        "sha256": digest.hexdigest(),
        "seasons": seasons,
        "fixtures": sum(s["fixtures"] for s in seasons.values()),
        "goals": sum(s["goals"] for s in seasons.values()),
        "assists": sum(s["assists"] for s in seasons.values()),
        "by_position": pooled,
    }
