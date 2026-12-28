"""Comet V3.1 research only. Estimate fixture pressure beyond pooled team strength."""

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from statistics import fmean

from fpl.storage.v31_matchup_facts import MatchSide


@dataclass(frozen=True)
class Profile:
    games: int
    attack: str | None
    defence: str | None
    possession: float | None
    style: str | None
    fastbreak_count: int
    fastbreak_total: int | None
    allowed_count: int
    allowed_total: int | None


@dataclass(frozen=True)
class Contrast:
    matches: int
    other_games: int
    value: float


@dataclass(frozen=True)
class Splits:
    venue: Contrast
    strength: Contrast
    style: Contrast


@dataclass(frozen=True)
class Effect:
    attacking: Splits
    conceding: Splits
    venue_ratio: float
    matchup_ratio: float


def contrast(values: list[float], mask: Sequence[bool | None], prior: float) -> Contrast:
    """Pool toward the club's own mean and abstain on small or constant groups."""
    measured = [(v, ok) for v, ok in zip(values, mask, strict=True) if ok is not None]
    selected = [v for v, ok in measured if ok]
    n, other = len(selected), len(measured) - len(selected)
    value = 0.0
    if min(n, other) >= 3:
        value = (fmean(selected) - fmean(v for v, _ in measured)) * n / (n + prior)
    return Contrast(n, other, value)


def _tier(values: dict[int, float], club: int, *, attack: bool) -> str:
    x = values[club]
    rank = sum((v > x if attack else v < x) for v in values.values())
    mid = rank + (1 + sum(v == x for v in values.values())) / 2
    return "strong" if mid <= 7 else "weak" if mid >= 14 else "normal"


def _breaks(rows: list[MatchSide]) -> tuple[int, int | None]:
    measured = [r.fastbreak_shots for r in rows[-5:] if r.fastbreak_shots is not None]
    return len(measured), sum(measured) if measured else None


class MatchupHistory:
    """One cutoff, one season. Both attack and defence use the attacker's evidence."""

    def __init__(self, rows: Sequence[MatchSide], *, season: str, cutoff: datetime, prior: float):
        if cutoff.utcoffset() is None or not math.isfinite(prior) or prior <= 0:
            raise ValueError("invalid matchup cutoff or prior")
        self._prior = prior
        self._for: dict[int, list[MatchSide]] = defaultdict(list)
        self._against: dict[int, list[MatchSide]] = defaultdict(list)
        self._profiles: dict[int | None, dict[int, Profile]] = {}
        by_fixture: dict[int, list[MatchSide]] = defaultdict(list)
        pressure: dict[tuple[int, int], float] = {}
        by_venue: dict[bool, list[float]] = defaultdict(list)
        for r in sorted(rows, key=lambda x: (x.kickoff, x.fixture, x.team_code)):
            if r.season != season or r.kickoff >= cutoff or r.team_code == r.opponent_code:
                raise ValueError("matchup history crosses cutoff, season or team identity")
            by_fixture[r.fixture].append(r)
            self._for[r.team_code].append(r)
            self._against[r.opponent_code].append(r)
            z = math.log1p(0.035 * r.box_touches + 0.16 * r.shots_on_target)
            pressure[r.fixture, r.team_code] = z
            by_venue[r.was_home].append(z)
        self._centred: dict[tuple[int, int], float] = {}
        means = {venue: fmean(vals) for venue, vals in by_venue.items()}
        for pair in by_fixture.values():
            if len(pair) != 2:
                raise ValueError("expected exactly two sides")
            a, b = pair
            if (a.team_code, a.opponent_code, a.was_home, a.kickoff, a.payload_sha256) != (
                b.opponent_code,
                b.team_code,
                not b.was_home,
                b.kickoff,
                b.payload_sha256,
            ):
                raise ValueError("inconsistent fixture sides")
            for side in pair:
                key = (side.fixture, side.team_code)
                self._centred[key] = pressure[key] - means[side.was_home]

    def profile(self, club: int, *, exclude: int | None = None) -> Profile:
        if exclude not in self._profiles:
            own = {c: [r for r in rows if r.fixture != exclude] for c, rows in self._for.items()}
            opp = {
                c: [r for r in rows if r.fixture != exclude] for c, rows in self._against.items()
            }
            ranked = len(own) == 20 and min(map(len, own.values())) >= 3
            att = {c: fmean(r.xg for r in rs) for c, rs in own.items()} if ranked else {}
            defence = {c: fmean(r.xg for r in rs) for c, rs in opp.items()} if ranked else {}
            profiles = {}
            for c, rs in own.items():
                pos = fmean(r.possession for r in rs) if len(rs) >= 3 else None
                style = (
                    None
                    if pos is None
                    else "low"
                    if pos <= 45
                    else "high"
                    if pos >= 55
                    else "middle"
                )
                profiles[c] = Profile(
                    len(rs),
                    _tier(att, c, attack=True) if ranked else None,
                    _tier(defence, c, attack=False) if ranked else None,
                    pos,
                    style,
                    *_breaks(rs),
                    *_breaks(opp[c]),
                )
            self._profiles[exclude] = profiles
        return self._profiles[exclude].get(
            club, Profile(0, None, None, None, None, 0, None, 0, None)
        )

    def _splits(self, club: int, opponent: int, home: bool, *, attack: bool) -> Splits:
        # Defence uses the other team's attacking side, so invert the venue once.
        group, opposing = (self._for, self._against) if attack else (self._against, self._for)
        target = self.profile(opponent)
        tier = target.defence if attack else target.attack
        residuals = []
        venue = []
        strength = []
        style = []
        for r in group.get(club, []):
            o = r.opponent_code if attack else r.team_code
            others = [
                self._centred[s.fixture, s.team_code] for s in opposing[o] if s.fixture != r.fixture
            ]
            residuals.append(
                self._centred[r.fixture, r.team_code]
                - math.fsum(others) / (len(others) + self._prior)
            )
            p = self.profile(o, exclude=r.fixture)
            venue.append(r.was_home == (home if attack else not home))
            other_tier = p.defence if attack else p.attack
            strength.append(None if None in (tier, other_tier) else other_tier == tier)
            style.append(None if None in (target.style, p.style) else p.style == target.style)
        return Splits(
            contrast(residuals, venue, self._prior),
            contrast(residuals, strength, self._prior),
            contrast(residuals, style, self._prior),
        )

    def effect(self, club: int, opponent: int, home: bool) -> Effect:
        attacking = self._splits(club, opponent, home, attack=True)
        conceding = self._splits(opponent, club, not home, attack=False)
        venue = (attacking.venue.value + conceding.venue.value) / 2
        extra = (
            attacking.style.value
            + attacking.strength.value
            + conceding.style.value
            + conceding.strength.value
        ) / 4
        return Effect(attacking, conceding, math.exp(venue), math.exp(venue + extra))
