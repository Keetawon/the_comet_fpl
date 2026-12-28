"""Cutoff-known role counts and paired lineup evidence in the joint V3.1 simulator."""

from dataclasses import replace
from types import SimpleNamespace

import polars as pl
import pytest

from fpl.models.football_engine_v3 import FootballEngineV3
from fpl.models.player_engine_v3 import PlayerEngineV3, PlayerHistoryObs, RosterPlayerTarget
from fpl.models.v3_production_adapter import predict_horizon_v3
from tests.test_v31_fixture_rosters import SEASON, _game
from tests.test_v31_minute_evidence import _MATCH


def _eleven(fixture, defenders=4, forwards=1):
    positions = (
        ["GK"] + ["DEF"] * defenders + ["MID"] * (10 - defenders - forwards) + ["FWD"] * forwards
    )
    return [
        PlayerHistoryObs(
            season=SEASON,
            season_idx=5,
            gw=fixture,
            fixture=fixture,
            kickoff_ts=float(fixture),
            code=100 + i,
            position=position,
            team_code=1,
            opponent_code=2,
            was_home=True,
            minutes=75,
            starts=1,
            goals=0,
            est_pen_goals=0,
            pen_attempts=0,
            assists=0,
            clean_sheets=0,
            goals_conceded=0,
            saves=0,
            penalties_saved=0,
            penalties_missed=0,
            own_goals=0,
            yellow_cards=0,
            red_cards=0,
            bps=0,
            bonus=0,
            npxg=None,
            xa=None,
            threat=None,
            creativity=None,
            influence=None,
            cbi=None,
            tackles=None,
            recoveries=None,
            value=None,
        )
        for i, position in enumerate(positions)
    ]


def _engine(rows):
    engine = PlayerEngineV3()
    engine.fit(rows, target_season=SEASON, target_season_idx=5, cutoff_ts=10.0)
    return engine


def test_last_five_complete_xis_use_observed_fpl_roles_including_no_forward():
    recent = _eleven(9, forwards=0)
    recent.append(replace(recent[0], code=133, starts=0, minutes=15))
    rows = (
        _eleven(10)
        + _eleven(11)
        + recent
        + _eleven(8)[:-1]
        + [replace(r, season="2025-26") for r in _eleven(7)]
        + _eleven(6, 3, 2)
        + _eleven(5, 5, 1)
        + _eleven(4)
        + _eleven(3)
        + _eleven(2, 3, 3)
    )
    engine = _engine(rows[::-1])
    assert engine.recent_lineup_shapes(1) == (
        (4, 6, 0),
        (3, 5, 2),
        (5, 4, 1),
        (4, 5, 1),
        (4, 5, 1),
    )
    assert engine.recent_lineup_shapes(2) == ()


@pytest.mark.parametrize(
    "defect",
    [
        {"starts_observed": False},
        {"code": 101},
        {"team_code": 3},
        {"gw": 2},
        {"kickoff_ts": 5.0},
        {"opponent_code": 8},
        {"was_home": False},
        {"starts": 2},
        {"position": "DEF"},
    ],
)
def test_inferred_or_conflicting_starts_are_excluded(defect):
    rows = _eleven(1)
    rows[0] = replace(rows[0], **defect)
    assert _engine(rows).recent_lineup_shapes(1) == ()


def _squad(club):
    positions = ["GK"] * 2 + ["DEF"] * 6 + ["MID"] * 7 + ["FWD"] * 3
    return [
        RosterPlayerTarget(club * 100 + i, pos, pos, club, 60, 0.45 if i == 4 else 1.0)
        for i, pos in enumerate(positions)
    ]


def _horizon(*, history=None, **options):
    runtime = SimpleNamespace(
        player_engine=_engine(_eleven(1) if history is None else history),
        football_engine=FootballEngineV3(),
        player_obs_by_code={},
        promoted_codes=frozenset(),
        comp_kickoffs_by_club={},
        comp_player_rows={},
        live_setpieces={},
        prior_setpieces={},
    )
    roster = [
        {
            "code": p.code,
            "team_code": p.team_code,
            "team_id": p.team_code,
            "web_name": p.web_name,
            "position": p.position,
            "now_cost": p.cost_tenths,
            "avail_mult": p.avail_prob,
        }
        for p in _squad(1) + _squad(2)
    ]
    params = {
        "season": SEASON,
        "gw_from": 16,
        "schedule": pl.DataFrame(_game(10, 16, 0, 1, 2)),
        "team_map": {1: 1, 2: 2},
        "roster_players": roster,
        "use_sdp_football_v3": True,
        "incumbent_team_scored": {},
        "base_seed": 12,
        "draws": 120,
        "max_points": 34,
        "paired_trials": True,
        "coherent_exposure": True,
        "paired_lineups": True,
    }
    return predict_horizon_v3(runtime, **(params | options))


def test_fixture_override_preserves_opponent_and_reconciles_both_lineups():
    absent, present = {}, {}
    control = _horizon(minute_evidence=absent, fixture_availability={(10, 102): 0.0})
    challenger = _horizon(minute_evidence=present)
    assert challenger == _horizon()
    assert control[0] == challenger[0]
    assert absent[10, 102].available_trials == 0
    assert present[10, 102].starts > 0
    assert {k: v for k, v in present.items() if k[1] >= 200} == {
        k: v for k, v in absent.items() if k[1] >= 200
    }
    assert 0 < present[10, 204].available_trials < 120
    for variant, evidence in ((control, absent), (challenger, present)):
        for club in (1, 2):
            counts = [v for (_, code), v in evidence.items() if code // 100 == club]
            assert sum(v.total_minutes for v in counts) == 990 * 120
            assert sum(v.starts for v in counts) == 11 * 120
            assert 0 < sum(v.sub_appearances for v in counts) <= 5 * 120
            assert sum(v.sub_minutes for v in counts) == sum(
                90 * v.starts - v.starter_minutes for v in counts
            )
            diagnostics = variant[2][10]["lineups"][str(club)]
            assert diagnostics["fallback_draws"] == (0 if club == 1 else 120)
            assert diagnostics["relaxed_draws"] >= 0
            assert diagnostics["flex_draws"] >= 0
            assert diagnostics["cross_role_subs"] >= 0


@pytest.mark.parametrize(
    "override",
    [
        {"coherent_exposure": False},
        {"paired_trials": False},
        {"research_ratios": {10: (1.0, 1.0)}},
        {"use_sdp_football_v3": False},
    ],
)
def test_isolate_the_lineup_experiment(override):
    with pytest.raises(ValueError, match=r"paired|primary|isolate"):
        _horizon(**override)


def test_simulator_requires_paired_coherent_lineups():
    with pytest.raises(ValueError, match="paired"):
        PlayerEngineV3().simulate_fixture(
            match_pred=_MATCH,
            home_roster=_squad(1),
            away_roster=_squad(2),
            seed=1,
            paired_lineups=True,
        )


@pytest.mark.parametrize("defect", ["duplicate", "gap", "keeper", "absent", "excess"])
def test_bad_lineup_draw_cannot_publish_partial_minutes(monkeypatch, defect):
    from fpl.models.v31_lineup import ClubLineup

    def sample(self, available, rng):
        active = [(i, 0, 90) for i in [0, 2, 3, 4, 5, 8, 9, 10, 11, 12, 15]]
        if defect == "duplicate":
            active[-1] = active[0]
        if defect == "gap":
            active[1] = (2, 0, 73)
            active.append((6, 74, 16))
        if defect == "keeper":
            active[0] = (6, 0, 90)
        if defect == "absent" and False in available:
            active[1] = (available.index(False), 0, 90)
        if defect == "excess":
            for k, sub in enumerate([1, 6, 7, 13, 14, 16]):
                active[k] = (active[k][0], 0, 52)
                active.append((sub, 52, 38))
        return active

    monkeypatch.setattr(ClubLineup, "sample", sample)
    evidence = {}
    with pytest.raises(ValueError, match="lineup"):
        _horizon(minute_evidence=evidence, fixture_availability={(10, 102): 0.0})
    assert evidence == {}


def _with_cameos(fixture, *lengths):
    starters = _eleven(fixture)
    return starters + [
        replace(starters[1], code=130 + i, starts=0, minutes=minutes)
        for i, minutes in enumerate(lengths)
    ]


def test_cameos_use_same_five_observed_sides_and_explicit_nonstarting_outfield_only():
    latest = _with_cameos(9, 30, 1, 30, 31, 0)
    latest[2] = replace(latest[2], minutes=15)
    latest.append(replace(latest[0], code=180, starts=0, minutes=10))
    inferred = _with_cameos(8, 19)
    inferred[-1] = replace(inferred[-1], starts_observed=False)
    rows = (
        _with_cameos(10, 27)
        + latest
        + inferred
        + _with_cameos(7, 13)[1:]
        + [replace(r, season="2025-26") for r in _with_cameos(6, 11)]
        + _with_cameos(5, 3)
        + _eleven(4)
        + _eleven(3)
        + _with_cameos(2, 7)
        + _with_cameos(1, 6)
    )
    for history in (rows, rows[::-1]):
        engine = _engine(history)
        assert engine.recent_cameo_lengths(1) == (30, 1, 30, 3, 7)
        assert engine.recent_cameo_lengths(2) == ()


def test_cameo_timing_requires_paired_lineups():
    with pytest.raises(ValueError, match="paired"):
        _horizon(paired_lineups=False, cameo_timing=True)
    with pytest.raises(ValueError, match="paired"):
        PlayerEngineV3().simulate_fixture(
            match_pred=_MATCH,
            home_roster=_squad(1),
            away_roster=_squad(2),
            seed=1,
            cameo_timing=True,
        )


def test_cameo_timing_changes_only_exposure_and_reports_actual_short_subs():
    history = _with_cameos(1, 3)
    original, timed = {}, {}
    control = _horizon(history=history, minute_evidence=original)
    assert control == _horizon(history=history, cameo_timing=False)
    result = _horizon(history=history, minute_evidence=timed, cameo_timing=True)
    assert control[0] == result[0]
    assert control[1] != result[1]
    for key, before in original.items():
        after = timed[key]
        assert before.available_trials == after.available_trials
        assert before.starts == after.starts
        assert before.sub_appearances == after.sub_appearances
        assert before.sixty_plus == after.sixty_plus
        if key[1] >= 200:
            assert before == after
    diagnostics = result[2][10]["lineups"]
    assert diagnostics["1"]["timed_subs"] > 0
    assert diagnostics["1"]["short_subs"] == diagnostics["1"]["timed_subs"]
    assert diagnostics["2"]["timed_subs"] == diagnostics["2"]["short_subs"] == 0
    assert sum(v.total_minutes for v in timed.values()) == 2 * 990 * 120
    assert (
        sum(original[k].sub_minutes - v.sub_minutes for k, v in timed.items())
        == (16 - 3) * diagnostics["1"]["timed_subs"]
    )
    for team, stats in control[2][10]["lineups"].items():
        assert diagnostics[team].keys() - stats.keys() == {"timed_subs", "short_subs"}
        assert all(diagnostics[team][key] == value for key, value in stats.items())


def test_no_cameos_retains_lineup_points_and_minutes():
    original, timed = {}, {}
    control = _horizon(minute_evidence=original)
    result = _horizon(minute_evidence=timed, cameo_timing=True)
    assert control[:2] == result[:2]
    assert original == timed


@pytest.mark.parametrize(("paired", "timed"), [(False, False), (False, True), (True, False)])
def test_single_forward_requires_the_timed_lineup_control(paired, timed):
    with pytest.raises(ValueError, match="single forward"):
        _horizon(paired_lineups=paired, cameo_timing=timed, single_forward=True)
    with pytest.raises(ValueError, match="single forward"):
        PlayerEngineV3().simulate_fixture(
            match_pred=_MATCH,
            home_roster=_squad(1),
            away_roster=_squad(2),
            seed=1,
            paired_trials=True,
            coherent_exposure=True,
            paired_lineups=paired,
            cameo_timing=timed,
            single_forward=True,
        )


def test_single_forward_keeps_teams_and_opponent_minutes_paired():
    # The availability overrides leave exactly one eligible home forward.
    options = {
        "history": _with_cameos(1, 4, 9) + _eleven(2, forwards=0),
        "fixture_availability": {(10, 116): 0.0, (10, 117): 0.0},
        "cameo_timing": True,
    }
    old, new = {}, {}
    control = _horizon(**options, minute_evidence=old)
    assert control == _horizon(**options, single_forward=False)
    candidate = _horizon(**options, minute_evidence=new, single_forward=True)
    assert candidate[0] == control[0]
    assert old.keys() == new.keys()
    for key, obs in new.items():
        assert old[key].available_trials == obs.available_trials
        if key[1] >= 200:
            assert old[key] == obs
    assert sum(obs.total_minutes for obs in new.values()) == 2 * 990 * 120
    assert new[10, 115].starts > old[10, 115].starts
    stats = candidate[2][10]["lineups"]
    counters = {
        "mixed_draws",
        "switchable_draws",
        "forced_start_draws",
        "forced_bench_draws",
        "clipped_draws",
        "restored_draws",
        "mixed_starts",
    }
    sums = {"pooled_start_sum", "feasible_start_sum"}
    for club, side in stats.items():
        assert side.keys() - control[2][10]["lineups"][club].keys() == counters | sums
        assert all(type(side[k]) is int for k in counters)
    assert all(stats["2"][k] == 0 for k in counters | sums)
    home = stats["1"]
    assert home["mixed_draws"] == home["switchable_draws"] == 120
    assert home["mixed_starts"] == new[10, 115].starts
    assert home["restored_draws"] == new[10, 115].starts - old[10, 115].starts
    assert 0 < home["pooled_start_sum"] == home["feasible_start_sum"] < 120


def test_single_forward_leaves_multiple_eligible_forwards_untouched():
    history = _with_cameos(1, 8) + _eleven(2, forwards=0)
    old, new = {}, {}
    control = _horizon(history=history, cameo_timing=True, minute_evidence=old)
    candidate = _horizon(
        history=history, cameo_timing=True, single_forward=True, minute_evidence=new
    )
    assert candidate[:2] == control[:2]
    assert new == old
    for club, original in control[2][10]["lineups"].items():
        assert all(candidate[2][10]["lineups"][club][k] == v for k, v in original.items())


def test_forward_subs_requires_single_forward():
    with pytest.raises(ValueError, match="forward subs"):
        _horizon(cameo_timing=True, forward_subs=True)
    with pytest.raises(ValueError, match="forward subs"):
        PlayerEngineV3().simulate_fixture(
            match_pred=_MATCH,
            home_roster=_squad(1),
            away_roster=_squad(2),
            seed=1,
            paired_trials=True,
            coherent_exposure=True,
            paired_lineups=True,
            cameo_timing=True,
            forward_subs=True,
        )


def test_forward_subs_retains_starts_and_reports_bench_changes():
    options = {
        "history": _with_cameos(1, 4, 9) + _eleven(2, forwards=0),
        "fixture_availability": {(10, 116): 0.0, (10, 117): 0.0},
        "cameo_timing": True,
        "single_forward": True,
    }
    old, new = {}, {}
    control = _horizon(**options, minute_evidence=old)
    assert control == _horizon(**options, forward_subs=False)
    candidate = _horizon(**options, minute_evidence=new, forward_subs=True)
    assert candidate[0] == control[0]
    for key, obs in new.items():
        assert old[key].starts == obs.starts
        if key[1] >= 200:
            assert old[key] == obs
    stats = candidate[2][10]["lineups"]
    for club, side in stats.items():
        assert side.keys() - control[2][10]["lineups"][club].keys() == {"forward_subs_used"}
    assert stats["2"]["forward_subs_used"] == 0
    assert 0 < stats["1"]["forward_subs_used"] <= new[10, 115].sub_appearances
