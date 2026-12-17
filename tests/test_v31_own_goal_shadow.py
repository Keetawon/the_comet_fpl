"""Offline paired own-goal accounting and observation checks."""

from dataclasses import replace

import pytest
from scripts.v31_own_goal_shadow import OwnGoalObserver, conditional_probability

from fpl.models.player_engine_v3 import AttackDraw, GoalCredit, ScoredPlayer
from tests.test_v31_lineup_integration import _horizon
from tests.test_v31_minute_evidence import _MATCH


def test_optional_draw_observer_retains_scores_and_has_immutable_participants():
    from dataclasses import FrozenInstanceError

    old, new, minutes, other = {}, {}, {}, {}
    captured = []

    def watch(match, draw, events, people):
        assert match.fixture == 10 and draw == len(captured)
        assert all(p.minutes > 0 and p.entered_after + p.minutes <= 90 for p in people)
        assert all(p.points == max(0, min(34, p.before_bonus + p.bonus)) for p in people)
        captured.append((events, people))

    base = _horizon(attack_evidence=old, minute_evidence=minutes)
    assert base == _horizon(attack_evidence=new, minute_evidence=other, scoring_observer=watch)
    assert old == new and minutes == other
    assert [d for d, _ in captured] == old[10]
    with pytest.raises(FrozenInstanceError):
        captured[0][1][0].points = 0
    with pytest.raises(ValueError, match="observer"):
        _horizon(scoring_observer=watch)


_PRIOR = {
    "goals": 10,
    "own_goals": 5,
    "by_position": {p: {"minutes": 900, "own_goals": 1} for p in ("GK", "DEF", "MID", "FWD")},
}
# BPS 40, 34, 32, 32. Removing a forward goal leaves 16, 34, 32, 32.
_PLAYERS = (
    ScoredPlayer(11, 1, "FWD", 0, 90, 6, 40, 9, 3, 1),
    ScoredPlayer(12, 1, "MID", 0, 90, 5, 34, 7, 2, 1),
    ScoredPlayer(21, 2, "DEF", 0, 60, 0, 32, 1, 1, 0),
    ScoredPlayer(22, 2, "DEF", 60, 30, 0, 32, 1, 1, 0),
)
_GAME = replace(_MATCH, pen_share_home=0.5, pen_share_away=0.5)
_EVENT = GoalCredit(60, False, 11, 12)


def test_conditional_on_non_penalty_budget():
    assert conditional_probability(0.04, 0.20) == pytest.approx(0.05)
    for share in (None, 1.0, -0.05, 0.99, float("nan")):
        with pytest.raises(ValueError, match="share"):
            conditional_probability(0.04, share)


@pytest.mark.parametrize(("minute", "liable", "unaffected"), [(60, 21, 22), (61, 22, 21)])
def test_opposition_pitch_boundary_retains_assist_and_reallocates_bonus(minute, liable, unaffected):
    ob = OwnGoalObserver(_PRIOR, seed=12, cap=33)
    ob(_GAME, 0, AttackDraw((replace(_EVENT, minute=minute),), ()), _PLAYERS)
    n = ob.replicates
    assert ob.stats["own_goals"] == n
    assert ob.stats["retained_assists"] == n
    assert ob.changes[1, 11].removed == n
    assert ob.changes[1, 11].credit.points == -7 * n
    assert ob.changes[1, 11].return_loss == n
    assert ob.changes[1, 12].full.points == n
    assert ob.changes[1, 12].return_loss == 0
    assert ob.changes[1, liable].credit.points == n
    assert ob.changes[1, liable].liability == n
    assert ob.changes[1, liable].full.points == -n
    # The liable player remains third with 26 BPS, earning one bonus.
    assert ob.changes[1, liable].full.unbounded == -2 * n
    assert ob.changes[1, unaffected].full.points == n
    assert ob.changes[1, unaffected].liability == 0


def test_penalty_goals_cannot_be_reassigned():
    ob = OwnGoalObserver(_PRIOR, seed=12, cap=33)
    ob(_GAME, 0, AttackDraw((replace(_EVENT, penalty=True),), ()), _PLAYERS)
    assert ob.stats["penalties"] == ob.replicates
    assert ob.stats["own_goals"] == 0
    assert not ob.changes


def test_multiple_goals_and_upper_support():
    ob = OwnGoalObserver(_PRIOR, seed=12, cap=33)
    scorer = replace(_PLAYERS[0], before_bonus=34, points=33, involvement=2, bps=64)
    ob(_GAME, 0, AttackDraw((_EVENT, replace(_EVENT, assister=None)), ()), (scorer, *_PLAYERS[1:]))
    x = ob.changes[1, 11]
    assert x.removed == 2 * ob.replicates
    assert x.return_loss == x.multi_loss == ob.replicates
    assert x.full.unbounded == -11 * ob.replicates
    assert x.full.points == -7 * ob.replicates
    assert x.full.pmf[33] == -ob.replicates and x.full.pmf[26] == ob.replicates


def test_reject_uncovered_or_ineligible_recipient():
    ob = OwnGoalObserver(_PRIOR, seed=12, cap=33)
    with pytest.raises(ValueError, match="uncovered"):
        ob(_GAME, 0, AttackDraw((None,), ()), _PLAYERS)
    ob = OwnGoalObserver(_PRIOR, seed=12, cap=33)
    with pytest.raises(ValueError, match="opponent"):
        ob(_GAME, 0, AttackDraw((_EVENT,), ()), _PLAYERS[:2])


def test_no_rate_has_no_effect_and_sampling_is_repeatable():
    def run(rate):
        ob = OwnGoalObserver({**_PRIOR, "own_goals": rate, "goals": 100}, seed=121, cap=33)
        for d in range(24):
            ob(_GAME, d, AttackDraw((_EVENT,), ()), _PLAYERS)
        return ob

    assert not run(0).changes
    a, b = run(4), run(4)
    assert a.changes == b.changes and a.stats == b.stats
    assert 24 * 2 <= a.stats["own_goals"] <= 24 * 3
