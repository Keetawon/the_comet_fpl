"""Synthetic paired draws for the opt-in V3.1 single-forward decision."""

from dataclasses import replace
from random import Random

import pytest

from fpl.models.player_engine_v3 import _scale_odds_to_sum
from fpl.models.v31_lineup import ClubLineup
from tests.test_v31_lineup import _role_counts, _squad

_MIXED = ((4, 5, 1), (4, 6, 0), (4, 5, 1), (4, 5, 1), (4, 6, 0))


def _pool(raw=0.5):
    players = [replace(p, raw_healthy_start=0.5) for p in _squad(2, 10, 9, 1)]
    players[-1] = replace(players[-1], raw_healthy_start=raw)
    target = _scale_odds_to_sum(
        [p.raw_healthy_start for p in players[2:]], [p.healthy_cap for p in players[2:]], 10
    )[-1]
    return players, target


def test_mixed_xis_use_one_pooled_decision_and_existing_random_numbers():
    players, target = _pool()
    available = [True] * len(players)
    control = ClubLineup(players, _MIXED, cameo_lengths=(1, 22))
    candidate = ClubLineup(players, _MIXED, cameo_lengths=(1, 22), single_forward=True)
    restored = dropped = starts = 0
    for seed in range(100):
        probe, old, new = Random(seed), Random(seed), Random(seed)
        shape = _MIXED[int(probe.random() * len(_MIXED))]
        use_forward = probe.random() < target
        before = control.sample(available, old)
        after = candidate.sample(available, new)
        assert _role_counts(players, before, 1)[-1] == shape[2] * use_forward
        assert _role_counts(players, after, 1) == (1, 4, 6 - use_forward, use_forward)
        assert sum(minutes for _, _, minutes in after) == 990
        assert len({i for i, _, _ in after}) == len(after)
        assert [i for i, start, _ in before if not start and i < 12] == [
            i for i, start, _ in after if not start and i < 12
        ]
        if shape[2] or not use_forward:
            assert after == before
            assert old.getstate() == new.getstate()
        restored += not shape[2] and use_forward
        dropped += shape[2] and not use_forward
        starts += use_forward
    assert candidate.mixed_draws == candidate.switchable_draws == 100
    assert candidate.restored_draws == restored > 0
    assert candidate.flex_draws == dropped > 0
    assert candidate.mixed_starts == starts
    assert candidate.pooled_start_sum == pytest.approx(target * 100)
    assert candidate.feasible_start_sum == pytest.approx(target * 100)
    assert candidate.clipped_draws == control.mixed_draws == 0


@pytest.mark.parametrize("raw", [0.001, 0.5, 0.985])
def test_duplicate_observations_and_forced_quota_use_feasible_mass(raw):
    players, target = _pool(raw)
    # Two forward starts forced by the seven-midfielder ceiling, one non-start
    # forced by no midfielder to exchange. The other two observations can switch.
    shapes = ((2, 7, 1), (3, 6, 1), (3, 7, 0), (2, 7, 1), (10, 0, 0))
    lineup = ClubLineup(players, shapes, single_forward=True)
    feasible = min(0.8, max(0.4, target))
    starts = forced_on = forced_off = 0
    for seed in range(100):
        probe = Random(seed)
        defenders = shapes[int(probe.random() * 5)][0]
        chance = (feasible - 0.4) / 0.4
        start = defenders == 2 or (defenders == 3 and probe.random() < chance)
        after = lineup.sample([True] * len(players), Random(seed))
        assert _role_counts(players, after, 1) == (1, defenders, 10 - defenders - start, start)
        starts += start
        forced_on += defenders == 2
        forced_off += defenders == 10
    assert lineup.forced_start_draws == forced_on > 0
    assert lineup.forced_bench_draws == forced_off > 0
    assert lineup.switchable_draws == 100 - forced_on - forced_off
    assert lineup.mixed_starts == starts
    assert lineup.pooled_start_sum == pytest.approx(target * 100)
    assert lineup.feasible_start_sum == pytest.approx(feasible * 100)
    assert lineup.clipped_draws == (100 if raw != 0.5 else 0)


def test_no_free_slot_when_only_five_mids_have_positive_eligibility():
    players = _squad(2, 10, 6, 1)
    players[-2] = replace(players[-2], healthy_cap=0.0)
    lineup = ClubLineup(players, ((4, 5, 1), (10, 0, 0)), single_forward=True)
    control = ClubLineup(players, ((4, 5, 1), (10, 0, 0)))
    for seed in range(20):
        flags = [True] * len(players)
        assert lineup.sample(flags, Random(seed)) == control.sample(flags, Random(seed))
    assert lineup.forced_start_draws + lineup.forced_bench_draws == lineup.mixed_draws == 20
    assert lineup.switchable_draws == 0
    assert lineup.feasible_start_sum == pytest.approx(10)


@pytest.mark.parametrize(
    ("shapes", "count"),
    [(_MIXED, 0), (_MIXED, 2), ((), 1), (((4, 5, 1),), 1), (((4, 6, 0),), 1)],
)
def test_outside_mixed_single_forward_support_original_stream_is_unchanged(shapes, count):
    players = _squad(2, 6, 7, 2)
    control = ClubLineup(players, shapes)
    candidate = ClubLineup(players, shapes, single_forward=True)
    flags = [True] * (len(players) - 2) + [True] * count + [False] * (2 - count)
    old, new = Random(18), Random(18)
    for _ in range(20):
        assert control.sample(flags, old) == candidate.sample(flags, new)
    assert new.getstate() == old.getstate()
    assert candidate.mixed_draws == candidate.restored_draws == 0


def test_availability_pool_selects_mixed_support_independently_per_trial():
    players = _squad(2, 6, 6, 2)
    lineup = ClubLineup(players, _MIXED, single_forward=True)
    for missing in ((), (-1,), (-1, -2), (-1, -3), (-2,)):
        flags = [True] * len(players)
        for i in missing:
            flags[i] = False
        draw = lineup.sample(flags, Random(52))
        assert all(flags[i] for i, _, _ in draw)
    # Removing one mid makes the no-forward shape infeasible.
    assert lineup.mixed_draws == 2


def test_lone_benched_forward_competes_for_midfielder_exits_only_when_enabled():
    players = [
        replace(
            p,
            mean_mins_if_start=90.0,
            p_60_if_start=0.0 if p.target.position == "MID" else 1.0,
            p_sub_if_healthy_bench=0.5,
        )
        for p in _squad(2, 7, 11, 1)
    ]
    players[-1] = replace(players[-1], raw_healthy_start=0.001)
    with pytest.raises(ValueError, match="single"):
        ClubLineup(players, _MIXED, forward_subs=True)
    old = ClubLineup(players, _MIXED, single_forward=True)
    new = ClubLineup(players, _MIXED, single_forward=True, forward_subs=True)
    flags = [True] * len(players)
    used = 0
    for seed in range(100):
        control = old.sample(flags, Random(seed))
        actual = new.sample(flags, Random(seed))
        assert [i for i, s, _ in control if s == 0] == [i for i, s, _ in actual if s == 0]
        assert len(actual) == len({i for i, _, _ in actual}) == 16
        assert sum(m for _, _, m in actual) == 990
        if (len(players) - 1, 52, 38) in actual:
            used += 1
    assert old.forward_subs_used == 0
    assert new.forward_subs_used == new.cross_role_subs == used
    assert 0 < used < 100


def test_bench_extension_cannot_manufacture_an_exit():
    players = [replace(p, mean_mins_if_start=90.0, p_60_if_start=1.0) for p in _squad(forwards=1)]
    new = ClubLineup(players, _MIXED, single_forward=True, forward_subs=True)
    for seed in range(20):
        actual = new.sample([True] * len(players), Random(seed))
        assert len(actual) == 11
    assert new.forward_subs_used == 0
