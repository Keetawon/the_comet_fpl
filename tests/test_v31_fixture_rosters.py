"""Synthetic fixture-level V3 availability, using the ordinary football and player engines."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest

from fpl.models.football_engine_v3 import FootballEngineV3
from fpl.models.player_engine_v3 import PlayerEngineV3
from fpl.models.v3_production_adapter import predict_horizon_v3

SEASON = "2026-27"
START = datetime(2026, 12, 20, 12, tzinfo=UTC)


def _game(fixture, gw, day, home, away):
    return [
        {
            "season": SEASON,
            "gw": gw,
            "fixture": fixture,
            "kickoff_time": START + timedelta(days=day),
            "team_id": team,
            "opponent_team_id": opponent,
            "was_home": team == home,
        }
        for team, opponent in [(home, away), (away, home)]
    ]


@pytest.fixture
def inputs():
    # Team 1 doubles in GW16, team 4 blanks. Schedule order differs from kickoff order.
    schedule = _game(30, 17, 7, 1, 2) + _game(20, 16, 3, 3, 1) + _game(10, 16, 0, 1, 2)
    teams = {1: 91, 2: 92, 3: 93, 4: 94}
    roster = [
        {
            "code": 10 * tid + idx,
            "position": position,
            "team_id": tid,
            "team_code": club,
            "web_name": position,
            "now_cost": 70,
            "avail_mult": 0.0 if tid == 1 and idx == 2 else 1.0,
        }
        for tid, club in teams.items()
        for idx, position in enumerate(("GK", "DEF", "FWD"))
    ]
    starter = SimpleNamespace(season=SEASON, team_code=91, minutes=90)
    runtime = SimpleNamespace(
        player_obs_by_code={12: [starter] * 4, 11: [starter] * 4},
        football_engine=Mock(wraps=FootballEngineV3()),
        player_engine=Mock(wraps=PlayerEngineV3()),
        promoted_codes=frozenset(),
        comp_kickoffs_by_club={},
        comp_player_rows={},
        live_setpieces={},
        prior_setpieces={},
    )
    return {
        "runtime": runtime,
        "season": SEASON,
        "gw_from": 16,
        "team_map": teams,
        "schedule": pl.DataFrame(schedule),
        "roster_players": roster,
        "use_sdp_football_v3": True,
        "incumbent_team_scored": {},
        "base_seed": 8,
        "draws": 40,
        "max_points": 33,
    }


def test_changes_only_this_leg_and_recomputes_missing_starters(inputs):
    original = deepcopy(inputs["roster_players"])
    options = {(20, 12): 1.0, (30, 11): 0.1}
    _, players, _ = predict_horizon_v3(**inputs, fixture_availability=options, paired_trials=True)
    runtime = inputs["runtime"]
    calls = [c.kwargs for c in runtime.football_engine.predict_fixture.call_args_list]
    assert [c["fixture"] for c in calls] == [10, 20, 30]
    assert calls[0]["home_missing_att"] == 0.22
    assert calls[1]["away_missing_att"] == 0.0
    assert calls[1]["away_rest_hours"] == 72
    assert calls[2]["home_rest_hours"] == 96
    assert calls[2]["home_missing_att"] == pytest.approx(0.22 * 0.78)
    assert calls[2]["home_missing_def"] == pytest.approx(0.25 * 0.78)
    targets = {
        (call.kwargs["match_pred"].fixture, t.code): t.avail_prob
        for call in runtime.player_engine.simulate_fixture.call_args_list
        for t in call.kwargs["home_roster"] + call.kwargs["away_roster"]
    }
    assert targets == {key: options.get(key, 0.0 if key[1] == 12 else 1.0) for key in players}
    assert players[20, 12].prob_appears_if_fit > 0
    assert players[10, 12].prob_appears_if_fit == players[30, 12].prob_appears_if_fit == 0
    assert not any(code >= 40 for _, code in players)
    assert inputs["roster_players"] == original
    assert runtime.comp_kickoffs_by_club == {}


@pytest.mark.parametrize("paired", [False, True])
def test_opt_in_evidence_keeps_control_predictions_and_separates_legs(inputs, paired):
    baseline = predict_horizon_v3(**inputs, paired_trials=paired)
    calls = inputs["runtime"].player_engine.simulate_fixture.call_args_list
    assert all("minute_evidence" not in c.kwargs for c in calls)
    evidence = {}
    result = predict_horizon_v3(
        **inputs, paired_trials=paired, fixture_availability={}, minute_evidence=evidence
    )
    assert result == baseline
    assert len({id(c.kwargs["minute_evidence"]) for c in calls[-3:]}) == 3
    assert evidence.keys() == result[1].keys()
    assert evidence[10, 12].available_trials == evidence[20, 12].available_trials == 0
    assert evidence[10, 11].available_trials == inputs["draws"]
    updated = {}
    predict_horizon_v3(**inputs, fixture_availability={(20, 12): 1.0}, minute_evidence=updated)
    assert updated[20, 12].available_trials == inputs["draws"]
    assert updated[10, 12].available_trials == updated[30, 12].available_trials == 0


@pytest.mark.parametrize(
    "invalid",
    [{(10, 12): v} for v in (float("nan"), float("inf"), -0.1, 1.1, None, True, "1")]
    + [
        {(10, 32): 1},
        {(10, 41): 1},
        {(10, 99): 1},
        {(99, 12): 1},
        {(10.0, 12): 1},
        {(10, 12.0): 1},
        {12: 1},
    ],
)
def test_invalid_probability_or_wrong_fixture_player_abstains_before_simulation(inputs, invalid):
    with pytest.raises(ValueError, match="availability"):
        predict_horizon_v3(**inputs, fixture_availability=invalid)
    inputs["runtime"].football_engine.predict_fixture.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [
        {"use_sdp_football_v3": False},
        {"coherent_exposure": True},
        {"research_ratios": dict.fromkeys((10, 20, 30), (1.0, 1.0))},
        {"minute_evidence": {(10, 11): None}},
        {"team_map": {1: 91, 2: 91, 3: 93, 4: 94}},
        {"gw_from": True},
        {"gw_from": 0},
    ],
)
def test_availability_requires_separate_primary_run(inputs, change):
    inputs.update(change)
    with pytest.raises(ValueError, match=r"primary|isolate|evidence|team|schedule"):
        predict_horizon_v3(**inputs, fixture_availability={})


def test_blank_horizon_has_no_fixture_evidence(inputs):
    inputs["schedule"] = inputs["schedule"].head(0)
    evidence = {}
    result = predict_horizon_v3(**inputs, minute_evidence=evidence, fixture_availability={})
    assert result == ({}, {}, {})
    assert evidence == {}
    inputs["runtime"].player_engine.simulate_fixture.assert_not_called()


@pytest.mark.parametrize(
    "defect",
    ["duplicate", "team", "missing", "base", "partial", "side", "gw", "season", "opponent"],
)
def test_reject_ambiguous_roster_or_schedule(inputs, defect):
    roster = inputs["roster_players"]
    rows = inputs["schedule"].to_dicts()
    if defect == "duplicate":
        roster.append(roster[0])
    elif defect == "team":
        roster[0]["team_code"] = 92
    elif defect == "missing":
        del roster[0]["code"]
    elif defect == "base":
        roster[0]["avail_mult"] = float("nan")
    elif defect == "partial":
        rows.pop()
    elif defect == "side":
        rows.append(rows[1])
    elif defect == "gw":
        rows[0]["gw"] = 16
    elif defect == "season":
        rows[0]["season"] = "2025-26"
    else:
        rows[0]["opponent_team_id"] = 4
    inputs["schedule"] = pl.DataFrame(rows)
    with pytest.raises(ValueError, match=r"roster|schedule"):
        predict_horizon_v3(**inputs, minute_evidence={})
    inputs["runtime"].football_engine.predict_fixture.assert_not_called()


def test_partial_evidence_is_never_committed(inputs):
    calls = inputs["runtime"].player_engine.simulate_fixture
    engine = PlayerEngineV3()

    def lose_second(**kwargs):
        predictions = engine.simulate_fixture(**kwargs)
        if kwargs["match_pred"].fixture == 20:
            kwargs["minute_evidence"].pop(12)
        return predictions

    calls.side_effect = lose_second
    evidence = {}
    with pytest.raises(ValueError, match="coverage"):
        predict_horizon_v3(**inputs, minute_evidence=evidence)
    assert evidence == {}
