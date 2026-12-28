"""Pair own-goal scenarios with an unchanged V3.1 draw. Research only."""

import bisect
import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, NegativeInt, PositiveInt

from fpl.config import config_dir, load_scoring_rules
from fpl.jobs.v31_replay import Row
from fpl.models.football_engine_v3 import MatchPredictionV3
from fpl.models.player_engine_v3 import GOAL_PTS, OPEN_GOAL_BPS, AttackDraw, ScoredPlayer, _on_pitch


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: Literal["v3.1_own_goals_1"]
    ruleset: Literal["2026_27"]
    replicates: PositiveInt
    own_goal_bps: NegativeInt
    bps_source: str
    points_source: str


@dataclass
class Shift:
    points: int = 0
    unbounded: int = 0
    bonus: int = 0
    pmf: Counter[int] = field(default_factory=Counter)


@dataclass
class Changes:
    removed: int = 0
    liability: int = 0
    return_loss: int = 0
    multi_loss: int = 0
    credit: Shift = field(default_factory=Shift)
    full: Shift = field(default_factory=Shift)


def conditional_probability(rate: float, share: float | None) -> float:
    if share is None or not 0 <= share < 1 or not 0 <= rate <= 1 - share:
        raise ValueError("impossible non-penalty share")
    return rate / (1 - share)


class OwnGoalObserver:
    """Receives immutable control draws. Record only deviations from the original."""

    def __init__(self, prior: Row, *, seed: int, cap: int):
        self.settings = Settings.model_validate_json(
            (config_dir() / "v31_own_goal_shadow.json").read_bytes()
        )
        rules = load_scoring_rules(self.settings.ruleset)
        if rules.bps is None or rules.goals_scored != GOAL_PTS or rules.bps.goals != OPEN_GOAL_BPS:
            raise ValueError("scoring rules differ from control")
        self.deduction = rules.own_goals
        self.slots = rules.bonus.ranked_points
        self.replicates = self.settings.replicates
        self.seed = seed
        self.cap = cap
        self.rate = prior["own_goals"] / prior["goals"]
        self.weights = {
            k: row["own_goals"] / row["minutes"] for k, row in prior["by_position"].items()
        }
        if self.weights.keys() != GOAL_PTS.keys() or any(
            not math.isfinite(v) or v <= 0 for v in self.weights.values()
        ):
            raise ValueError("require measured historical rates for all positions")
        self.stats: Counter[str] = Counter()
        self.draws: Counter[int] = Counter()
        self.changes: dict[tuple[int, int], Changes] = defaultdict(Changes)

    def __call__(
        self,
        match: MatchPredictionV3,
        draw: int,
        events: AttackDraw,
        players: tuple[ScoredPlayer, ...],
    ) -> None:
        fix = match.fixture
        if match.season != "2026-27" or self.draws[fix] != draw:
            raise ValueError("unexpected season or duplicate draw")
        self.draws[fix] += 1
        if not events.home and not events.away:
            return
        active = {p.code: p for p in players}
        if len(active) != len(players):
            raise ValueError("duplicate player")
        rng = random.Random(f"own:{self.seed}:{match.season}:{fix}:{draw}")
        selected: dict[int, list[tuple[int, int]]] = defaultdict(list)
        n = self.replicates
        for goals, club, other, q in (
            (events.home, match.home_code, match.away_code, match.pen_share_home),
            (events.away, match.away_code, match.home_code, match.pen_share_away),
        ):
            count = n * conditional_probability(self.rate, q)
            for goal in goals:
                if goal is None:
                    raise ValueError("uncovered goal in control")
                if goal.assister == goal.scorer:
                    raise ValueError("self-assist")
                for code in (goal.scorer, goal.assister):
                    if code is None:
                        continue
                    p = active[code]
                    if p.club != club or not _on_pitch(p.entered_after, p.minutes, goal.minute):
                        raise ValueError("invalid attacking credit")
                self.stats["goals"] += n
                self.stats["assists"] += n * int(goal.assister is not None)
                if goal.penalty:
                    self.stats["penalties"] += n
                    continue
                # Uniform subset with randomized size. Within each replicate,
                # different goals are independent, including simultaneous own goals.
                m = math.floor(count) + int(rng.random() < count - math.floor(count))
                if not m:
                    continue
                eligible = [
                    p
                    for p in players
                    if p.club == other and _on_pitch(p.entered_after, p.minutes, goal.minute)
                ]
                if not eligible:
                    raise ValueError("no opponent covered scoring minute")
                recipients = rng.choices(
                    eligible, weights=[self.weights[p.position] for p in eligible], k=m
                )
                for index, culprit in zip(rng.sample(range(n), m), recipients, strict=True):
                    selected[index].append((goal.scorer, culprit.code))
                self.stats["own_goals"] += m
                self.stats["retained_assists"] += m * int(goal.assister is not None)
        for pairs in selected.values():
            removed = Counter(a for a, _ in pairs)
            liable = Counter(b for _, b in pairs)
            for code, amount in removed.items():
                before = active[code].involvement
                if before < amount:
                    raise ValueError("removed more goals than player involvement")
                item = self.changes[fix, code]
                item.removed += amount
                item.return_loss += int(before == amount)
                item.multi_loss += int(before >= 2 and before - amount < 2)
            for code, amount in liable.items():
                self.changes[fix, code].liability += amount
            points = {c: -num * GOAL_PTS[active[c].position] for c, num in removed.items()}
            bps = {c: -num * OPEN_GOAL_BPS[active[c].position] for c, num in removed.items()}
            self._score(fix, players, points, bps, False)
            for c, num in liable.items():
                points[c] = points.get(c, 0) + num * self.deduction
                bps[c] = bps.get(c, 0) + num * self.settings.own_goal_bps
            self._score(fix, players, points, bps, True)

    def _score(
        self,
        fix: int,
        players: tuple[ScoredPlayer, ...],
        points: dict[int, int],
        bps: dict[int, int],
        full: bool,
    ) -> None:
        scores = [p.bps + bps.get(p.code, 0) for p in players]
        order = sorted(scores)
        for p, score in zip(players, scores, strict=True):
            above = len(players) - bisect.bisect_right(order, score)
            bonus = self.slots[above] if above < len(self.slots) else 0
            if bonus == p.bonus and p.code not in points:
                continue
            item = self.changes[fix, p.code]
            delta = item.full if full else item.credit
            shift = points.get(p.code, 0) + bonus - p.bonus
            delta.unbounded += shift
            delta.bonus += bonus - p.bonus
            result = max(0, min(self.cap, p.before_bonus + p.bonus + shift))
            delta.points += result - p.points
            if result != p.points:
                delta.pmf[p.points] -= 1
                delta.pmf[result] += 1
