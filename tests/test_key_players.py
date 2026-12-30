"""The key-player game: hand-computed credit, criticality and failure cases."""

import math

import pytest

from fpl.models.key_players import (
    AbsenceCoefficients,
    SquadMember,
    absence_effect,
    credit_shares,
)

SQUAD = (
    SquadMember(1, "GK", 1.0, 0.0),
    SquadMember(2, "DEF", 0.5, 0.2),
    SquadMember(3, "MID", 1.0, 0.4),
    SquadMember(4, "FWD", 1.0, 0.5),
)
K = AbsenceCoefficients(attack=0.25, defence=0.04)


def test_credit_is_the_shapley_value_of_the_additive_game() -> None:
    shares = credit_shares(SQUAD)
    # Contributions 0, 0.1, 0.4 and 0.5 sum to one: efficiency, and a zero for the null player.
    assert shares == pytest.approx({1: 0.0, 2: 0.1, 3: 0.4, 4: 0.5})
    assert math.fsum(shares.values()) == pytest.approx(1.0)


def test_no_absentees_changes_nothing() -> None:
    effect = absence_effect(SQUAD, (), K)
    assert (effect.lost_credit, effect.own_rate, effect.opponent_rate) == (0.0, 1.0, 1.0)


def test_team_mates_recover_most_of_a_lost_player() -> None:
    effect = absence_effect(SQUAD, {4}, K)
    assert effect.lost_credit == pytest.approx(0.5)
    assert effect.own_rate == pytest.approx(0.5**0.25)
    assert 1.0 - effect.own_rate < effect.lost_credit
    assert effect.opponent_rate == 1.0


def test_a_defender_also_helps_the_opponent_in_proportion_to_starts() -> None:
    effect = absence_effect(SQUAD, {1, 2}, K)
    assert effect.opponent_rate == pytest.approx(math.exp(0.04 * 1.5))
    assert effect.own_rate == pytest.approx(0.9**0.25)


def test_losing_two_key_players_costs_more_than_the_sum() -> None:
    def loss(missing: set[int]) -> float:
        return 1.0 - absence_effect(SQUAD, missing, K).own_rate

    assert loss({2, 3}) > loss({2}) + loss({3})


def test_a_long_absentee_the_rating_already_forgot_costs_nothing() -> None:
    squad = (*SQUAD, SquadMember(5, "FWD", 0.0, 0.9))
    assert absence_effect(squad, {5}, K).own_rate == 1.0


def test_losing_everyone_is_bounded() -> None:
    assert absence_effect(SQUAD, {1, 2, 3, 4}, K).own_rate == pytest.approx(0.2**0.25)


@pytest.mark.parametrize(
    ("squad", "missing", "message"),
    [
        (SQUAD, {99}, "not in the squad"),
        ((*SQUAD, SQUAD[0]), set(), "repeats a player code"),
        ((SquadMember(1, "GK", 1.0, 0.0),), set(), "no measured goal involvement"),
    ],
)
def test_bad_squads_fail_closed(
    squad: tuple[SquadMember, ...], missing: set[int], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        absence_effect(squad, missing, K)


@pytest.mark.parametrize(
    "bad", [("AM", 0.5, 0.1), ("MID", 1.2, 0.1), ("MID", 0.5, math.nan), ("MID", 0.5, -0.1)]
)
def test_bad_players_fail_closed(bad: tuple[str, float, float]) -> None:
    with pytest.raises(ValueError, match=r"position|start_share|xgi_per_90"):
        SquadMember(1, *bad)
