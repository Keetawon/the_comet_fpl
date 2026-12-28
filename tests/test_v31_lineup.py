"""The V3.1 lineup experiment uses FPL positions and synthetic, fit rosters."""

from collections import Counter
from dataclasses import replace
from random import Random

import pytest

from fpl.models.player_engine_v3 import PlayerEngineV3, PreparedPlayerState, RosterPlayerTarget
from fpl.models.v31_lineup import ClubLineup


def _squad(
    gk: int = 2, defenders: int = 7, mids: int = 8, forwards: int = 4
) -> list[PreparedPlayerState]:
    roles = ["GK"] * gk + ["DEF"] * defenders + ["MID"] * mids + ["FWD"] * forwards
    return PlayerEngineV3()._prepare_club_roster(
        [RosterPlayerTarget(i + 1, str(i), role, 1, 55) for i, role in enumerate(roles)]
    )


def _role_counts(
    states: list[PreparedPlayerState], draw: list[tuple[int, int, int]], minute: int
) -> tuple[int, ...]:
    counts = Counter(
        states[i].target.position for i, start, m in draw if start < minute <= start + m
    )
    return tuple(counts[p] for p in ("GK", "DEF", "MID", "FWD"))


def test_complete_shape_throughout_no_repeat_or_absent_including_keeper() -> None:
    states = [replace(p, p_60_if_start=0.0) for p in _squad(2, 9, 8, 6)]
    lineup = ClubLineup(states, ((3, 4, 3), (4, 4, 2)))
    available = [True] * len(states)
    available[3] = False
    keeper_sub = False
    for seed in range(40):
        draw = lineup.sample(available, Random(seed))
        assert draw == lineup.sample(available, Random(seed))
        assert len(draw) == len({i for i, _, _ in draw}) == 16
        assert sum(m for _, _, m in draw) == 990
        assert all(available[i] and start + m <= 90 and m > 0 for i, start, m in draw)
        shape = _role_counts(states, draw, 1)
        assert shape in ((1, 3, 4, 3), (1, 4, 4, 2))
        assert all(_role_counts(states, draw, m) == shape for m in range(1, 91))
        keeper_sub |= any(start == 45 for _, start, _ in draw)
        assert all(start in (0, 45, 52) for _, start, _ in draw)
    assert keeper_sub


def test_empirical_frequencies_and_tight_caps_with_unavailable_forwards() -> None:
    states = _squad()
    lineup = ClubLineup(states, ((3, 4, 3), (3, 4, 3), (4, 4, 2)))
    available = [True] * len(states)
    rng = Random(19)
    n = sum(
        _role_counts(states, lineup.sample(available, rng), 1) == (1, 3, 4, 3) for _ in range(1500)
    )
    assert 920 < n < 1080
    available[-2:] = [False, False]
    for _ in range(50):
        assert _role_counts(states, lineup.sample(available, rng), 1) == (1, 4, 4, 2)


def test_sparse_fallback_full_minutes_and_impossible_squad() -> None:
    states = [replace(p, p_60_if_start=0.0) for p in _squad(1, 4, 5, 1)]
    for shapes in ((), ((4, 4, 2),)):
        lineup = ClubLineup(states, shapes)
        assert sorted(lineup.sample([True] * 11, Random(10))) == [(i, 0, 90) for i in range(11)]
        with pytest.raises(ValueError, match="feasible"):
            lineup.sample([True] * 10 + [False], Random(10))
        with pytest.raises(ValueError, match="keeper"):
            lineup.sample([False] + [True] * 10, Random(10))


def test_role_streams_isolate_return_and_74_minute_changes() -> None:
    states = [
        replace(
            p, p_60_if_start=1.0, mean_mins_if_start=90.0 if p.target.position != "DEF" else 72.0
        )
        for p in _squad(defenders=9)
    ]
    lineup = ClubLineup(states, ((4, 5, 1),))
    available = [True] * len(states)
    absent = available.copy()
    absent[2] = False
    seen_return = False
    for seed in range(50):
        before = lineup.sample(absent, Random(seed))
        after = lineup.sample(available, Random(seed))
        assert all(start in (0, 74) for _, start, _ in after)
        assert [x for x in before if states[x[0]].target.position != "DEF"] == [
            x for x in after if states[x[0]].target.position != "DEF"
        ]
        seen_return |= any(i == 2 for i, _, _ in after)
    assert seen_return


def test_scaled_odds_and_eligible_bench_only() -> None:
    states = _squad(2, 4, 5, 1)
    states[0] = replace(states[0], raw_healthy_start=0.985, healthy_cap=0.75, p_60_if_start=0.0)
    states[1] = replace(states[1], raw_healthy_start=0.001, p_sub_if_healthy_bench=0.0)
    lineup = ClubLineup(states, ())
    rng = Random(73)
    draws = [lineup.sample([True] * len(states), rng) for _ in range(1000)]
    assert 700 < sum((0, 0, 90) in d for d in draws) < 800
    assert all((1, 45, 45) not in d for d in draws)


def test_malformed_inputs_fail_closed() -> None:
    states = _squad()
    with pytest.raises(ValueError, match="shape"):
        ClubLineup(states, ((4, 4, 3),))
    with pytest.raises(ValueError, match="duplicate"):
        ClubLineup([*states, states[-1]], ())
    with pytest.raises(ValueError, match="availability"):
        ClubLineup(states, ()).sample([True], Random(20))


def test_replacement_priority_cross_role_last_resort_and_counters() -> None:
    states = [replace(p, p_60_if_start=1.0, mean_mins_if_start=90.0) for p in _squad(2, 6, 5, 1)]
    states[2] = replace(states[2], p_60_if_start=0.0, raw_healthy_start=1.0)
    states[-1] = replace(states[-1], p_60_if_start=0.0)
    lineup = ClubLineup(states, ((4, 5, 1),))
    rng = Random(1)
    for _ in range(50):
        draw = lineup.sample([True] * len(states), rng)
        assert (len(states) - 1, 0, 52) in draw
        assert _role_counts(states, draw, 90)[-1] == 0
        assert sum(m for _, _, m in draw) == 990
    assert lineup.fallback_draws == 0
    assert lineup.relaxed_draws == lineup.cross_role_subs == 50
    no_fwd = [True] * (len(states) - 1) + [False]
    assert _role_counts(states, lineup.sample(no_fwd, rng), 1) == (1, 5, 5, 0)
    assert lineup.fallback_draws == 1
    assert lineup.relaxed_draws == 51


def test_observed_no_fwd_shape_is_empirical() -> None:
    states = _squad(2, 4, 7, 0)
    lineup = ClubLineup(states, ((3, 7, 0),))
    assert _role_counts(states, lineup.sample([True] * len(states), Random(3)), 1) == (1, 3, 7, 0)
    assert lineup.fallback_draws == 0


def test_lone_forward_uses_pooled_probability_when_mids_can_cover() -> None:
    # 20 interchangeable outfielders, ten slots. A lone forward should start half the time.
    states = [replace(p, raw_healthy_start=0.5) for p in _squad(2, 8, 11, 1)]
    lineup = ClubLineup(states, ((4, 5, 1),))
    rng = Random(240)
    counts = Counter(
        _role_counts(states, lineup.sample([True] * len(states), rng), 1) for _ in range(1000)
    )
    assert 440 < counts[1, 4, 5, 1] < 560
    assert counts[1, 4, 6, 0] == lineup.flex_draws == 1000 - counts[1, 4, 5, 1]
    assert lineup.relaxed_draws == counts[1, 4, 5, 1]
    assert lineup.fallback_draws == 0
