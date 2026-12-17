"""Event checks use synthetic joint draws, including goals without assists."""

from dataclasses import replace

import pytest
from scripts.v31_attack_trial import VERSION, counts_by_side, decision, seal

from fpl.models.player_engine_v3 import GoalCredit, MinuteEvidence, PlayerPredictionV3

_GOAL = GoalCredit(50, False, 10, 11)
_PEN = GoalCredit(72, True, 11, None)
_DRAWS = [(_GOAL, _PEN), (_GOAL,), (None,), ()]
_PLAYERS = {10, 11, 12}
_MINUTES = MinuteEvidence(4, 3, 2, 0, 2, 180, 180, 0)
_P = PlayerPredictionV3(11, "Player", "MID", 1, 0.0, 0.0, (1.0,), 1 / 3, 1 / 3, 2 / 3)


def test_double_involvement_is_one_return_and_availability_applies_once():
    side, counts = counts_by_side(_DRAWS, _PLAYERS)
    assert (side["team_goals"], side["uncovered"], side["penalty_goals"], side["assists"]) == (
        4,
        1,
        1,
        2,
    )
    assert counts[10]["one_plus"] == 2 and counts[10]["two_plus"] == 0
    x = decision(counts[11], _P, _MINUTES, 0.6)
    assert x["conditional"]["p_return"] == pytest.approx(2 / 3)
    assert x["decision"]["p_return"] == pytest.approx(0.4)
    assert x["decision"]["p_multi"] == pytest.approx(0.2)
    assert x["decision"]["p_goal"] == pytest.approx(0.2)
    assert x["decision"]["p_assist"] == pytest.approx(0.4)
    assert x["decision"]["attack_points"] == pytest.approx(2.2)
    assert x["decision"]["goals"] == x["decision"]["penalty_goals"]


def test_no_trials_means_no_conditional_estimate():
    _side, counts = counts_by_side(_DRAWS, _PLAYERS)
    v = decision(
        counts[12],
        replace(_P, code=12, ga_prob_zero=1.0, ga_prob_one=0.0),
        MinuteEvidence(4, 0, 0, 0, 0, 0, 0, 0),
        0.0,
    )
    assert v["conditional"] is None and v["decision"]["p_return"] == 0
    with pytest.raises(ValueError, match="involvement"):
        decision(counts[12], _P, _MINUTES, 0.5)


@pytest.mark.parametrize(
    "goal",
    [
        replace(_GOAL, scorer=12, assister=12),
        replace(_GOAL, assister=13),
        replace(_GOAL, scorer=14),
        replace(_GOAL, minute=91),
    ],
)
def test_invalid_credit_cannot_be_counted(goal):
    with pytest.raises(ValueError, match="credit"):
        counts_by_side([(goal,)], _PLAYERS)


def test_seal_rejects_late_recording():
    r = {
        "version": VERSION,
        "as_of": "2026-12-16T00:00:00Z",
        "created_at": "2026-12-19T11:00:00Z",
        "deadline": "2026-12-19T11:00:00Z",
    }
    with pytest.raises(ValueError, match="deadline"):
        seal(r)
