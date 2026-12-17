"""Synthetic paired checks for timing-only V3.1 substitutions."""

from collections import Counter
from dataclasses import replace
from random import Random

import pytest

from fpl.models.v31_lineup import ClubLineup
from tests.test_v31_lineup import _squad


def test_timing_only_preserves_selection_early_exits_and_caller_stream() -> None:
    states = [
        replace(
            p, p_60_if_start=float(p.target.position not in {"GK", "DEF"}), mean_mins_if_start=72.0
        )
        for p in _squad(2, 8, 8, 4)
    ]
    flags = [True] * len(states)
    control = ClubLineup(states, ((4, 4, 2),))
    timed = ClubLineup(states, ((4, 4, 2),), cameo_lengths=(1, 9, 10, 30))
    before, after = Random(9), Random(9)
    actual: Counter[int] = Counter()
    protected: set[int] = set()
    for _ in range(120):
        original = control.sample(flags, before)
        draw = timed.sample(flags, after)
        assert before.getstate() == after.getstate()
        assert len(draw) == len(original) == 16
        assert sum(m for _, _, m in draw) == 990
        assert Counter(t for _, t, _ in draw if t) == Counter(
            m for _, t, m in draw if not t and m < 90
        )
        for (i, entry, minutes), (j, new_entry, new_minutes) in zip(original, draw, strict=True):
            assert (i, entry == 0, minutes >= 60) == (j, new_entry == 0, new_minutes >= 60)
            if entry == 74:
                assert new_minutes in (1, 9, 10, 30)
                assert new_entry + new_minutes == 90
                actual[new_minutes] += 1
            elif not entry and minutes == 74:
                assert new_minutes in (89, 81, 80, 60)
            else:
                assert (entry, minutes) == (new_entry, new_minutes)
                protected.add(entry)
    assert {45, 52} <= protected
    assert set(actual) == {1, 9, 10, 30}
    assert timed.timed_subs == actual.total()
    assert timed.short_subs == actual[1] + actual[9]
    assert control.timed_subs == control.short_subs == 0


def test_repeated_observations_retain_weight_for_cross_role_replacements() -> None:
    states = [
        replace(
            p, p_60_if_start=1.0, mean_mins_if_start=72.0 if p.target.position == "FWD" else 90.0
        )
        for p in _squad(1, 6, 5, 1)
    ]
    lineup = ClubLineup(states, ((4, 5, 1),), cameo_lengths=(5, 5, 10))
    rng = Random(22)
    durations = Counter(
        minutes
        for _ in range(1000)
        for _, entry, minutes in lineup.sample([True] * len(states), rng)
        if entry
    )
    assert set(durations) == {5, 10}
    assert lineup.cross_role_subs == lineup.timed_subs == durations.total()
    assert lineup.short_subs == durations[5]
    assert 0.60 < durations[5] / durations.total() < 0.73


def test_empty_support_replays_original_minutes() -> None:
    states = _squad()
    control = ClubLineup(states, ())
    empty = ClubLineup(states, (), cameo_lengths=())
    for seed in range(20):
        flags = [True] * len(states)
        draw = empty.sample(flags, Random(seed))
        assert draw == control.sample(flags, Random(seed))
        assert all(t in (0, 45, 52, 74) for _, t, _ in draw)
    assert empty.timed_subs == empty.short_subs == 0


@pytest.mark.parametrize("invalid", [(0,), (31,), (-1,), (True,), (1.0,), ("5",), (5, 0), [5]])
def test_invalid_cameo_lengths_rejected(invalid: object) -> None:
    with pytest.raises(ValueError, match="cameo"):
        ClubLineup(_squad(), (), cameo_lengths=invalid)  # type: ignore[arg-type]
