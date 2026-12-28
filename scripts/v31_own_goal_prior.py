"""Offline V3.1 own-goal exposure from the pinned 2023-24 through 2025-26 FPL archive."""

import ast
import csv
import hashlib
import io
from collections import Counter
from pathlib import Path
from typing import Any

_SEASONS = ("2023-24", "2024-25", "2025-26")
_POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
# SHA-256 of the six binary SHA-256 digests in season order, fixtures then players_raw.
_SHA256 = "7114a4fb767ecdb4c17344d6a0737d650ebcec57098f8ab789a241b1611d0cfc"


def _rows(raw: bytes) -> csv.DictReader[str]:
    return csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))


def _season(fixtures: bytes, players: bytes) -> dict[str, Any]:
    """Reconcile both sides of every score, then prove the season totals by element ID."""
    regular: Counter[int] = Counter()
    own: Counter[int] = Counter()
    seen: set[int] = set()
    for fixture in _rows(fixtures):
        number = int(fixture["id"])
        if number in seen:
            raise ValueError("duplicate fixture")
        seen.add(number)
        if fixture["finished"] != "True":
            raise ValueError("unfinished fixture")
        # The FPL CSV stores Python literal lists. Only parse after the source pin passes.
        stats = {s["identifier"]: s for s in ast.literal_eval(fixture["stats"])}
        for side, opponent in (("h", "a"), ("a", "h")):
            score = 0
            for records, counts in (
                (stats["goals_scored"][side], regular),
                (stats["own_goals"][opponent], own),
            ):
                for event in records:
                    value = event["value"]
                    if type(value) is not int or value <= 0:
                        raise ValueError("invalid goal credit")
                    counts[event["element"]] += value
                    score += value
            if score != int(fixture[f"team_{side}_score"]):
                raise ValueError("fixture score disagrees with goal credits")
    if len(seen) != 380:
        raise ValueError("expected 380 final fixtures per season")

    by_position = {p: {"minutes": 0, "own_goals": 0} for p in _POSITIONS.values()}
    roster: set[int] = set()
    for player in _rows(players):
        element = int(player["id"])
        if element in roster:
            raise ValueError("duplicate player")
        roster.add(element)
        if (int(player["goals_scored"]), int(player["own_goals"])) != (
            regular[element],
            own[element],
        ):
            raise ValueError("player totals disagree with fixture credits")
        minutes = int(player["minutes"])
        role = int(player["element_type"])
        if role == 5 and minutes == regular[element] == own[element] == 0:
            continue  # 2024-25 assistant managers
        if role not in _POSITIONS or minutes < 0 or (own[element] and not minutes):
            raise ValueError("invalid player position or exposure")
        exposure = by_position[_POSITIONS[role]]
        exposure["minutes"] += minutes
        exposure["own_goals"] += own[element]
    if (regular.keys() | own.keys()) - roster:
        raise ValueError("goal credited to an unknown player")
    if any(entry["minutes"] == 0 for entry in by_position.values()):
        raise ValueError("missing positional exposure")
    return {
        "fixtures": len(seen),
        "goals": regular.total() + own.total(),
        "own_goals": own.total(),
        "by_position": by_position,
    }


def prior(folder: Path) -> dict[str, Any]:
    """Return counts and exposure. The denominator includes penalties and own goals."""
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
        raise ValueError("historical own-goal archive SHA-256 mismatch")

    seasons = {season: _season(*pair) for season, pair in inputs.items()}
    return {
        "sha256": digest.hexdigest(),
        "seasons": seasons,
        "fixtures": sum(s["fixtures"] for s in seasons.values()),
        "goals": sum(s["goals"] for s in seasons.values()),
        "own_goals": sum(s["own_goals"] for s in seasons.values()),
        "by_position": {
            position: {
                key: sum(s["by_position"][position][key] for s in seasons.values())
                for key in ("minutes", "own_goals")
            }
            for position in _POSITIONS.values()
        },
    }
