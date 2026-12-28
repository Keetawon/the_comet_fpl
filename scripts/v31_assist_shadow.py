"""Isolated paired changes to the xA component of the non-penalty assist allocation."""

import bisect
import math
import random
from collections import Counter, defaultdict
from copy import copy
from dataclasses import dataclass, field, replace
from typing import Literal

from pydantic import BaseModel, ConfigDict, PositiveInt

from fpl.config import config_dir, load_scoring_rules
from fpl.jobs.v31_replay import Row
from fpl.models.football_engine_v3 import MatchPredictionV3
from fpl.models.player_engine_v3 import (
    AttackDraw,
    PlayerEngineV3,
    PlayerHistoryObs,
    RosterPlayerTarget,
    ScoredPlayer,
    _on_pitch,
)

ARMS = ("xa", "minutes_prior")
type Key = tuple[int, int]
type Rates = tuple[float, float, float]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: Literal["comet_v3.1_assists_1"]
    ruleset: Literal["2026_27"]
    replicates: PositiveInt
    prior_position_seasons: Literal[1]


@dataclass
class Change:
    assists: int = 0
    assisted: int = 0
    returns: int = 0
    multi: int = 0
    bonus: int = 0
    points: int = 0
    pmf: Counter[int] = field(default_factory=Counter)


def factors(prior: Row) -> Row:
    rows = {p: prior["by_position"][p] for p in ("DEF", "MID", "FWD")}
    if any(not (row["minutes"] > 0 and row["assists"] >= row["xa"] > 0) for row in rows.values()):
        raise ValueError("require measured nonnegative positional excess")
    total = math.fsum(x["xa"] for x in rows.values())
    ratio = sum(x["assists"] for x in rows.values()) / total
    anchor = total / (len(rows) * len(prior["seasons"]))
    return {
        p: {
            "weight": r["xa"] / (r["xa"] + anchor),
            "scale": r["assists"] / r["xa"] / ratio,
            "excess_per_minute": (r["assists"] - r["xa"]) / r["minutes"],
            "pooled": ratio,
        }
        for p, r in rows.items()
    }


def adjust(x: PlayerHistoryObs, role: str, params: Row, arm: str) -> PlayerHistoryObs:
    """Change only a measured, same-position xA input for a temporary estimator."""
    if arm not in ARMS:
        raise ValueError("unknown assist scenario")
    if x.xa is None or x.minutes <= 0 or role == "GK" or role != x.position:
        return x
    f = params[role]
    alt = (
        x.xa * f["scale"]
        if arm == "xa"
        else (x.xa + f["excess_per_minute"] * x.minutes) / f["pooled"]
    )
    return replace(x, xa=x.xa + f["weight"] * (alt - x.xa))


def recipients(
    source: int, old: dict[int, float], new: dict[int, float], replicates: int, rng: random.Random
) -> dict[int, int]:
    """Maximal coupling conditional on the original recipient. Only changed draws returned."""
    if (
        source not in old
        or old.keys() != new.keys()
        or any(not 0 < v < math.inf for d in (old, new) for v in d.values())
    ):
        raise ValueError("invalid eligible weights")
    before = math.fsum(old.values())
    after = math.fsum(new.values())
    p = old[source] / before
    q = new[source] / after
    if q >= p:
        return {}
    expected = replicates * (1 - q / p)
    amount = math.floor(expected + rng.random())
    if not amount:
        return {}
    gains = {i: v / after - old[i] / before for i, v in new.items() if v / after > old[i] / before}
    if not gains or source in gains:
        raise ValueError("inconsistent recipient weights")
    slots = rng.sample(range(replicates), amount)
    targets = rng.choices(list(gains), weights=list(gains.values()), k=amount)
    return dict(zip(slots, targets, strict=True))


class AssistObserver:
    """Private estimator copies use only the parent engine's cutoff-filtered history."""

    def __init__(self, engine: PlayerEngineV3, history: Row, *, seed: int, cap: int):
        self.settings = Settings.model_validate_json(
            (config_dir() / "v31_assist_shadow.json").read_bytes()
        )
        rules = load_scoring_rules(self.settings.ruleset)
        if rules.bps is None:
            raise ValueError("missing BPS")
        self.award = rules.assists
        self.bps = rules.bps.assists
        self.slots = rules.bonus.ranked_points
        self.params = factors(history)
        self.engine = engine
        self.seed = seed
        self.cap = cap
        self.n = self.settings.replicates
        self.cache: dict[RosterPlayerTarget, Rates] = {}
        self.changes: dict[str, dict[Key, Change]] = {k: defaultdict(Change) for k in ARMS}
        self.draws: Counter[int] = Counter()
        self.stats: Counter[str] = Counter()
        self.moves: dict[str, Counter[str]] = {k: Counter() for k in ARMS}

    def rates(self, p: ScoredPlayer) -> Rates:
        t = p.target
        if t is None or (t.code, t.position, t.team_code) != (p.code, p.position, p.club):
            raise ValueError("missing target identity")
        if t not in self.cache:
            original = self.engine._prepare_club_roster([t])[0]
            hist = self.engine._by_code.get(t.code, [])
            if any(x.code != t.code or x.kickoff_ts >= self.engine._cutoff_ts for x in hist):
                raise ValueError("player history after cutoff or mismatched")
            variants = []
            for arm in ARMS:
                alternate = copy(self.engine)
                alternate._by_code = {
                    t.code: [adjust(x, t.position, self.params, arm) for x in hist]
                }
                new = alternate._prepare_club_roster([t])[0]
                if replace(new, r_ast_90=original.r_ast_90) != original:
                    raise ValueError("unrelated player component changed")
                variants.append(new.r_ast_90)
            self.cache[t] = original.r_ast_90, variants[0], variants[1]
        rates = self.cache[t]
        if rates[0] != p.assist_rate:
            raise ValueError("control rate differs from goal allocation")
        return rates

    def __call__(
        self,
        match: MatchPredictionV3,
        draw: int,
        events: AttackDraw,
        players: tuple[ScoredPlayer, ...],
    ) -> None:
        fix = match.fixture
        if match.season != "2026-27" or draw != self.draws[fix]:
            raise ValueError("wrong season or draw")
        self.draws[fix] += 1
        if not events.home and not events.away:
            return
        people = {p.code: p for p in players}
        if len(people) != len(players):
            raise ValueError("duplicate participants")
        original: Counter[int] = Counter()
        changes: dict[tuple[str, int], Counter[int]] = defaultdict(Counter)
        for club, goals in ((match.home_code, events.home), (match.away_code, events.away)):
            for order, g in enumerate(goals):
                if g is None:
                    raise ValueError("uncovered goal")
                self.stats["goals"] += 1
                self.stats["penalties"] += int(g.penalty)
                if g.assister is None:
                    continue
                self.stats["assists"] += 1
                original[g.assister] += 1
                active = [
                    p
                    for p in players
                    if p.club == club and _on_pitch(p.entered_after, p.minutes, g.minute)
                ]
                if g.scorer == g.assister or not {g.scorer, g.assister} <= {p.code for p in active}:
                    raise ValueError("invalid scorer or recipient")
                if g.penalty:
                    self.stats["penalty_assists"] += 1
                    continue
                weights = {p.code: self.rates(p) for p in active if p.code != g.scorer}
                before = {i: w[0] for i, w in weights.items()}
                # Both scenarios start from identical random numbers for the same event.
                seed = f"assists:{self.seed}:{match.season}:{fix}:{draw}:{club}:{order}"
                for j, arm in enumerate(ARMS, 1):
                    after = {i: w[j] for i, w in weights.items()}
                    swaps = recipients(g.assister, before, after, self.n, random.Random(seed))
                    for slot, to in swaps.items():
                        changes[arm, slot][g.assister] -= 1
                        changes[arm, slot][to] += 1
                        self.moves[arm][
                            people[g.assister].position + "->" + people[to].position
                        ] += 1
        for (arm, _), transfer in changes.items():
            self._rescore(fix, players, original, transfer, self.changes[arm])

    def _rescore(
        self,
        fix: int,
        players: tuple[ScoredPlayer, ...],
        original: Counter[int],
        transfer: Counter[int],
        deltas: dict[Key, Change],
    ) -> None:
        scores = [p.bps + self.bps * transfer[p.code] for p in players]
        ordered = sorted(scores)
        for p, score in zip(players, scores, strict=True):
            step = transfer[p.code]
            above = len(players) - bisect.bisect_right(ordered, score)
            bonus = self.slots[above] if above < len(self.slots) else 0
            if step == 0 and p.bonus == bonus:
                continue
            before = original[p.code]
            if before + step < 0 or p.involvement < before:
                raise ValueError("invalid assist movement")
            delta = deltas[fix, p.code]
            delta.assists += step
            delta.assisted += int(before + step > 0) - int(before > 0)
            delta.returns += int(p.involvement + step > 0) - int(p.involvement > 0)
            delta.multi += int(p.involvement + step >= 2) - int(p.involvement >= 2)
            delta.bonus += bonus - p.bonus
            points = max(0, min(self.cap, p.before_bonus + self.award * step + bonus))
            delta.points += points - p.points
            if points != p.points:
                delta.pmf[p.points] -= 1
                delta.pmf[points] += 1
