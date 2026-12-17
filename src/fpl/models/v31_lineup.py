"""Opt-in V3.1 lineup and replacement experiment, in FPL position categories."""

from __future__ import annotations

from dataclasses import dataclass
from math import fsum
from random import Random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fpl.models.player_engine_v3 import PreparedPlayerState

_ROLES = ("GK", "DEF", "MID", "FWD")
type _Shape = tuple[int, int, int]


def _fallback(counts: _Shape) -> _Shape:
    """Nearest supported default. A club with no eligible forward can field seven mids."""
    defenders, mids, forwards = counts
    options = [
        (d, 10 - d - f, f)
        for d in range(3, min(5, defenders) + 1)
        for f in range(int(forwards > 0), min(3, forwards) + 1)
        if 2 <= 10 - d - f <= min(mids, 6 if forwards else 7)
    ]
    if not options:
        raise ValueError("No feasible outfield shape for available players")
    return min(options, key=lambda s: ((s[0] - 4) ** 2 + (s[1] - 5) ** 2 + (s[2] - 1) ** 2, s))


@dataclass(frozen=True, slots=True)
class _RolePlan:
    quota: int
    pool: tuple[int, ...]
    probabilities: tuple[float, ...]
    relaxed: bool

    def starters(self, rng: Random) -> list[int]:
        # Randomized systematic sampling, one threshold per unit of probability mass.
        order = list(range(len(self.pool)))
        rng.shuffle(order)
        threshold = rng.random()
        total = 0.0
        chosen: list[int] = []
        for j, k in enumerate(order):
            if len(chosen) == self.quota:
                break
            total += self.probabilities[k]
            # Avoid an underfilled XI from summing floats at the last boundary.
            if threshold < total or len(order) - j == self.quota - len(chosen):
                chosen.append(self.pool[k])
                threshold += 1.0
        return chosen


def _scaled_starts(
    states: tuple[PreparedPlayerState, ...], pool: tuple[int, ...], quota: int
) -> list[float]:
    # Local import allows the V3 engine to opt in without introducing a cycle.
    from fpl.models.player_engine_v3 import _scale_odds_to_sum

    return _scale_odds_to_sum(
        [states[i].raw_healthy_start for i in pool],
        [states[i].healthy_cap for i in pool],
        quota,
    )


def _role_plan(
    states: tuple[PreparedPlayerState, ...], pool: tuple[int, ...], quota: int
) -> _RolePlan:
    caps = [states[i].healthy_cap for i in pool]
    total_cap = sum(caps)
    if quota == 0:
        return _RolePlan(0, pool, (0.0,) * len(pool), False)
    if total_cap < quota:
        # Spread the shortfall over unused headroom. With no spare eligible player
        # the only feasible XI has every eligible player in this role starting.
        fraction = (quota - total_cap) / (len(pool) - total_cap)
        probs = [p + fraction * (1.0 - p) for p in caps]
    else:
        probs = _scaled_starts(states, pool, quota)
        # V3's bounded bisection gives an approximate total. Restore exactly one
        # unit per slot in expectation, keeping every marginal inside its cap.
        total = sum(probs)
        if total < quota:
            fraction = (quota - total) / (total_cap - total)
            probs = [p + fraction * (c - p) for p, c in zip(probs, caps, strict=True)]
        elif total > quota:
            probs = [p * quota / total for p in probs]
    return _RolePlan(quota, pool, tuple(probs), total_cap < quota)


def _forward_plan(
    pool: tuple[int, ...], starts: tuple[float, ...], caps: tuple[float, ...], chance: float
) -> _RolePlan:
    """Allocate a single slot conditional on using it. Caps apply before conditioning."""
    mass = fsum(starts)
    capacity = fsum(caps)
    if not 0 < chance <= 1 or mass <= 0:
        raise ValueError("Invalid forward slot probability")
    if chance <= mass:
        weights = tuple(p / mass for p in starts)
    else:
        # A forced slot can require more mass than the unconstrained starts.
        # Exhaust individual headroom before relaxing any cap.
        lower, upper = (starts, caps) if chance <= capacity else (caps, (1.0,) * len(pool))
        fraction = (chance - fsum(lower)) / (fsum(upper) - fsum(lower))
        weights = tuple(
            (p + fraction * (c - p)) / chance for p, c in zip(lower, upper, strict=True)
        )
    return _RolePlan(1, pool, weights, capacity < chance)


@dataclass(frozen=True, slots=True)
class _ForwardDecision:
    pooled: float
    feasible: float
    start_if_flexible: float


def _mixed_decision(
    shapes: tuple[_Shape, ...], flex: dict[_Shape, _Shape], pooled: float
) -> _ForwardDecision:
    """Account for forced selections before drawing from the remaining mass."""
    # Count observations, including repeated starting XIs, not unique shapes.
    forced = sum(s[2] for s in shapes if s not in flex)
    free = sum(s in flex for s in shapes)
    lower, upper = forced / len(shapes), (forced + free) / len(shapes)
    feasible = max(lower, min(pooled, upper))
    probability = (feasible - lower) / (upper - lower) if free else 0.0
    return _ForwardDecision(pooled, feasible, probability)


@dataclass(frozen=True, slots=True)
class _Options:
    available: tuple[tuple[int, ...], ...]
    shapes: tuple[_Shape, ...]
    plans: dict[_Shape, tuple[_RolePlan, ...]]
    flex: dict[_Shape, _Shape]
    forward_start: float
    fallback: bool
    mixed: _ForwardDecision | None


class ClubLineup:
    """One fixture's lineup plans and cumulative diagnostics across completed draws."""

    def __init__(
        self,
        states: list[PreparedPlayerState],
        shapes: tuple[_Shape, ...],
        *,
        cameo_lengths: tuple[int, ...] = (),
        single_forward: bool = False,
        forward_subs: bool = False,
        forward_pool: bool = False,
    ) -> None:
        if forward_pool and not forward_subs:
            raise ValueError("Forward pool requires the forward substitute control")
        if forward_subs and not single_forward:
            raise ValueError("Forward substitutes require the single-forward decision")
        if not isinstance(cameo_lengths, tuple) or any(
            type(m) is not int or not 1 <= m <= 30 for m in cameo_lengths
        ):
            raise ValueError("Expected a tuple of observed cameo lengths from 1 to 30")
        if any(
            len(s) != 3 or any(type(k) is not int or k < 0 for k in s) or sum(s) != 10
            for s in shapes
        ):
            raise ValueError("Invalid observed outfield shape")
        if len({p.target.code for p in states}) != len(states):
            raise ValueError("Roster contains duplicate player codes")
        if any(p.target.position not in _ROLES for p in states):
            raise ValueError("Unknown lineup position")
        self._states = tuple(states)
        self._shapes = shapes
        self._cameo_lengths = cameo_lengths
        self._single_forward = single_forward
        self._forward_subs = forward_subs
        self._forward_pool = forward_pool
        self.pool_draws = 0
        self._cache: dict[tuple[bool, ...], _Options] = {}
        self.fallback_draws = 0
        self.flex_draws = 0
        self.relaxed_draws = 0
        self.cross_role_subs = 0
        self.timed_subs = 0
        self.short_subs = 0
        self.mixed_draws = 0
        self.switchable_draws = 0
        self.forced_start_draws = 0
        self.forced_bench_draws = 0
        self.clipped_draws = 0
        self.restored_draws = 0
        self.mixed_starts = 0
        self.pooled_start_sum = 0.0
        self.feasible_start_sum = 0.0
        self.forward_subs_used = 0

    def _options(self, flags: tuple[bool, ...]) -> _Options:
        if len(flags) != len(self._states):
            raise ValueError("Wrong availability vector length")
        available = tuple(
            tuple(i for i, p in enumerate(self._states) if flags[i] and p.target.position == role)
            for role in _ROLES
        )
        eligible = tuple(
            tuple(
                i
                for i in ix
                if self._states[i].raw_healthy_start > 1e-6 and self._states[i].healthy_cap > 1e-6
            )
            for ix in available
        )
        if not eligible[0]:
            raise ValueError("No eligible goalkeeper")
        counts = (len(eligible[1]), len(eligible[2]), len(eligible[3]))
        shapes = tuple(
            s for s in self._shapes if all(k <= c for k, c in zip(s, counts, strict=True))
        )
        choices = shapes or (_fallback(counts),)
        mixed = (
            self._single_forward
            and (counts[2] == 1 or self._forward_pool)
            and {s[2] for s in shapes} == {0, 1}
        )
        # One FPL forward on the roster need not start every match. Let an
        # extra midfield player cover the slot at V3's pooled non-start rate.
        flex = {
            s: (s[0], s[1] + 1, 0)
            for s in choices
            if s[2] == 1 and (counts[2] == 1 or mixed) and s[1] < min(counts[1], 7)
        }
        if mixed:
            # A zero-forward observation can also be a one-forward XI by exchanging
            # one eligible MID. Keep the sampled defender count in both directions.
            flex.update({s: (s[0], s[1] - 1, 1) for s in shapes if s[2] == 0 and 1 <= s[1] <= 8})
        forward_start = 1.0
        if flex or mixed:
            outfield = eligible[1] + eligible[2] + eligible[3]
            starts = tuple(_scaled_starts(self._states, outfield, 10)[-counts[2] :])
            forward_start = min(1.0, fsum(starts))
        decision = _mixed_decision(shapes, flex, forward_start) if mixed else None
        slot = None
        if decision is not None and counts[2] > 1:
            slot = _forward_plan(
                eligible[3],
                starts,
                tuple(self._states[i].healthy_cap for i in eligible[3]),
                decision.feasible,
            )
        plans = {
            s: tuple(
                slot
                if slot is not None and k == 1 and pool == eligible[3]
                else _role_plan(self._states, pool, k)
                for pool, k in zip(eligible, (1, *s), strict=True)
            )
            for s in set(choices).union(flex.values())
        }
        return _Options(available, choices, plans, flex, forward_start, not shapes, decision)

    def _pair(
        self,
        exits: list[tuple[int, int]],
        bench: list[int],
        rng: Random,
        *,
        group_member: int | None = None,
        group_weight: float = 0.0,
    ) -> list[tuple[int, int, int]]:
        """Consume both lists, matching players without replacement by bench propensity."""
        if not bench or not exits:
            return []
        if len(exits) > len(bench):
            rng.shuffle(exits)
        bench.sort(
            key=lambda i: rng.expovariate(
                group_weight if i == group_member else self._states[i].p_sub_if_healthy_bench
            ),
            reverse=True,
        )
        pairs = []
        while bench and exits:
            outgoing, minute = exits.pop()
            pairs.append((outgoing, minute, bench.pop()))
        return pairs

    def sample(self, available: list[bool], rng: Random) -> list[tuple[int, int, int]]:
        """Return (local index, minutes before entry, minutes played) for active players."""
        flags = tuple(available)
        if (options := self._cache.get(flags)) is None:
            options = self._cache[flags] = self._options(flags)
        shape = options.shapes[int(rng.random() * len(options.shapes))]
        u = rng.random()
        bench_forward = None
        bench_weight = 0.0
        if options.mixed is not None:
            decision = options.mixed
            self.mixed_draws += 1
            self.pooled_start_sum += decision.pooled
            self.feasible_start_sum += decision.feasible
            self.clipped_draws += decision.feasible != decision.pooled
            if shape in options.flex:
                self.switchable_draws += 1
                if (u < decision.start_if_flexible) != bool(shape[2]):
                    self.restored_draws += shape[2] == 0
                    self.flex_draws += shape[2] == 1
                    shape = options.flex[shape]
            elif shape[2]:
                self.forced_start_draws += 1
            else:
                self.forced_bench_draws += 1
            self.mixed_starts += shape[2]
        elif u >= options.forward_start and shape in options.flex:
            shape = options.flex[shape]
            self.flex_draws += 1
        plan = options.plans[shape]
        active: dict[int, tuple[int, int]] = {}
        pairs: list[tuple[int, int, int]] = []
        unmatched: list[tuple[int, int]] = []
        spare: list[int] = []
        seeds = tuple(rng.getrandbits(128) for _ in _ROLES)
        if options.mixed is not None and self._forward_subs:
            forwards = plan[-1].pool
            self.pool_draws += len(forwards) > 1
            if not shape[2]:
                weights = [self._states[i].p_sub_if_healthy_bench for i in forwards]
                bench_weight = fsum(weights)
                if len(forwards) == 1:
                    bench_forward = forwards[0]
                elif bench_weight > 0:
                    # One route into the existing MID lottery. Keep all other
                    # forwards in the ordinary fallback, without duplicate entries.
                    pick = Random(b"v31-forward-bench:" + seeds[-1].to_bytes(16))
                    bench_forward = pick.choices(forwards, weights=weights, k=1)[0]
        for role, group, pool, seed in zip(_ROLES, plan, options.available, seeds, strict=True):
            # A return in one role must not move other roles' selection streams.
            stream = Random(seed)
            exits: list[tuple[int, int]] = []
            for i in group.starters(stream):
                p = self._states[i]
                active[i] = (0, 90)
                if stream.random() >= p.p_60_if_start:
                    exits.append((i, 45 if role == "GK" else 52))
                elif role != "GK" and stream.random() >= max(
                    0.15, (p.mean_mins_if_start - 72.0) / 18.0
                ):
                    exits.append((i, 74))
            # Move the benched forward to the MID pool once. An unused player
            # remains eligible for the existing last-resort outfield pairing.
            if bench_forward is not None:
                if role == "MID":
                    pool = (*pool, bench_forward)
                elif role == "FWD":
                    pool = tuple(i for i in pool if i != bench_forward)
            bench = [
                i for i in pool if i not in active and self._states[i].p_sub_if_healthy_bench > 0
            ]
            pairs.extend(
                self._pair(
                    exits, bench, stream, group_member=bench_forward, group_weight=bench_weight
                )
            )
            if role != "GK":
                unmatched.extend(exits)
                spare.extend(bench)
        pairs.extend(self._pair(unmatched, spare, rng))
        if len(pairs) > 5:
            pairs = rng.sample(pairs, 5)
        # Reuse seed material with a distinct label so the caller's random stream
        # and all selected pairs remain identical to the fixed-length control.
        timer = Random(b"v31-cameos:" + seeds[-1].to_bytes(16)) if self._cameo_lengths else None
        for out, minute, incoming in pairs:
            if timer is not None and minute == 74:
                duration = timer.choice(self._cameo_lengths)
                minute = 90 - duration
                self.timed_subs += 1
                self.short_subs += duration < 10
            active[out] = (0, minute)
            active[incoming] = (minute, 90 - minute)
            self.cross_role_subs += (
                self._states[out].target.position != self._states[incoming].target.position
            )
            self.forward_subs_used += (
                incoming == bench_forward and self._states[out].target.position == "MID"
            )
        self.relaxed_draws += any(g.relaxed for g in plan)
        self.fallback_draws += options.fallback
        return [(i, *active[i]) for i in sorted(active)]
