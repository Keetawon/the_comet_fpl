"""Paired, fixture-grain diagnostics for one V3.1 research report, never a verdict."""

import math
from collections.abc import Sequence
from statistics import fmean
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt

from fpl.validate.metrics import MAX_GOALS, PROBABILITY_FLOOR, crps

_VARIANTS = ("v3", "paired_v3", "venue", "matchup", "exposure")
_Probability = Annotated[float, Field(ge=0, le=1)]
type Scores = dict[str, float]


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, revalidate_instances="always")


class _Week(_Strict):
    season: str = Field(min_length=1)
    gw: PositiveInt


class _Final(_Week):
    fixture: PositiveInt
    final: bool


class FinalFixture(_Final):
    home_code: PositiveInt
    away_code: PositiveInt
    home_goals: NonNegativeInt
    away_goals: NonNegativeInt


class FinalPlayer(_Final):
    code: PositiveInt
    team_code: PositiveInt
    points: int


class _TeamVariant(_Strict):
    joint_grid: list[list[_Probability]]


class _PlayerVariant(_Strict):
    decision_pmf: list[_Probability]


class _Fixture(_Strict):
    fixture: PositiveInt
    home_code: PositiveInt
    away_code: PositiveInt
    variants: dict[str, _TeamVariant]


class _Player(_Strict):
    fixture: PositiveInt
    code: PositiveInt
    team_code: PositiveInt
    position: Literal["GK", "DEF", "MID", "FWD"]
    variants: dict[str, _PlayerVariant]


class _Report(_Week):
    fixtures: list[_Fixture] = Field(min_length=1)
    players: list[_Player] = Field(min_length=1)


def _mass(total: float) -> None:
    if not math.isclose(total, 1.0, abs_tol=1e-9, rel_tol=0):
        raise ValueError("distribution must sum to one")


def _mean(rows: list[Scores]) -> Scores:
    return {metric: fmean(row[metric] for row in rows) for metric in rows[0]}


def _event(scores: Scores, name: str, probability: float, observed: bool) -> None:
    scores[name + "_brier"] = (probability - observed) ** 2
    scores[name + "_forecast"] = probability
    scores[name + "_observed"] = float(observed)


def _team(grid: list[list[float]], match: FinalFixture) -> Scores:
    size = MAX_GOALS + 1
    if len(grid) != size or any(len(row) != size for row in grid):
        raise ValueError("expected an 11x11 score table")
    _mass(math.fsum(map(math.fsum, grid)))
    h, a = match.home_goals, match.away_goals
    sides = []
    for table, gf, ga in ((grid, h, a), (list(zip(*grid, strict=True)), a, h)):
        pmf = tuple(map(math.fsum, table))
        side = {"goal_rps": crps(pmf, gf)}
        win = math.fsum(p for i, row in enumerate(table) for p in row[:i])
        draw = math.fsum(row[i] for i, row in enumerate(table))
        big = math.fsum(p for i, row in enumerate(table) for p in row[: max(0, i - 2)])
        side["wdl_brier"] = (
            (win - (gf > ga)) ** 2 + (draw - (gf == ga)) ** 2 + (1 - win - draw - (gf < ga)) ** 2
        )
        _event(side, "goals_3", math.fsum(pmf[3:]), gf >= 3)
        _event(side, "margin_3", big, gf - ga >= 3)
        _event(side, "nonloss", win + draw, gf >= ga)
        _event(side, "clean_sheet", math.fsum(row[0] for row in table), ga == 0)
        sides.append(side)
    prob = grid[min(h, MAX_GOALS)][min(a, MAX_GOALS)]
    return {"joint_log": -math.log(max(PROBABILITY_FLOOR, prob)), **_mean(sides)}


def _player(pmf: list[float], points: int) -> Scores:
    _mass(math.fsum(pmf))
    # The shared count CRPS caps observations. Restore each unit outside the PMF.
    outside = max(0, -points, points - (len(pmf) - 1))
    xp = math.fsum(i * mass for i, mass in enumerate(pmf))
    scores = {"crps": crps(tuple(pmf), points) + outside, "mae": abs(xp - points)}
    _event(scores, "haul", math.fsum(pmf[10:]), points >= 10)
    return scores


def score_matchups(
    report: dict[str, Any], fixtures: Sequence[FinalFixture], players: Sequence[FinalPlayer]
) -> dict[str, Any]:
    """Require exact final outcomes for all legs. Use the availability-mixed PMF once."""
    r = _Report.model_validate(report)
    games = {m.fixture: m for m in map(FinalFixture.model_validate, fixtures)}
    actual = {(p.fixture, p.code): p for p in map(FinalPlayer.model_validate, players)}
    if (
        len(r.fixtures) != len(games)
        or len(games) != len(fixtures)
        or games.keys() != {f.fixture for f in r.fixtures}
        or len(r.players) != len(actual)
        or len(actual) != len(players)
        or actual.keys() != {(p.fixture, p.code) for p in r.players}
    ):
        raise ValueError("missing, duplicate or extra outcomes")
    for row in (*games.values(), *actual.values()):
        if not row.final or (row.season, row.gw) != (r.season, r.gw):
            raise ValueError("expected same-week final outcomes")
    for f in r.fixtures:
        game = games[f.fixture]
        if (
            (game.home_code, game.away_code) != (f.home_code, f.away_code)
            or f.home_code == f.away_code
            or f.variants.keys() != set(_VARIANTS)
            or f.variants["v3"] != f.variants["exposure"]
            or f.variants["v3"] != f.variants["paired_v3"]
        ):
            raise ValueError("inconsistent fixture or variants")
    for p in r.players:
        match = games.get(p.fixture)
        if (
            not match
            or p.team_code not in (match.home_code, match.away_code)
            or p.team_code != actual[p.fixture, p.code].team_code
            or p.variants.keys() != set(_VARIANTS)
            or len({len(v.decision_pmf) for v in p.variants.values()}) != 1
        ):
            raise ValueError("inconsistent player or variants")
    variants = {}
    for name in _VARIANTS:
        teams = [_team(f.variants[name].joint_grid, games[f.fixture]) for f in r.fixtures]
        by_position: dict[str, list[Scores]] = {}
        for p in r.players:
            score = _player(p.variants[name].decision_pmf, actual[p.fixture, p.code].points)
            by_position.setdefault(p.position, []).append(score)
        variants[name] = {
            "team": _mean(teams),
            "players": _mean([s for rows in by_position.values() for s in rows]),
            "by_position": {
                pos: {"count": len(rows), **_mean(rows)} for pos, rows in by_position.items()
            },
        }
    return {
        "season": r.season,
        "gw": r.gw,
        "fixtures": len(games),
        "players": len(actual),
        "variants": variants,
    }
