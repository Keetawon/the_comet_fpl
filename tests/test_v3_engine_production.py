"""Tests for Comet V3 Full Engine (FootballEngineV3 + PlayerEngineV3 + config validation)."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from fpl.config import config_dir
from fpl.models.football_engine_v3 import (
    FootballEngineV3,
    HistoricalMatchSide,
    V3Hyperparameters,
    dixon_coles_nb_grid,
)
from fpl.models.player_engine_v3 import (
    PlayerEngineV3,
    PlayerHistoryObs,
    PlayerV3Hyperparameters,
    RosterPlayerTarget,
)
from fpl.models.v3_production_adapter import load_v3_engine_config


def test_v3_production_config_loads_and_validates() -> None:
    old_hash = "4aac542e88f353fddc4aff89bee4b82dde59bfd9afd943a88884f87162893f5e"
    legacy, legacy_sha = load_v3_engine_config(config_dir(), expected_sha256=old_hash)
    assert legacy.name == "comet_v3_full_engine"
    assert legacy.version == 1 and legacy_sha == old_hash
    assert legacy.player_hyperparameters.gk_bps_residual == "legacy_v1"
    active, active_sha = load_v3_engine_config(config_dir())
    assert active.name == legacy.name
    assert active.version == 2 and len(active_sha) == 64 and active_sha != legacy_sha
    assert active.player_hyperparameters.gk_bps_residual == "saves_only_v2"
    assert load_v3_engine_config(config_dir(), expected_sha256=active_sha) == (active, active_sha)
    assert legacy.model_dump() == {
        **active.model_dump(),
        "version": 1,
        "player_hyperparameters": {
            **active.player_hyperparameters.model_dump(),
            "gk_bps_residual": "legacy_v1",
        },
    }


def test_v3_replay_rejects_unknown_config_hash() -> None:
    with pytest.raises(ValueError, match="unknown V3 engine config SHA-256"):
        load_v3_engine_config(config_dir(), expected_sha256="0" * 64)


def test_keeper_residual_keeps_recoveries_cbi_and_tackles() -> None:
    kickoff = 1_760_000_000.0
    keeper = PlayerHistoryObs(
        season="2026-27",
        season_idx=5,
        gw=4,
        fixture=41,
        kickoff_ts=kickoff,
        code=100,
        position="GK",
        team_code=1,
        opponent_code=2,
        was_home=True,
        minutes=90,
        starts=1,
        goals=0,
        est_pen_goals=0,
        pen_attempts=0,
        assists=0,
        clean_sheets=1,
        goals_conceded=0,
        saves=4,
        penalties_saved=0,
        penalties_missed=0,
        own_goals=0,
        yellow_cards=0,
        red_cards=0,
        bps=48,
        bonus=3,
        npxg=0.0,
        xa=0.0,
        threat=0.0,
        creativity=0.0,
        influence=10.0,
        cbi=6,
        tackles=2,
        recoveries=30,
        value=55,
    )
    defender = replace(keeper, code=101, position="DEF", saves=0)
    roster = [
        RosterPlayerTarget(row.code, row.position, row.position, row.team_code, 55)
        for row in (keeper, defender)
    ]
    old = PlayerEngineV3(PlayerV3Hyperparameters())
    new = PlayerEngineV3(PlayerV3Hyperparameters(gk_bps_residual="saves_only_v2"))
    for engine in (old, new):
        engine.fit(
            [keeper, defender],
            target_season="2026-27",
            target_season_idx=5,
            cutoff_ts=kickoff + 86_400,
        )
    legacy_gk, legacy_def = old._prepare_club_roster(roster)
    fixed_gk, fixed_def = new._prepare_club_roster(roster)
    weight = 0.5 ** (1 / 95.0)
    saves_only = keeper.bps - (6 + 12) - 1.90 * keeper.saves
    dropped_actions = 2 + 1.12 * 2 + 1.70 * 10
    assert fixed_gk.bps_base_90 == pytest.approx(weight * saves_only / (weight + 5.0))
    assert legacy_gk.bps_base_90 == pytest.approx(
        weight * (saves_only - dropped_actions) / (weight + 5.0)
    )
    assert fixed_gk.bps_base_90 > legacy_gk.bps_base_90
    assert fixed_gk == replace(legacy_gk, bps_base_90=fixed_gk.bps_base_90)
    assert fixed_def == legacy_def


def test_football_and_player_engine_v3_conservation_and_overlay() -> None:
    sides = [
        HistoricalMatchSide(
            season="2025-26",
            season_idx=4,
            gw=1,
            fixture=1,
            kickoff_ts=1_750_000_000.0,
            team_code=1,
            opponent_code=2,
            was_home=True,
            goals=2,
            goals_against=0,
            team_xg=2.1,
            pen_goals=1,
            pen_attempts=1,
            opp_pen_attempts=0,
            red_cards=0,
            opp_red_cards=0,
            box_touches=30,
            sot=6,
            rest_hours=140.0,
            opp_rest_hours=140.0,
            missing_att=0.0,
            missing_def=0.0,
            opp_missing_att=0.0,
            opp_missing_def=0.0,
            is_promoted=False,
            opp_is_promoted=False,
        ),
        HistoricalMatchSide(
            season="2025-26",
            season_idx=4,
            gw=1,
            fixture=1,
            kickoff_ts=1_750_000_000.0,
            team_code=2,
            opponent_code=1,
            was_home=False,
            goals=0,
            goals_against=2,
            team_xg=0.6,
            pen_goals=0,
            pen_attempts=0,
            opp_pen_attempts=1,
            red_cards=0,
            opp_red_cards=0,
            box_touches=14,
            sot=2,
            rest_hours=140.0,
            opp_rest_hours=140.0,
            missing_att=0.0,
            missing_def=0.0,
            opp_missing_att=0.0,
            opp_missing_def=0.0,
            is_promoted=False,
            opp_is_promoted=False,
        ),
    ]
    fb = FootballEngineV3(V3Hyperparameters())
    fb.fit(
        sides, target_season_idx=5, cutoff_ts=1_760_000_000.0, promoted_codes_in_target=frozenset()
    )
    mp = fb.predict_fixture(season="2026-27", gw=15, fixture=141, home_code=1, away_code=2)
    assert math.isclose(sum(mp.home_pmf), 1.0, abs_tol=1e-9)
    assert math.isclose(sum(mp.away_pmf), 1.0, abs_tol=1e-9)
    grid = dixon_coles_nb_grid(1.6, 1.1, r=14.0, rho=-0.09)
    assert math.isclose(sum(sum(r) for r in grid), 1.0, abs_tol=1e-9)

    pe = PlayerEngineV3(PlayerV3Hyperparameters())
    obs = [
        PlayerHistoryObs(
            season="2026-27",
            season_idx=5,
            gw=1,
            fixture=1,
            kickoff_ts=1_755_000_000.0,
            code=1001,
            position="FWD",
            team_code=1,
            opponent_code=2,
            was_home=True,
            minutes=90,
            starts=1,
            goals=2,
            est_pen_goals=1,
            pen_attempts=1,
            assists=0,
            clean_sheets=1,
            goals_conceded=0,
            saves=0,
            penalties_saved=0,
            penalties_missed=0,
            own_goals=0,
            yellow_cards=0,
            red_cards=0,
            bps=42,
            bonus=3,
            npxg=0.95,
            xa=0.15,
            threat=48.0,
            creativity=18.0,
            influence=50.0,
            cbi=1,
            tackles=1,
            recoveries=3,
            value=120,
        )
    ]
    pe.fit(obs, target_season="2026-27", target_season_idx=5, cutoff_ts=1_760_000_000.0)

    def mk_roster(tc: int, base_code: int) -> list[RosterPlayerTarget]:
        r = [
            RosterPlayerTarget(
                code=base_code,
                web_name="GK1",
                position="GK",
                team_code=tc,
                cost_tenths=55,
                avail_prob=1.0,
            )
        ]
        for i in range(1, 5):
            r.append(
                RosterPlayerTarget(
                    code=base_code + i,
                    web_name=f"DEF{i}",
                    position="DEF",
                    team_code=tc,
                    cost_tenths=50,
                    avail_prob=1.0,
                )
            )
        for i in range(5, 9):
            r.append(
                RosterPlayerTarget(
                    code=base_code + i,
                    web_name=f"MID{i}",
                    position="MID",
                    team_code=tc,
                    cost_tenths=65,
                    avail_prob=0.5 if i == 8 else 1.0,
                )
            )
        r.append(
            RosterPlayerTarget(
                code=1001 if tc == 1 else base_code + 9,
                web_name="FWD1",
                position="FWD",
                team_code=tc,
                cost_tenths=120 if tc == 1 else 75,
                avail_prob=1.0,
                live_pen_order=1,
            )
        )
        r.append(
            RosterPlayerTarget(
                code=base_code + 10,
                web_name="FWD_OUT",
                position="FWD",
                team_code=tc,
                cost_tenths=70,
                avail_prob=0.0,
            )
        )
        return r

    preds = pe.simulate_fixture(
        match_pred=mp,
        home_roster=mk_roster(1, 100),
        away_roster=mk_roster(2, 200),
        seed=42,
        draws=400,
        max_points=33,
    )
    assert preds[110].expected_points == 0.0
    assert preds[110].distribution[0] == 1.0
    assert preds[1001].expected_points > 4.0
    for pr in preds.values():
        assert math.isclose(sum(pr.distribution), 1.0, abs_tol=1e-9)
        assert pr.ga_prob_zero + pr.ga_prob_one <= 1.0 + 1e-9
        assert pr.ga_prob_zero >= 1.0 - pr.prob_appears_if_fit - 1e-9
