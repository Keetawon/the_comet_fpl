"""Synthetic evidence for the minutes actually sampled in each V3 fixture."""

from __future__ import annotations

import random
from dataclasses import FrozenInstanceError

import pytest

from fpl.models.football_engine_v3 import match_prediction_from_incumbent_pmfs
from fpl.models.player_engine_v3 import (
    MinuteEvidence,
    PlayerEngineV3,
    PlayerPredictionV3,
    RosterPlayerTarget,
)
from tests.test_v31_pitch_exposure import _FixedMinutes

_MATCH = match_prediction_from_incumbent_pmfs(
    season="2026-27",
    gw=1,
    fixture=1,
    home_code=1,
    away_code=2,
    home_pmf=(0.2, 0.5, 0.3),
    away_pmf=(0.3, 0.5, 0.2),
)


@pytest.mark.parametrize("exposure", [False, True])
def test_short_starts_sub_minutes_and_unavailable_player(
    monkeypatch: pytest.MonkeyPatch, exposure: bool
) -> None:
    monkeypatch.setattr(random.Random, "random", lambda self: 0.5)
    monkeypatch.setattr(random.Random, "gauss", lambda self, mu, sigma: mu)
    evidence: dict[int, MinuteEvidence] = {}
    _FixedMinutes().simulate_fixture(
        match_pred=_MATCH,
        home_roster=[
            RosterPlayerTarget(1, "Starter", "GK", 1, 55),
            RosterPlayerTarget(2, "Early exit", "MID", 1, 60),
            RosterPlayerTarget(3, "Ruled out", "DEF", 1, 50, 0.0),
        ],
        away_roster=[
            RosterPlayerTarget(4, "Long start", "DEF", 2, 60),
            RosterPlayerTarget(5, "Substitute", "FWD", 2, 70),
        ],
        seed=20,
        draws=2,
        coherent_exposure=exposure,
        minute_evidence=evidence,
    )
    assert evidence == {
        1: MinuteEvidence(2, 2, 2, 0, 0, 90, 90, 0),
        2: MinuteEvidence(2, 2, 2, 0, 0, 104, 104, 0),
        3: MinuteEvidence(2, 0, 0, 0, 0, 0, 0, 0),
        4: MinuteEvidence(2, 2, 2, 0, 2, 148, 148, 0),
        5: MinuteEvidence(2, 2, 0, 2, 0, 76, 0, 76),
    }
    with pytest.raises(FrozenInstanceError):
        evidence[1].draws = 1  # type: ignore[misc]


def test_zero_draws_has_no_appearance_evidence() -> None:
    evidence: dict[int, MinuteEvidence] = {}
    PlayerEngineV3().simulate_fixture(
        match_pred=_MATCH,
        home_roster=[RosterPlayerTarget(1, "Unused", "MID", 1, 50)],
        away_roster=[],
        seed=9,
        draws=0,
        minute_evidence=evidence,
    )
    assert evidence == {1: MinuteEvidence(0, 0, 0, 0, 0, 0, 0, 0)}


@pytest.mark.parametrize(("paired", "exposure"), [(False, False), (True, False), (True, True)])
def test_observation_does_not_change_rng_or_forecast(
    monkeypatch: pytest.MonkeyPatch, paired: bool, exposure: bool
) -> None:
    instances: list[random.Random] = []

    class TrackedRandom(random.Random):
        def __init__(self, seed: int):
            super().__init__(seed)
            instances.append(self)

    monkeypatch.setattr(random, "Random", TrackedRandom)

    def squad(club: int) -> list[RosterPlayerTarget]:
        positions = ["GK", "GK"] + 5 * ["DEF"] + 6 * ["MID"] + 3 * ["FWD"]
        return [
            RosterPlayerTarget(club * 100 + i, pos, pos, club, 55, 0.5 if i == 2 else 1.0)
            for i, pos in enumerate(positions)
        ]

    def simulate(
        sink: dict[int, MinuteEvidence] | None,
    ) -> tuple[dict[int, PlayerPredictionV3], list[object]]:
        instances.clear()
        result = PlayerEngineV3().simulate_fixture(
            match_pred=_MATCH,
            home_roster=squad(1),
            away_roster=squad(2),
            seed=341,
            draws=100,
            paired_trials=paired,
            coherent_exposure=exposure,
            minute_evidence=sink,
        )
        return result, [rng.getstate() for rng in instances]

    original, states = simulate(None)
    evidence: dict[int, MinuteEvidence] = {}
    observed, observed_states = simulate(evidence)
    assert states and states == observed_states
    assert original == observed
    assert evidence.keys() == observed.keys()
    for code, trial in evidence.items():
        assert trial.draws == 100
        if code in (102, 202):
            assert 0 < trial.available_trials < trial.draws
        else:
            assert trial.available_trials == trial.draws
        appearances = trial.starts + trial.sub_appearances
        assert trial.sixty_plus <= trial.starts <= appearances <= trial.available_trials
        assert trial.total_minutes == trial.starter_minutes + trial.sub_minutes
        assert 45 * trial.starts <= trial.starter_minutes <= 90 * trial.starts
        assert 5 * trial.sub_appearances <= trial.sub_minutes <= 44 * trial.sub_appearances
        assert appearances / trial.available_trials == pytest.approx(
            observed[code].prob_appears_if_fit
        )
