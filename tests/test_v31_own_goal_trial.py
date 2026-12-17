"""Pairing, probability and support tests on synthetic control draws."""

from collections import Counter

import pytest
from scripts.v31_own_goal_shadow import Changes, Shift
from scripts.v31_own_goal_trial import VERSION, projection, seal


def _case():
    shift = Shift(-2, -3, -1, Counter({2: -1, 0: 1}))
    x = Changes(1, 0, 1, 0, shift, shift)
    leg = {
        "availability": 0.5,
        "available_trials": 2,
        "xp": 0.5,
        "decision": {"p_return": 0.25, "p_multi": 0.0, "goals": 0.25},
    }
    return x, leg


def test_condition_once_and_recover_original_mean():
    x, leg = _case()
    r = projection(x, leg, [0.75, 0.0, 0.25], 2)
    assert r["credit"]["pmf"] == pytest.approx([0.875, 0.0, 0.125])
    assert r["full"]["xp"] == 0.25
    assert r["full"]["unbounded_shift"] == -0.375
    assert r["full"]["bonus_shift"] == -0.125
    assert r["p_return"] == 0.125
    assert r["goals"] == 0.125
    assert r["own_goals"] == 0
    assert leg["xp"] == 0.5


def test_absent_player_has_no_intervention():
    x, leg = _case()
    leg.update(
        availability=0.0,
        available_trials=0,
        xp=0.0,
        decision={"p_return": 0.0, "p_multi": 0.0, "goals": 0.0},
    )
    assert projection(Changes(), leg, [1.0, 0.0, 0.0], 2)["full"]["pmf"] == [1.0, 0.0, 0.0]
    with pytest.raises(ValueError, match="absen"):
        projection(x, leg, [1.0, 0.0, 0.0], 2)


def test_reject_corrupt_pmf():
    x, leg = _case()
    x.full.pmf[1] += 1
    with pytest.raises(ValueError, match="distribution"):
        projection(x, leg, [0.75, 0.0, 0.25], 2)


def test_seal_requires_predeadline():
    with pytest.raises(ValueError, match="deadline"):
        seal(
            {
                "version": VERSION,
                "as_of": "2026-12-16T03:00:00Z",
                "created_at": "2026-12-19T11:00:00Z",
                "deadline": "2026-12-19T11:00:00Z",
            }
        )
