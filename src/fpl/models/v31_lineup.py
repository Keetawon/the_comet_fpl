"""Opt-in V3.1 lineup and replacement experiment, in FPL position categories."""

from __future__ import annotations

from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class _Options:
    available: tuple[tuple[int, ...], ...]
    shapes: tuple[_Shape, ...]
    plans: dict[_Shape, tuple[_RolePlan, ...]]
    flex: dict[_Shape, _Shape]
    forward_start: float
    fallback: bool


class ClubLineup:
    """One fixture's lineup plans and cumulative diagnostics across completed draws."""

    def __init__(
        self,
        states: list[PreparedPlayerState],
        shapes: tuple[_Shape, ...],
        *,
        cameo_lengths: tuple[int, ...] = (),
    ) -> None:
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
        self._cache: dict[tuple[bool, ...], _Options] = {}
        self.fallback_draws = 0
        self.flex_draws = 0
        self.relaxed_draws = 0
        self.cross_role_subs = 0
        self.timed_subs = 0
        self.short_subs = 0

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
        # One FPL forward on the roster need not start every match. Let an
        # extra midfield player cover the slot at V3's pooled non-start rate.
        flex = {
            s: (s[0], s[1] + 1, 0)
            for s in choices
            if s[2] == counts[2] == 1 and s[1] < min(counts[1], 7)
        }
        forward_start = 1.0
        if flex:
            outfield = eligible[1] + eligible[2] + eligible[3]
            forward_start = _scaled_starts(self._states, outfield, 10)[-1]
        plans = {
            s: tuple(
                _role_plan(self._states, pool, k) for pool, k in zip(eligible, (1, *s), strict=True)
            )
            for s in set(choices).union(flex.values())
        }
        return _Options(available, choices, plans, flex, forward_start, not shapes)

    def _pair(
        self, exits: list[tuple[int, int]], bench: list[int], rng: Random
    ) -> list[tuple[int, int, int]]:
        """Consume both lists, matching players without replacement by bench propensity."""
        if not bench or not exits:
            return []
        if len(exits) > len(bench):
            rng.shuffle(exits)
        bench.sort(
            key=lambda i: rng.expovariate(self._states[i].p_sub_if_healthy_bench), reverse=True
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
        if rng.random() >= options.forward_start and shape in options.flex:
            shape = options.flex[shape]
            self.flex_draws += 1
        plan = options.plans[shape]
        active: dict[int, tuple[int, int]] = {}
        pairs: list[tuple[int, int, int]] = []
        unmatched: list[tuple[int, int]] = []
        spare: list[int] = []
        seeds = tuple(rng.getrandbits(128) for _ in _ROLES)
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
            bench = [
                i for i in pool if i not in active and self._states[i].p_sub_if_healthy_bench > 0
            ]
            pairs.extend(self._pair(exits, bench, stream))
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
        self.relaxed_draws += any(g.relaxed for g in plan)
        self.fallback_draws += options.fallback
        return [(i, *active[i]) for i in sorted(active)]
