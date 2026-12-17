"""Goal-by-goal observation must never consume randomness or allocate missing credit."""

import random
from dataclasses import replace

import pytest

from fpl.models.player_engine_v3 import RosterPlayerTarget
from tests.test_v31_lineup_integration import _horizon
from tests.test_v31_minute_evidence import _MATCH
from tests.test_v31_pitch_exposure import _FixedMinutes


@pytest.mark.parametrize("penalty", [True, False])
def test_one_event_per_goal_including_uncovered_minutes(monkeypatch, penalty):
    monkeypatch.setattr(random.Random, "random", lambda self: 0.5)
    monkeypatch.setattr(random.Random, "gauss", lambda self, mu, sigma: mu)
    # 1-1 in the 46th minute. Visiting keeper left after 45 minutes.
    events = []
    _FixedMinutes().simulate_fixture(
        match_pred=replace(_MATCH, pen_share_home=float(penalty)),
        home_roster=[RosterPlayerTarget(i, str(i), "MID", 1, 55) for i in (1, 2)]
        + [RosterPlayerTarget(3, "Absent", "FWD", 1, 70, 0.0)],
        away_roster=[RosterPlayerTarget(4, "Keeper", "GK", 2, 45)],
        seed=20,
        draws=1,
        coherent_exposure=True,
        attack_evidence=events,
    )
    assert len(events) == 1
    assert events[0].away == (None,)
    (goal,) = events[0].home
    assert goal.penalty is penalty and goal.minute == 46
    assert {goal.scorer, goal.assister} == {1, 2}


def test_horizon_preserves_all_outputs_and_recorded_draws():
    old, new, events = {}, {}, {}
    settings = {"fixture_availability": {(10, 102): 0.0, (10, 116): 0.5}}
    baseline = _horizon(**settings, minute_evidence=old)
    result = _horizon(**settings, minute_evidence=new, attack_evidence=events)
    assert result == baseline and new == old
    assert list(events) == [10] and len(events[10]) == 120
    assert any(draw.away and draw.home for draw in events[10])
    for draw in events[10]:
        for team, goals in [(1, draw.home), (2, draw.away)]:
            for g in goals:
                assert g is not None
                assert g.scorer != 102 and g.scorer // 100 == team and 1 <= g.minute <= 90
                if g.assister is not None:
                    assert g.assister not in (102, g.scorer) and g.assister // 100 == team


def test_evidence_needs_fresh_sinks_and_exposure():
    with pytest.raises(ValueError, match="attack evidence"):
        _horizon(minute_evidence={}, attack_evidence={10: []})
    with pytest.raises(ValueError, match="attack evidence"):
        _horizon(attack_evidence={})
    with pytest.raises(ValueError, match="attack evidence"):
        _FixedMinutes().simulate_fixture(
            match_pred=_MATCH, home_roster=[], away_roster=[], seed=1, draws=1, attack_evidence=[]
        )
