"""Isolate the three uses of doubtful zeroes in start selection."""

from dataclasses import replace

import pytest

from fpl.models.player_engine_v3 import DoubtfulRole
from tests.test_v31_lineup_integration import _eleven, _engine, _horizon, _squad
from tests.test_v31_return_trial import _options


def _rows(doubtful=1):
    starts = [_eleven(g)[8] for g in range(1, 5)]
    missed = [
        replace(_eleven(g)[8], minutes=0, starts=0, was_unavailable_zero=g > 4 + doubtful)
        for g in range(5, 9)
    ]
    return starts + missed


def test_only_start_input_changes_even_when_full_recoding_would_change_bench():
    history = _rows(2)
    engine = _engine(history)
    target = _squad(1)[8]
    base = engine._prepare_club_roster([target])[0]
    stages = [
        engine._return_state(base, DoubtfulRole((5, 6), method))
        for method in ("weight", "absence", "full")
    ]
    corrected = _engine(_rows(0))._prepare_club_roster([target])[0]
    assert base.raw_healthy_start < stages[0].raw_healthy_start
    assert stages[1].raw_healthy_start == pytest.approx(stages[0].raw_healthy_start * 0.82 / 0.42)
    assert stages[1].raw_healthy_start < stages[2].raw_healthy_start
    assert stages[2].raw_healthy_start == corrected.raw_healthy_start
    assert stages[2].raw_healthy_start >= 0.935
    for state in stages:
        assert replace(state, raw_healthy_start=base.raw_healthy_start) == base
    assert engine._prepare_club_roster([target]) == [base]
    assert engine._by_code[108] == history


def test_threshold_is_separate_from_absence_counts():
    engine = _engine(_rows())
    state = engine._prepare_club_roster([_squad(1)[8]])[0]
    weight, absence, full = [
        engine._return_state(state, DoubtfulRole((5,), m)) for m in ("weight", "absence", "full")
    ]
    assert state.raw_healthy_start < weight.raw_healthy_start
    assert weight == absence
    assert full.raw_healthy_start > absence.raw_healthy_start


@pytest.mark.parametrize(
    "bad",
    [
        "empty",
        "bool",
        "not_zero",
        "old_club",
        "unobserved",
        "no_injury",
        "played",
        "wrong_order",
        "duplicate",
        "already",
        "method",
        "inactive",
    ],
)
def test_only_a_terminal_verified_run_of_zeros_qualifies(bad):
    rows = _rows(2)
    fixtures = (5, 6)
    if bad == "empty":
        fixtures = ()
    if bad == "bool":
        fixtures = (True, 6)
    if bad == "not_zero":
        fixtures = (4, 5, 6)
    if bad == "wrong_order":
        fixtures = (6, 5)
    if bad == "duplicate":
        fixtures = (5, 5, 6)
    if bad == "already":
        fixtures = (5, 6, 7)
    if bad == "no_injury":
        rows = rows[:6]
    if bad == "played":
        rows[-1] = replace(rows[-1], minutes=1)
    if bad == "old_club":
        rows[5] = replace(rows[5], team_code=3)
    if bad == "unobserved":
        rows[4] = replace(rows[4], starts_observed=False)
    engine = _engine(rows)
    target = replace(_squad(1)[8], avail_prob=0.5 if bad == "inactive" else 1.0)
    state = engine._prepare_club_roster([target])[0]
    with pytest.raises(ValueError, match="doubtful"):
        engine._return_state(
            state, DoubtfulRole(fixtures, "other" if bad == "method" else "weight")
        )


def test_linked_role_retains_original_order_opposition_and_availability():
    history = _rows(2)
    opts = _options()
    old, new = {}, {}
    base = _horizon(history=history, minute_evidence=old, **opts)
    changed = _horizon(
        history=history,
        minute_evidence=new,
        return_roles={(10, 108): DoubtfulRole((5, 6), "full")},
        **opts,
    )
    assert base[0] == changed[0]
    assert new[10, 108].starts > old[10, 108].starts
    assert all(new[k].available_trials == v.available_trials for k, v in old.items())
    assert all(new[k] == v for k, v in old.items() if k[1] >= 200)
    assert sum(v.total_minutes for v in new.values()) == 120 * 990 * 2
    assert _horizon(history=history, **opts) == base
