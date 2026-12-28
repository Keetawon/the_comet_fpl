"""Shared league form and measured averages for posters, captions and alt text."""

from dataclasses import dataclass
from itertools import pairwise
from math import isclose, isfinite

from .sources import Json, instant


@dataclass(frozen=True)
class Averages:
    """Both averages are measured over exactly the same last N team fixtures."""

    xg: float
    xgc: float
    played: int
    provisional: int


@dataclass(frozen=True)
class Comparison:
    home: Averages
    away: Averages
    label: str
    provisional_label: str

    @property
    def provisional(self) -> int:
        return self.home.provisional + self.away.provisional


def _count(value: object, limit: int) -> int:
    if type(value) is not int or not 0 <= value <= limit:
        raise ValueError("Invalid observed match count")
    return value


def _metric(form: Json, name: str, played: int) -> float | None:
    measured = form.get(name + "_n")
    if measured is None or _count(measured, played) != played:
        return None
    total, average = form.get(name), form.get(name + "_avg")
    if total is None or average is None:
        return None
    for value in (total, average):
        if type(value) not in (int, float) or not isfinite(value) or value < 0:
            raise ValueError("Invalid observed expected goals")
    if not isclose(average, total / played, rel_tol=1e-12):
        raise ValueError("Average disagrees with measured total and denominator")
    return float(average)


def _window(team: Json, fixture: int) -> tuple[int, int, list[Json]] | None:
    # facts._team_form verifies reciprocal club identities, league and season.
    # Never substitute venue or season aggregates for a missing recent window.
    form = team.get("form")
    if not form or form.get("played") is None:
        return None
    played = _count(form["played"], 5)
    if not played or form.get("provisional") is None:
        return None
    provisional = _count(form["provisional"], played)
    ids = form.get("fixtures")
    if ids is None:
        return None
    if (
        not isinstance(ids, list)
        or len(ids) != played
        or any(type(i) is not int or i <= 0 for i in ids)
        or len(set(ids)) != played
        or fixture in ids
    ):
        raise ValueError("Invalid observed fixture window")
    tail: list[Json] = []
    if "history" in team:
        history = team["history"]
        if not isinstance(history, list) or not all(isinstance(r, dict) for r in history[-5:]):
            raise ValueError("Invalid observed match history")
        tail = history[-5:]
        if (
            [r.get("fixture") for r in tail] != ids
            or any(type(r.get("provisional")) is not bool for r in tail)
            or sum(r["provisional"] for r in tail) != provisional
        ):
            raise ValueError("Recent form disagrees with observed match history")
        times = [instant(r["kickoff_time"]) for r in tail if r.get("kickoff_time")]
        if any(a >= b for a, b in pairwise(times)):
            raise ValueError("Recent form is not chronological")
    return played, provisional, tail


def recent_form(team: Json, fixture: int) -> tuple[str, ...]:
    """Recent league results from the team's perspective, oldest to newest."""
    form = team.get("form")
    if not form or form.get("results") is None or form.get("played") is None:
        return ()
    results = form["results"]
    if (
        not isinstance(results, list)
        or len(results) != _count(form["played"], 5)
        or any(r not in ("W", "D", "L") for r in results)
    ):
        raise ValueError("Invalid sequence of recent results")
    window = _window(team, fixture)
    if not window:
        return ()
    played, _, history = window
    for outcome in ("W", "D", "L"):
        total = form.get(outcome.lower())
        if total is not None and _count(total, played) != results.count(outcome):
            raise ValueError("Recent results disagree with W/D/L counts")
    # The normalized results are authoritative. Check scores where available,
    # without inventing results from rows omitted by an abbreviated export.
    for result, row in zip(results, history, strict=False):
        gf, ga = row.get("goals_for"), row.get("goals_against")
        if gf is None or ga is None:
            continue
        if type(gf) is not int or type(ga) is not int or min(gf, ga) < 0:
            raise ValueError("Invalid observed league score")
        if result != ("W" if gf > ga else "D" if gf == ga else "L"):
            raise ValueError("Recent results disagree with observed league scores")
    return tuple(results)


def _side(team: Json, fixture: int) -> Averages | None:
    window = _window(team, fixture)
    if not window:
        return None
    played, provisional, _ = window
    xg, xgc = (_metric(team["form"], key, played) for key in ("xg", "xgc"))
    if xg is None or xgc is None:
        return None
    return Averages(xg, xgc, played, provisional)


def comparison(match: Json) -> Comparison | None:
    """Omit a partial comparison. A contradictory normalized record stops generation."""
    home = _side(match["home"], match["fixture"])
    away = _side(match["away"], match["fixture"])
    if home is None or away is None:
        return None
    sides = ((match["home"]["short_name"], home), (match["away"]["short_name"], away))
    if home.played == away.played:
        label = f"เฉลี่ยต่อเกม • {home.played} นัดหลังในลีก"
    else:
        label = "เฉลี่ยต่อเกมในลีก • " + " • ".join(f"{k} {s.played} นัดหลัง" for k, s in sides)
    provisional = [f"{k} {s.provisional} นัด" for k, s in sides if s.provisional]
    note = "รวมผลเบื้องต้น • " + " • ".join(provisional) if provisional else ""
    return Comparison(home, away, label, note)
