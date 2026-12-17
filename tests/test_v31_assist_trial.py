"""Signed transfers, changed return counts and availability weighting in one leg."""

from collections import Counter

import pytest
from scripts.v31_assist_shadow import Change
from scripts.v31_assist_trial import VERSION, project, seal


def _control():
    return {
        "available_trials": 2,
        "availability": 0.5,
        "xp": 1.0,
        "decision": {
            "assists": 0.25,
            "p_assist": 0.25,
            "p_return": 0.5,
            "p_multi": 0.25,
            "p_goal": 0.5,
            "goals": 0.5,
        },
    }


def test_reduce_multi_without_losing_single_return():
    d = Change(-1, -1, 0, -1, -1, -4, Counter({4: -1, 0: 1}))
    row = project(d, _control(), [0.75, 0.0, 0.0, 0.0, 0.25], 2)
    assert row["xp"] == 0.5
    assert row["assists"] == row["p_assist"] == row["p_multi"] == 0.125
    assert row["p_return"] == row["p_goal"] == 0.5
    assert row["pmf"] == pytest.approx([0.875, 0, 0, 0, 0.125])


def test_no_trials_has_no_new_mass():
    leg = _control()
    leg.update(available_trials=0, availability=0, xp=0)
    leg["decision"] = dict.fromkeys(leg["decision"], 0.0)
    assert project(Change(), leg, [1.0, 0.0], 32)["pmf"] == [1.0, 0.0]
    with pytest.raises(ValueError, match="absen"):
        project(Change(assists=1), leg, [1.0, 0.0], 32)


def test_reject_lost_mass_and_impossible_events():
    with pytest.raises(ValueError, match="distribution"):
        project(Change(pmf=Counter({0: 1})), _control(), [0.75, 0.0, 0.0, 0.0, 0.25], 2)
    with pytest.raises(ValueError, match="event"):
        project(Change(returns=-1), _control(), [0.75, 0.0, 0.0, 0.0, 0.25], 2)


def test_reject_late_record():
    with pytest.raises(ValueError, match="deadline"):
        seal(
            {
                "version": VERSION,
                "as_of": "2026-12-16T03:00:00Z",
                "created_at": "2026-12-19T11:00:00Z",
                "deadline": "2026-12-19T11:00:00Z",
            }
        )
