"""Key players as a cooperative game: who earns the credit, and whose absence hurts.

The club is a game whose players are the squad. Its value is the club's expected scoring
rate. Two different solution concepts answer two different questions:

* **Credit.** Expected goal involvement adds up over players, and the Shapley value of an
  additive game is each player's own term. Credit is therefore a player's share of the
  club's usual expected goals plus expected assists.
* **Criticality.** Losing a player costs the club ``v(N) - v(N without i)``, after
  team-mates and the replacement respond. Only a fraction of the lost credit is lost for
  good, so the value function is concave in the credit that remains.

Development-only. Nothing in the scheduled forecast imports this module. See
``docs/key-players-game-theory.md`` for the measured coefficients and their limits.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SquadMember:
    """One player as the club's current rating saw them, using earlier matches only."""

    code: int
    position: str
    # Share of the matches behind the club rating that the player started, equally decayed.
    # A long-term absentee drifts to zero here because the rating already reflects the loss.
    start_share: float
    xgi_per_90: float

    def __post_init__(self) -> None:
        if self.position not in ("GK", "DEF", "MID", "FWD"):
            raise ValueError(f"unknown position {self.position!r}")
        if not (math.isfinite(self.start_share) and 0.0 <= self.start_share <= 1.0 + 1e-9):
            raise ValueError("start_share must be a probability")
        if not (math.isfinite(self.xgi_per_90) and self.xgi_per_90 >= 0.0):
            raise ValueError("xgi_per_90 must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class AbsenceCoefficients:
    """``attack`` is the unrecovered part of lost credit (1 = nobody steps in, 0 = no loss)."""

    attack: float
    defence: float
    # A club cannot lose all of its credit: a full eleven always takes the field.
    min_remaining: float = 0.2


@dataclass(frozen=True, slots=True)
class AbsenceEffect:
    """Multipliers on the club's own scoring rate and on its opponent's."""

    lost_credit: float
    own_rate: float
    opponent_rate: float


def credit_shares(squad: Sequence[SquadMember]) -> dict[int, float]:
    """Shapley value of the additive goal-involvement game, normalised to sum to one."""
    if len({p.code for p in squad}) != len(squad):
        raise ValueError("squad repeats a player code")
    total = math.fsum(p.start_share * p.xgi_per_90 for p in squad)
    if total <= 0.0:
        raise ValueError("squad has no measured goal involvement")
    return {p.code: p.start_share * p.xgi_per_90 / total for p in squad}


def absence_effect(
    squad: Sequence[SquadMember], missing: Collection[int], coefficients: AbsenceCoefficients
) -> AbsenceEffect:
    """Effect of losing ``missing`` together. Joint losses exceed the sum of single ones."""
    shares = credit_shares(squad)
    unknown = set(missing) - shares.keys()
    if unknown:
        raise ValueError(f"missing players are not in the squad: {sorted(unknown)}")
    lost = math.fsum(shares[c] for c in sorted(set(missing)))
    defenders = math.fsum(
        p.start_share for p in squad if p.code in set(missing) and p.position in ("GK", "DEF")
    )
    remaining = max(coefficients.min_remaining, 1.0 - lost)
    return AbsenceEffect(
        lost_credit=lost,
        own_rate=remaining**coefficients.attack,
        opponent_rate=math.exp(coefficients.defence * defenders),
    )
