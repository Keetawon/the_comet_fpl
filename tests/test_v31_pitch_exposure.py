"""Offline V3.1 pitch exposure checks on synthetic fixtures and lineups."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import replace

import pytest

from fpl.models.football_engine_v3 import match_prediction_from_incumbent_pmfs
from fpl.models.player_engine_v3 import (
    PlayerEngineV3,
    PlayerPredictionV3,
    PreparedPlayerState,
    RosterPlayerTarget,
    _on_pitch,
)


class _FixedMinutes(PlayerEngineV3):
    """GK starts for 45, DEF for 74, MID for 52, FWD enters for the last 38."""

    def _prepare_club_roster(
        self, roster: Sequence[RosterPlayerTarget]
    ) -> list[PreparedPlayerState]:
        return [
            replace(
                state,
                raw_healthy_start=float(state.target.position != "FWD"),
                healthy_cap=1.0,
                p_60_if_start=float(state.target.position == "DEF"),
                mean_mins_if_start=74,
                p_sub_if_healthy_bench=float(state.target.position == "FWD"),
                mean_mins_if_sub=38,
                r_cbi_90=0.0,
                r_tkl_90=0.0,
                r_rec_90=0.0,
                r_saves_90=0.0,
                r_yc_90=0.0,
            )
            for state in super()._prepare_club_roster(roster)
        ]


def _one_draw(
    monkeypatch: pytest.MonkeyPatch,
    minute: int,
    *,
    home: tuple[str, ...],
    away: tuple[str, ...],
    score: tuple[int, int],
) -> dict[int, PlayerPredictionV3]:
    # Both goals in a two-goal test occur in the specified minute.
    monkeypatch.setattr(random.Random, "random", lambda self: (minute - 0.5) / 90)
    monkeypatch.setattr(random.Random, "gauss", lambda self, mu, sigma: mu)
    match = match_prediction_from_incumbent_pmfs(
        season="2026-27",
        gw=1,
        fixture=1,
        home_code=1,
        away_code=2,
        home_pmf=(*([0.0] * score[0]), 1.0),
        away_pmf=(*([0.0] * score[1]), 1.0),
    )
    return _FixedMinutes().simulate_fixture(
        match_pred=match,
        home_roster=[RosterPlayerTarget(10 + i, p, p, 1, 60) for i, p in enumerate(home)],
        away_roster=[RosterPlayerTarget(20 + i, p, p, 2, 60) for i, p in enumerate(away)],
        seed=313,
        draws=1,
        coherent_exposure=True,
    )


@pytest.mark.parametrize("change_after", [45, 52, 74])
def test_complementary_intervals_cover_each_minute_exactly_once(change_after: int) -> None:
    for minute in range(1, 91):
        starter = _on_pitch(0, change_after, minute)
        substitute = _on_pitch(change_after, 90 - change_after, minute)
        assert starter != substitute


@pytest.mark.parametrize(("minute", "scorer", "off_pitch"), [(52, 10, 11), (53, 11, 10)])
def test_scorer_changes_after_starter_leaves(
    monkeypatch: pytest.MonkeyPatch, minute: int, scorer: int, off_pitch: int
) -> None:
    draw = _one_draw(monkeypatch, minute, home=("MID", "FWD"), away=("DEF",), score=(1, 0))
    assert draw[10].prob_appears_if_fit == draw[11].prob_appears_if_fit == 1
    assert draw[scorer].ga_prob_one == 1
    assert draw[off_pitch].ga_prob_zero == 1


@pytest.mark.parametrize(("minute", "on_pitch"), [(45, True), (46, False)])
def test_starting_keeper_exposure_to_both_teams_goals(
    monkeypatch: pytest.MonkeyPatch, minute: int, on_pitch: bool
) -> None:
    draw = _one_draw(monkeypatch, minute, home=("GK",), away=("DEF",), score=(1, 2))
    # No off-pitch fallback credit, even if no other scorer was simulated.
    assert draw[10].ga_prob_one == int(on_pitch)
    assert draw[10].expected_points - draw[10].expected_bonus == (10 if on_pitch else 1)
    assert draw[20].expected_points - draw[20].expected_bonus == 14


@pytest.mark.parametrize(("minute", "base_points"), [(74, 1), (75, 6)])
def test_two_defenders_share_clean_sheet_and_goals_conceded_boundary(
    monkeypatch: pytest.MonkeyPatch, minute: int, base_points: int
) -> None:
    draw = _one_draw(monkeypatch, minute, home=("DEF", "DEF"), away=(), score=(0, 2))
    for player in draw.values():
        assert player.expected_points - player.expected_bonus == base_points


def test_legacy_seeded_results_are_unchanged() -> None:
    match = match_prediction_from_incumbent_pmfs(
        season="2026-27",
        gw=1,
        fixture=1,
        home_code=1,
        away_code=2,
        home_pmf=(0.2, 0.5, 0.3),
        away_pmf=(0.3, 0.5, 0.2),
    )

    def squad(club: int) -> list[RosterPlayerTarget]:
        positions = ["GK", "GK"] + 4 * ["DEF"] + 5 * ["MID"] + 3 * ["FWD"]
        return [
            RosterPlayerTarget(club * 100 + i, p, p, club, 65, 0.5 if i == 6 else 1.0)
            for i, p in enumerate(positions)
        ]

    engine = PlayerEngineV3()
    home, away = squad(1), squad(2)
    original = engine.simulate_fixture(
        match_pred=match, home_roster=home, away_roster=away, seed=231, draws=128
    )
    # Counts from the unchanged 99d1c84 simulator before the shadow mode was added.
    assert original[100].expected_points == 246 / 128
    assert original[106].expected_points == 3
    assert original[212].expected_points == 321 / 128

    # Even different goal counts and pressure must not change the next draw's
    # availability, starter, or substitute samples.
    def paired(score, exposure):
        return engine.simulate_fixture(
            match_pred=score,
            home_roster=home,
            away_roster=away,
            seed=231,
            draws=128,
            coherent_exposure=exposure,
            paired_trials=True,
        )

    control = paired(match, False)
    shifted = paired(
        replace(
            match,
            joint_grid=((0.0, 0.0, 1.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
            opp_pressure_home=1.5,
        ),
        False,
    )
    timing = paired(match, True)
    assert shifted != control
    for sample in (shifted, timing):
        assert all(sample[k].prob_appears_if_fit == control[k].prob_appears_if_fit for k in control)
    assert original == engine.simulate_fixture(
        match_pred=match,
        home_roster=home,
        away_roster=away,
        seed=231,
        draws=128,
        coherent_exposure=False,
    )
