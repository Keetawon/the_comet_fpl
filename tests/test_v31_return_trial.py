"""Paired return-day and prior-role checks on synthetic squads only."""

from dataclasses import replace

import pytest

from fpl.validate.v31_injury_scenarios import injury_scenarios
from tests.test_v31_injury_scenarios import _case
from tests.test_v31_lineup_integration import _eleven, _horizon


def test_on_or_after_is_separate_and_can_include_last_match_only():
    audit, source = _case()
    old, _ = injury_scenarios(audit, source, player="all")
    new, _ = injury_scenarios(audit, source, player="all", include_day=True)
    day = new.pop("if_fit_on_or_after")
    assert old == new
    assert day == {**old["if_fit_after_notice"], (50, 11): 1.0}
    audit["rows"][2]["legs"] = audit["rows"][2]["legs"][:1]
    audit["rows"] = audit["rows"][1:]
    assert injury_scenarios(audit, source, player="all") == ({}, {"11": "no_later_fixture"})
    assert injury_scenarios(audit, source, player=11, include_day=True) == (
        {"if_fit_on_or_after": {(50, 11): 1.0}},
        {"11": "included"},
    )


def _history():
    prior = [p for f in (1, 2, 3) for p in _eleven(f)]
    post = [replace(_eleven(i)[8], starts=0, minutes=0) for i in (4, 5, 6)]
    return prior + post


def _options():
    return {
        "fixture_availability": {(10, 108): 1.0},
        "cameo_timing": True,
        "single_forward": True,
        "forward_subs": True,
        "forward_pool": True,
    }


def test_role_only_changes_the_returning_clubs_selection_under_fixed_availability():
    prior, new = {}, {}
    options = _options()
    history = _history()
    control = _horizon(history=history, minute_evidence=prior, **options)
    assert control == _horizon(history=history, return_roles=None, **options)
    trial = _horizon(
        history=history, minute_evidence=new, return_roles={(10, 108): (1, 2, 3)}, **options
    )
    assert control[0] == trial[0]
    assert prior[10, 108].starts < new[10, 108].starts
    assert all(m.available_trials == new[k].available_trials for k, m in prior.items())
    assert all(m == new[k] for k, m in prior.items() if k[1] >= 200)
    assert sum(m.total_minutes for m in new.values()) == 120 * 990 * 2
    assert sum(m.starts for m in new.values()) == 120 * 11 * 2
    assert control == _horizon(history=history, **options)


@pytest.mark.parametrize(
    "bad",
    ["wrong_order", "bad_id", "short", "unknown", "unavailable", "no_pool", "played", "inferred"],
)
def test_role_requires_verified_history_and_an_explicit_pool_return(bad):
    options = _options()
    history = _history()
    roles = {(10, 108): (1, 2, 3)}
    if bad == "wrong_order":
        roles[10, 108] = (1, 3, 2)
    if bad == "bad_id":
        roles[10, 108] = (True, 2, 3)
    if bad == "short":
        roles[10, 108] = (2, 3)
    if bad == "unknown":
        roles = {(10, 999): (1, 2, 3)}
    if bad == "unavailable":
        options["fixture_availability"] = {(10, 108): 0.5}
    if bad == "no_pool":
        options["forward_pool"] = False
    if bad == "played":
        history[-1] = replace(history[-1], minutes=1)
    if bad == "inferred":
        history[8] = replace(history[8], starts_observed=False)
    with pytest.raises(ValueError, match="return role"):
        _horizon(history=history, return_roles=roles, **options)


def test_role_mapping_reconciles_starts_and_minutes_and_abstains_if_played_later():
    from scripts.v31_return_trial import role_map

    from tests.test_v31_lineup_integration import _engine

    player = {
        "club_code": 1,
        "start_flags": [1, 1, 1],
        "starts": 3,
        "minutes": [75, 75, 75],
        "fixtures": [1, 2, 3],
        "reason": "supported",
    }
    metadata = {"players": {"108": player, "109": {"reason": "short_history"}}}
    eligible = {(10, 108): 1.0, (11, 108): 1.0, (11, 109): 1.0}
    rows = _history()
    assert role_map(_engine(rows), metadata, eligible) == {
        (10, 108): (1, 2, 3),
        (11, 108): (1, 2, 3),
    }
    player["minutes"][1] = 90
    with pytest.raises(ValueError, match="conflict"):
        role_map(_engine(rows), metadata, eligible)
    player["minutes"][1] = 75
    rows[-1] = replace(rows[-1], minutes=13)
    assert role_map(_engine(rows), metadata, eligible) == {}
    assert player["reason"] == "played_since"


def test_comparison_preserves_team_forecast_and_nonparticipating_sides():
    from scripts.v31_return_trial import check_change

    control = {"counts": {"available_trials": 10, "starts": 4}, "availability": 1.0}
    changed = {"counts": {"available_trials": 10, "starts": 7}, "availability": 1.0}
    check_change(control, changed, own=True, affected=True, allow_flag=False)
    with pytest.raises(ValueError, match="opponent"):
        check_change(control, changed, own=False, affected=True, allow_flag=False)
    with pytest.raises(ValueError, match="unchanged"):
        check_change(control, changed, own=False, affected=False, allow_flag=False)
    with pytest.raises(ValueError, match="availability"):
        check_change(
            control, dict(changed, availability=0.0), own=True, affected=True, allow_flag=False
        )


def test_replay_seal_binds_creation_and_blocks_late_or_overwritten_forecasts(tmp_path):
    from scripts.v31_return_trial import VERSION, read_trial, seal

    from fpl.jobs.v31_replay import write_report

    report = {
        "version": VERSION,
        "as_of": "2026-12-16T02:00:00Z",
        "created_at": "2026-12-17T10:00:00Z",
        "deadline": "2026-12-19T11:00:00Z",
    }
    path = tmp_path / "trial.json"
    seal(report)
    write_report(path, report)
    assert read_trial(path) == report
    with pytest.raises(FileExistsError):
        write_report(path, report)
    report["created_at"] = "2026-12-17T11:00:00Z"
    write_report(tmp_path / "edited.json", report)
    with pytest.raises(ValueError, match="digest"):
        read_trial(tmp_path / "edited.json")
    report["created_at"] = report["deadline"]
    with pytest.raises(ValueError, match="deadline"):
        seal(report)
