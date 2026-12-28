"""Forward competition reaches only explicitly requested paired lineup trials."""

import pytest

from fpl.models.player_engine_v3 import PlayerEngineV3
from tests.test_v31_lineup_integration import _eleven, _horizon, _squad, _with_cameos
from tests.test_v31_minute_evidence import _MATCH


def test_forward_pool_requires_substitution_control_at_both_boundaries():
    options = {"cameo_timing": True, "single_forward": True, "forward_pool": True}
    with pytest.raises(ValueError, match="forward pool"):
        _horizon(**options)
    with pytest.raises(ValueError, match="forward pool"):
        PlayerEngineV3().simulate_fixture(
            match_pred=_MATCH,
            home_roster=_squad(1),
            away_roster=_squad(2),
            paired_trials=True,
            coherent_exposure=True,
            paired_lineups=True,
            seed=1,
            **options,
        )


@pytest.mark.parametrize("return_chance", [0.0, 0.5, 1.0])
def test_second_forward_competes_only_when_available(return_chance):
    options = {
        "history": _with_cameos(1, 4, 9) + _eleven(2, forwards=0),
        "fixture_availability": {(10, 116): return_chance, (10, 117): 0.0},
        "cameo_timing": True,
        "single_forward": True,
        "forward_subs": True,
    }
    old, new = {}, {}
    control = _horizon(**options, minute_evidence=old)
    assert control == _horizon(**options, forward_pool=False)
    candidate = _horizon(**options, minute_evidence=new, forward_pool=True)
    assert candidate[0] == control[0]
    assert old.keys() == new.keys()
    for key, after in new.items():
        assert old[key].available_trials == after.available_trials
        if key[1] >= 200:
            assert old[key] == after
        elif key[1] < 108:
            assert old[key].starts == after.starts
    assert sum(v.total_minutes for v in new.values()) == 2 * 990 * 120
    assert sum(v.starts for v in new.values()) == 2 * 11 * 120
    stats = candidate[2][10]["lineups"]
    for club, original in control[2][10]["lineups"].items():
        assert "pool_draws" not in original
        assert stats[club].keys() - original.keys() == {"pool_draws"}
    assert stats["2"]["pool_draws"] == 0
    home = stats["1"]
    assert home["mixed_draws"] == 120
    assert home["pool_draws"] == new[10, 116].available_trials
    assert home["mixed_starts"] == new[10, 115].starts + new[10, 116].starts
    if return_chance == 0:
        assert old == new
        assert control[:2] == candidate[:2]
    else:
        assert home["pool_draws"] > 0
        assert new[10, 116].starts > 0
