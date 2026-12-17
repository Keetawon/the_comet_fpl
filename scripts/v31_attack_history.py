"""Reconcile final FPL credits from a single cumulative 2026-27 capture, offline.

The capture is a descriptive outcome record. Never use the later player list or
its corrections to reconstruct what a forecaster knew at an earlier deadline.
"""

import gzip
import io
import re
import tarfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt, TypeAdapter
from scripts.v31_recovery_history import (
    _codes,
    _Event,
    _Fixture,
    _Identity,
    _Leg,
    _Manifest,
    _parse,
    _payloads,
)

# SHA-256(manifest bytes || SHA256SUMS bytes) at 2031f3ba90fcb54013b581d8e9c4bbf519ffd31c.
_GW15 = "22dc5327adfab95ee8bd761acf544675a120f531e2c7381a9686d8e42015fc19"
_POSITIONS = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}
_STATS = ("goals_scored", "assists", "own_goals")
type Data = dict[str, Any]
type Credit = tuple[int, bool, int, str]  # fixture, home, permanent player code, statistic


class _Player(_Identity):
    team: PositiveInt
    element_type: int = Field(ge=1, le=4)


class _Registry(BaseModel):
    teams: list[_Identity]
    events: list[_Event]
    elements: list[_Player]


class _Entry(BaseModel):
    element: PositiveInt
    value: int  # BPS can be negative. Attack credits must be positive.


class _Stat(BaseModel):
    identifier: str
    h: list[_Entry]
    a: list[_Entry]


class _Game(_Fixture):
    team_h_score: NonNegativeInt | None
    team_a_score: NonNegativeInt | None
    stats: list[_Stat]


class _Record(_Leg):
    team_h_score: NonNegativeInt
    team_a_score: NonNegativeInt
    goals_scored: NonNegativeInt
    assists: NonNegativeInt
    own_goals: NonNegativeInt
    expected_assists: str = Field(pattern=r"^[0-9]+\.[0-9]{2}$")
    creativity: str = Field(pattern=r"^[0-9]+\.[0-9]$")


class _Summary(BaseModel):
    history: list[_Record]


def _records(raw: bytes, players: dict[int, _Player]) -> Iterator[_Record]:
    members: set[int] = set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for item in archive:
            if item.isdir() and item.name in {".", "./"}:
                continue
            name = re.fullmatch(r"(?:\./)?([1-9][0-9]*)\.json", item.name)
            if not item.isfile() or not name:
                raise ValueError("invalid archive identity")
            element = int(name[1])
            if element not in players or element in members:
                raise ValueError("unknown or repeated player identity")
            members.add(element)
            stream = archive.extractfile(item)
            if stream is None:
                raise ValueError("unreadable player history")
            summary = _Summary.model_validate(_parse(stream.read()), strict=True)
            seen: set[int] = set()
            for leg in summary.history:
                if leg.element != element or leg.fixture in seen:
                    raise ValueError("player-fixture identity mismatch or duplicate")
                seen.add(leg.fixture)
                yield leg
    if members != players.keys():
        raise ValueError("incomplete player count")


def _credits(games: dict[int, _Game], players: dict[int, _Player]) -> dict[Credit, int]:
    """Each sparse fixture list must agree with the dense player summaries."""
    evidence: dict[Credit, int] = {}
    for game in games.values():
        stats = {stat.identifier: stat for stat in game.stats}
        if len(stats) != len(game.stats) or not stats.keys() >= set(_STATS):
            raise ValueError("missing or repeated fixture credit category")
        for label in _STATS:
            for home, entries in ((True, stats[label].h), (False, stats[label].a)):
                for entry in entries:
                    if entry.element not in players or entry.value <= 0:
                        raise ValueError("invalid fixture credit")
                    key = game.id, home, players[entry.element].code, label
                    if key in evidence:
                        raise ValueError("duplicate fixture credit")
                    evidence[key] = entry.value
    return evidence


def _totals(sides: list[Data]) -> dict[str, int]:
    fields = (
        "team_goals",
        "player_goals",
        "opponent_own_goals",
        "assists",
        "player_rows",
        "appearances",
        "one_plus",
        "two_plus",
        "different_club_rows",
        "minutes",
        "xa_hundredths",
        "creativity_tenths",
        "assists_with_zero_xa",
    )
    return {
        "fixtures": len(sides) // 2,
        **{field: sum(row[field] for row in sides) for field in fields},
    }


def _read(folder: Path, expected_digest: str) -> Data:
    raw = (folder / "manifest.json").read_bytes()
    manifest = _Manifest.model_validate(_parse(raw), strict=True)
    files, digest = _payloads(folder, raw)
    if digest != expected_digest:
        raise ValueError("unexpected history digest")
    registry = _Registry.model_validate(
        _parse(gzip.decompress(files["bootstrap-static.json.gz"])), strict=True
    )
    teams = _codes(registry.teams)
    _codes(list(registry.elements))
    players = {p.id: p for p in registry.elements}
    if len(players) != manifest.element_payloads or any(
        p.team not in teams for p in players.values()
    ):
        raise ValueError("registry count or team identity mismatch")
    events = {e.id: e for e in registry.events}
    weeks = set(range(1, manifest.history_through_gw + 1))
    if len(events) != len(registry.events) or any(
        gw not in events or not events[gw].finished or not events[gw].data_checked for gw in weeks
    ):
        raise ValueError("missing, duplicate or non-final event")
    schedule = TypeAdapter(list[_Game]).validate_python(
        _parse(gzip.decompress(files["fixtures.json.gz"])), strict=True
    )
    games = {g.id: g for g in schedule if g.event in weeks}
    if len({g.id for g in schedule}) != len(schedule) or {g.event for g in games.values()} != weeks:
        raise ValueError("missing or duplicate fixture identity")
    for game in games.values():
        if (
            not game.finished
            or game.kickoff_time is None
            or game.kickoff_time >= manifest.captured_at
            or game.team_a_score is None
            or game.team_h_score is None
        ):
            raise ValueError("fixture missing final score or prior kickoff")
        if game.team_h == game.team_a or game.team_h not in teams or game.team_a not in teams:
            raise ValueError("invalid fixture club identity")

    expected = _credits(games, players)
    observed: dict[Credit, int] = {}
    counts: dict[tuple[int, bool], Counter[str]] = defaultdict(Counter)
    positions: dict[str, Counter[str]] = defaultdict(Counter)
    for leg in _records(files["element-summary.tar.gz"], players):
        if leg.fixture not in games:
            raise ValueError("unknown fixture identity")
        game = games[leg.fixture]
        if leg.round != game.event or leg.kickoff_time != game.kickoff_time:
            raise ValueError("fixture identity mismatch")
        own, opp = (game.team_h, game.team_a) if leg.was_home else (game.team_a, game.team_h)
        if leg.opponent_team != opp or (leg.team_h_score, leg.team_a_score) != (
            game.team_h_score,
            game.team_a_score,
        ):
            raise ValueError("fixture side identity or score mismatch")
        player = players[leg.element]
        for stat in _STATS:
            value = getattr(leg, stat)
            if value:
                observed[leg.fixture, leg.was_home, player.code, stat] = value
        ga = leg.goals_scored + leg.assists
        facts = {
            "player_rows": 1,
            "appearances": int(leg.minutes > 0),
            "starts": leg.starts,
            "player_goals": leg.goals_scored,
            "assists": leg.assists,
            "own_goals": leg.own_goals,
            "one_plus": int(ga >= 1),
            "two_plus": int(ga >= 2),
            "different_club_rows": int(player.team != own),
            "minutes": leg.minutes,
            "assists_with_zero_xa": leg.assists if leg.expected_assists == "0.00" else 0,
            "xa_hundredths": int(leg.expected_assists.replace(".", "")),
            "creativity_tenths": int(leg.creativity.replace(".", "")),
        }
        counts[leg.fixture, leg.was_home].update(facts)
        positions[_POSITIONS[player.element_type]].update(facts)
    if observed != expected:
        raise ValueError("fixture and player credits disagree")

    sides: list[Data] = []
    for game in sorted(games.values(), key=lambda g: (g.event or 0, g.id)):
        for home in (True, False):
            side = counts[game.id, home]
            if side["starts"] != 11:
                raise ValueError("incomplete or excess starters")
            own, opp = (game.team_h, game.team_a) if home else (game.team_a, game.team_h)
            score = game.team_h_score if home else game.team_a_score
            opponent_og = counts[game.id, not home]["own_goals"]
            if score != side["player_goals"] + opponent_og or side["assists"] > score:
                raise ValueError("scoreboard cannot reconcile with player credits")
            assert game.kickoff_time is not None
            sides.append(
                {
                    "gw": game.event,
                    "fixture": game.id,
                    "kickoff_time": game.kickoff_time.isoformat(),
                    "team_code": teams[own],
                    "opponent_code": teams[opp],
                    "home": home,
                    "team_goals": score,
                    "opponent_own_goals": opponent_og,
                    **side,
                }
            )
    summary = _totals(sides)
    if summary["player_rows"] != manifest.player_fixture_rows:
        raise ValueError("manifest player row count mismatch")
    return {
        "season": manifest.season,
        "captured_at": manifest.captured_at.isoformat(),
        "history_digest": digest,
        "registry_players": len(players),
        "summary": summary,
        "through_gw14": _totals([s for s in sides if s["gw"] <= 14]),
        "by_position": {
            pos: dict(positions[pos]) for pos in _POSITIONS.values() if pos in positions
        },
        "sides": sides,
    }


def audit(folder: Path) -> Data:
    """Read only the pinned GW15 package. Positions use the capture's final registry."""
    return _read(folder, _GW15)
