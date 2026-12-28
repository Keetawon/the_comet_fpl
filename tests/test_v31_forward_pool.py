"""A second eligible forward must not switch the whole XI back to observed quotas."""

from dataclasses import replace
from random import Random

import pytest

from fpl.models import v31_lineup as model
from tests.test_v31_lineup import _role_counts, _squad

MIXED = ((4, 6, 0), (4, 5, 1), (4, 6, 0))


def _draws(players, shapes=MIXED, *, pool=True):
    return model.ClubLineup(
        players,
        shapes,
        single_forward=True,
        forward_subs=True,
        forward_pool=pool,
        cameo_lengths=(2, 17),
    )


def test_a_negligible_extra_forward_does_not_remove_the_regular_starters_place():
    players = [replace(s, raw_healthy_start=0.5, healthy_cap=1.0) for s in _squad(2, 10, 9, 2)]
    players[-2] = replace(players[-2], raw_healthy_start=0.90)
    players[-1] = replace(players[-1], raw_healthy_start=0.00001)
    model_ = _draws(players)
    available = [True] * len(players)
    before = [*available[:-1], False]
    starts = [0, 0]
    for seed in range(500):
        for j, flags in enumerate((before, available)):
            draw = model_.sample(flags, Random(seed))
            starts[j] += any(i == len(players) - 2 and t == 0 for i, t, _ in draw)
            assert _role_counts(players, draw, 1) in ((1, 4, 5, 1), (1, 4, 6, 0))
            assert len({i for i, _, _ in draw}) == len(draw) <= 16
            assert sum(m for _, _, m in draw) == 990
    assert starts[0] > 400
    assert abs(starts[1] - starts[0]) <= 2
    assert model_.pool_draws == 500
    assert model_.mixed_draws == 1000


@pytest.mark.parametrize(
    ("masses", "caps", "total", "want", "relaxed"),
    [
        ((0.3, 0.1), (0.6, 0.3), 0.4, (0.3, 0.1), False),
        ((0.9, 0.6), (0.9, 0.6), 1, (0.6, 0.4), False),
        ((0.3, 0.1), (0.4, 0.4), 0.6, (0.35, 0.25), False),
        ((0.1, 0.1), (0.2, 0.2), 0.7, (0.35, 0.35), True),
    ],
)
def test_conditional_shares_respect_the_slot_and_individual_headroom(
    masses, caps, total, want, relaxed
):
    plan = model._forward_plan((4, 8), masses, caps, total)
    assert plan.quota == 1
    assert plan.pool == (4, 8)
    assert [total * p for p in plan.probabilities] == pytest.approx(want)
    assert plan.relaxed == relaxed


@pytest.mark.parametrize(
    "shapes", [(), ((4, 4, 2), (4, 6, 0), (4, 5, 1)), ((4, 5, 1),), ((4, 6, 0),), MIXED]
)
def test_preserves_lone_forward_and_shapes_outside_the_experiment(shapes):
    players = _squad(forwards=2)
    flags = [True] * len(players)
    if shapes == MIXED:
        flags[-1] = False
    old, new = _draws(players, shapes, pool=False), _draws(players, shapes)
    for seed in range(50):
        assert old.sample(flags, Random(seed)) == new.sample(flags, Random(seed))
    assert new.pool_draws == 0


def test_forward_bench_opportunity_uses_positive_weights_and_never_invents_an_exit():
    players = [
        replace(s, p_sub_if_healthy_bench=0.0, p_60_if_start=1.0, mean_mins_if_start=90)
        for s in _squad(forwards=3)
    ]
    for idx, weight in enumerate((0.0, 0.25, 0.75), start=len(players) - 3):
        players[idx] = replace(
            players[idx], raw_healthy_start=0.00001, p_sub_if_healthy_bench=weight
        )
    flags = [True] * len(players)
    no_exits = _draws(players)
    assert all(len(no_exits.sample(flags, Random(i))) == 11 for i in range(50))
    players = [replace(s, p_60_if_start=0.0) if s.target.position == "MID" else s for s in players]
    active = _draws(players)
    used = [0, 0, 0]
    for seed in range(400):
        draw = active.sample(flags, Random(seed))
        assert len(draw) == len({i for i, _, _ in draw}) <= 16
        assert sum(m for _, _, m in draw) == 990
        for i, t, _ in draw:
            if t and players[i].target.position == "FWD":
                used[i - (len(players) - 3)] += 1
    assert used[0] == 0
    assert 350 <= active.forward_subs_used <= 400
    # Spare forwards can also fill unmatched exits. The direct route remains unique.
    assert used[1] > 0 and used[2] > 0


def test_requires_earlier_substitution_control():
    with pytest.raises(ValueError, match=r"forward|Forward"):
        model.ClubLineup(_squad(), MIXED, forward_pool=True)


def test_one_midfielder_exit_competes_with_the_combined_bench_weight():
    # All ten starting outfield places can be filled without a forward.
    # One departing midfielder, one spare MID of weight 1 and two forwards
    # of weights 0.25 and 0.75 imply a 1/2, 1/8, 3/8 split on that departure.
    players = [
        replace(
            s,
            p_sub_if_healthy_bench=1.0,
            p_60_if_start=1.0,
            healthy_cap=1.0,
            raw_healthy_start=0.8,
            mean_mins_if_start=90.0,
        )
        for s in _squad(1, 4, 7, 2)
    ]
    players[5] = replace(players[5], p_60_if_start=0.0)
    for i, w in ((-2, 0.25), (-1, 0.75)):
        players[i] = replace(players[i], raw_healthy_start=0.00001, p_sub_if_healthy_bench=w)
    counts = [0, 0, 0]
    lineup = _draws(players)
    for seed in range(1500):
        draw = lineup.sample([True] * len(players), Random(seed))
        if _role_counts(players, draw, 1)[-1] > 0:
            continue
        subs = [i for i, t, _ in draw if t]
        if subs:
            assert len(subs) == 1
            counts[max(0, subs[0] - len(players) + 3)] += 1
    assert sum(counts) > 1100
    assert [x / sum(counts) for x in counts] == pytest.approx([0.5, 0.125, 0.375], abs=0.045)


def test_replay_pool_evidence_is_bounded_by_mixed_draws():
    from fpl.jobs.v31_availability_shadow import _lineup_totals
    from tests.test_v31_lineup_shadow import FORWARD, _starters

    def validate(count):
        stats = dict(FORWARD, pool_draws=count, forward_subs_used=0)
        return _lineup_totals(
            _starters(),
            stats,
            2,
            timed=True,
            single_forward=True,
            forward_subs=True,
            forward_pool=True,
        )

    assert validate(1)["pool_draws"] == 1
    for n in (3, True, -1):
        with pytest.raises(ValueError, match="lineup totals"):
            validate(n)


def test_replay_requires_the_bench_control_before_loading_protected_sources(tmp_path):
    from fpl.jobs.v31_availability_shadow import run_availability

    with pytest.raises(ValueError, match="forward"):
        run_availability(b"", tmp_path / "absent", forward_pool=True)
