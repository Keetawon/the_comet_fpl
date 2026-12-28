"""Synthetic comparison guards for the opt-in, offline lineup replay."""

import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import pytest

from fpl.jobs.v31_availability_shadow import (
    _Arm,
    _check_forward_pair,
    _check_lineup_pair,
    _check_timing,
    _lineup_totals,
    _simulate_arm,
)
from fpl.models.player_engine_v3 import MinuteEvidence
from tests import test_v31_lineup_integration as synthetic


def _starters():
    # One player misses the second draw. The replacement is another starter in that draw.
    full = MinuteEvidence(2, 2, 2, 0, 2, 180, 180, 0)
    half = MinuteEvidence(2, 1, 1, 0, 1, 90, 90, 0)
    return [full] * 10 + [half, half]


STATS = {"fallback_draws": 0, "relaxed_draws": 1, "flex_draws": 0, "cross_role_subs": 0}


def test_preserves_raw_minutes_and_start_counts():
    players = _starters()
    assert _lineup_totals(players, STATS, 2) == {
        **STATS,
        "starts": 22,
        "total_minutes": 1980,
        "sub_appearances": 0,
    }
    with pytest.raises(ValueError, match="lineup totals"):
        _lineup_totals(players[:-1], STATS, 2)
    for change in ({"total_minutes": 179}, {"starts": 1}, {"draws": 1}):
        with pytest.raises(ValueError, match="lineup totals"):
            _lineup_totals([replace(players[0], **change), *players[1:]], STATS, 2)


@pytest.mark.parametrize(
    "bad",
    [
        {"fallback_draws": 3},
        {"relaxed_draws": -1},
        {"cross_role_subs": 1},
        {"flex_draws": True},
    ],
)
def test_rejects_invalid_diagnostics(bad):
    with pytest.raises(ValueError, match="lineup totals"):
        _lineup_totals(_starters(), {**STATS, **bad}, 2)


def test_team_grid_must_match_the_identical_availability_case():
    control = {"score_evidence": {"joint_grid": [[0.5, 0.5]]}}
    _check_lineup_pair(control, {**control, "lineups": {}})
    with pytest.raises(ValueError, match=r"team.*changed"):
        _check_lineup_pair(control, {"score_evidence": {"joint_grid": [[0.4, 0.6]]}})


@pytest.mark.parametrize("key", ["available_trials", "starts", "sub_appearances", "sixty_plus"])
def test_cameos_can_change_duration_only(key):
    counts = {"draws": 2, "available_trials": 2, "starts": 1, "sub_appearances": 1, "sixty_plus": 1}
    _check_timing({"counts": counts}, {"counts": {**counts, "sub_minutes": 4}})
    with pytest.raises(ValueError, match="timing changed"):
        _check_timing({"counts": counts}, {"counts": {**counts, key: 0}})


def test_timing_diagnostic_counts_are_bounded_by_subs():
    stats = {**STATS, "timed_subs": 0, "short_subs": 0}
    _lineup_totals(_starters(), stats, 2, timed=True)
    for key in ("timed_subs", "short_subs"):
        with pytest.raises(ValueError, match="lineup totals"):
            _lineup_totals(_starters(), {**stats, key: 1}, 2, timed=True)


def test_spawn_and_serial_replay_agree_for_fixed_and_timed_lineups(monkeypatch):
    # Reuse the synthetic fixture builder. Only intercept its final call in the test module.
    monkeypatch.setattr(synthetic, "predict_horizon_v3", lambda runtime, **kw: (runtime, kw))
    runtime, kw = synthetic._horizon(history=synthetic._with_cameos(1, 3))
    inputs = SimpleNamespace(
        runtime=runtime, schedule=kw["schedule"], teams=kw["team_map"], roster=kw["roster_players"]
    )
    manifest = SimpleNamespace(
        season=kw["season"],
        gw_from=kw["gw_from"],
        base_seed=kw["base_seed"],
        fixture_points_support_max=kw["max_points"],
    )
    simulate = partial(_simulate_arm, inputs, manifest, 8)
    arms = [_Arm("lineup", {}, True, False), _Arm("timed_lineup", {}, True, True)]
    serial = [simulate(arm) for arm in arms]
    assert serial[0][3] != serial[1][3]  # Exercise an actual change in minutes.
    with ProcessPoolExecutor(
        max_workers=2, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        assert list(pool.map(simulate, arms)) == serial


FORWARD = {
    **STATS,
    "timed_subs": 0,
    "short_subs": 0,
    "mixed_draws": 2,
    "switchable_draws": 1,
    "forced_start_draws": 1,
    "forced_bench_draws": 0,
    "restored_draws": 0,
    "mixed_starts": 1,
    "clipped_draws": 0,
    "pooled_start_sum": 1.3,
    "feasible_start_sum": 1.3,
}


def test_forward_evidence_reconciles_counts_and_bounds():
    _lineup_totals(_starters(), FORWARD, 2, timed=True, single_forward=True)
    for bad in (
        {"pooled_start_sum": float("nan")},
        {"feasible_start_sum": 2.01},
        {"mixed_draws": 3},
        {"forced_start_draws": 2},
        {"switchable_draws": 2},
        {"forced_bench_draws": 1},
        {"mixed_starts": 0},
        {"restored_draws": 2},
        {"clipped_draws": True},
        {"clipped_draws": 3},
        {"feasible_start_sum": 1.8},
    ):
        with pytest.raises(ValueError, match="lineup totals"):
            _lineup_totals(_starters(), {**FORWARD, **bad}, 2, timed=True, single_forward=True)
    with pytest.raises(ValueError, match="lineup totals"):
        _lineup_totals(
            _starters(),
            {**FORWARD, "forward_subs_used": 1},
            2,
            timed=True,
            single_forward=True,
            forward_subs=True,
        )


def test_forward_guard_checks_roles_opponents_and_unchanged_matches():
    orig = {"counts": {"starts": 1, "total_minutes": 70}, "decision": {"xp": 2.0}}
    different = {"counts": {"starts": 0, "total_minutes": 3}, "decision": {"xp": 1.0}}

    def check(other, position="MID", own=True, match=True, bench=False):
        _check_forward_pair(
            orig, other, position=position, eligible_side=own, eligible_match=match, bench=bench
        )

    check(different)
    check({**orig, "decision": {"xp": 3.0}}, own=False)
    for params in ({"position": "GK"}, {"position": "DEF"}, {"own": False}, {"bench": True}):
        with pytest.raises(ValueError, match="forward"):
            check(different, **params)
    with pytest.raises(ValueError, match="forward"):
        check({**orig, "decision": {"xp": 3.0}}, own=False, match=False)
