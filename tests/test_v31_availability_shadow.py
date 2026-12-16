import math

import pytest

from fpl.jobs.v31_availability_shadow import _check_pair, _leg, _week
from fpl.models.player_engine_v3 import MinuteEvidence, PlayerPredictionV3


def _fixture(available=0.5):
    evidence = MinuteEvidence(20, 10, 6, 2, 5, 430, 390, 40)
    pred = PlayerPredictionV3(
        100, "Player", "DEF", 90, 2.0, 0.1, (0.5, 0.0, 0.0, 0.0, 0.5), 1.0, 0.0, 0.8
    )
    if not available:
        evidence = MinuteEvidence(20, 0, 0, 0, 0, 0, 0, 0)
        pred = PlayerPredictionV3(
            100, "Player", "DEF", 90, 0.0, 0.0, (1.0, 0.0, 0.0, 0.0, 0.0), 1.0, 0.0, 0.0
        )
    return _leg(pred, evidence, available)


def test_minutes_events_and_points_condition_once():
    row = _fixture()
    assert row["conditional"]["xp"] == 2.0
    assert row["conditional"]["p_start"] == 0.6
    assert row["conditional"]["p_sub"] == 0.2
    assert row["conditional"]["p60"] == 0.5
    assert row["conditional"]["minutes"] == 43
    assert row["decision"]["xp"] == 1
    assert row["decision"]["minutes"] == 21.5
    assert row["decision"]["p60"] == 0.25
    assert row["decision"]["p_play"] == 0.4
    assert row["decision"]["pmf"] == (0.75, 0.0, 0.0, 0.0, 0.25)
    assert row["counts"]["available_trials"] == 10
    # Use known probability rather than treating the simulated trial fraction as truth.
    assert _fixture(0.75)["decision"]["xp"] == 1.5


def test_blank_zero_trial_and_double_gameweeks():
    unavailable = _fixture(0)
    assert unavailable["conditional"] is None
    assert unavailable["decision"]["xp"] == 0
    blank = _week([])
    assert blank["pmf"] == (1.0,)
    assert blank["minutes"] == blank["xp"] == blank["p_play"] == 0
    played = _fixture()
    week = _week([unavailable, played])
    assert week["xp"] == 1.0
    assert week["p_play"] == pytest.approx(0.4)
    assert week["minutes"] == 21.5
    assert week["pmf"][4] == 0.25
    double = _week([played, played])
    assert double["xp"] == 2.0
    assert double["p_play"] == pytest.approx(1 - 0.6**2)
    assert double["p60"] == pytest.approx(1 - 0.75**2)
    assert double["pmf"][8] == 0.0625
    assert math.fsum(double["pmf"]) == 1.0


def test_missing_trials_or_incoherent_counts_block_decisions():
    p = PlayerPredictionV3(1, "Test", "GK", 1, 0.0, 0.0, (1.0,), 1.0, 0.0, 0.0)
    for e in [
        MinuteEvidence(10, 0, 0, 0, 0, 0, 0, 0),
        MinuteEvidence(10, 8, 9, 0, 0, 90, 90, 0),
        MinuteEvidence(10, 8, 0, 0, 0, 0, 1, 0),
        MinuteEvidence(10, 8, 0, 0, 0, 1, 1, 0),
    ]:
        with pytest.raises(ValueError, match=r"trial|minute"):
            _leg(p, e, 0.5)


def test_untouched_legs_cannot_drift_into_candidate():
    control = _fixture()
    _check_pair(control, control, changed=False)
    _check_pair(control, _fixture(0.75), changed=True)
    with pytest.raises(ValueError, match="unchanged"):
        _check_pair(control, _fixture(0.75), changed=False)


def test_offline_path_keeps_first_double_leg_zero_and_reports_blank(monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace
    from unittest.mock import Mock

    from fpl.artifacts.prospective_points import artifact_bytes
    from fpl.jobs import v31_availability_shadow as job
    from fpl.validate.v3_evidence_input import read_evidence_forecast
    from tests.test_v3_fixture_availability import sample

    raw, bootstrap = sample()
    artifact = read_evidence_forecast(raw)
    # Drop the deliberately incomplete second player from the audit fixture.
    artifact = replace(
        artifact,
        manifest=artifact.manifest.model_copy(
            update={"roster_size": 1, "row_count": 2, "player_fixture_row_count": 2}
        ),
        rows=tuple(r for r in artifact.rows if r.code == 11),
        player_fixture_rows=tuple(r for r in artifact.player_fixture_rows if r.code == 11),
    )
    game = SimpleNamespace(event=1, team_h=5, team_a=6)
    inputs = Mock(
        bootstrap=bootstrap,
        targets={1: game, 2: game},
        teams={5: 105, 6: 106},
        names={105: "A", 106: "B"},
    )
    monkeypatch.setattr(job, "prepare", lambda *args, **kwargs: inputs)

    def simulate(*args, minute_evidence, draws, fixture_availability, **kw):
        teams = {
            (s.fixture, s.team_code): s.goals_for_distribution for s in artifact.team_fixture_rows
        }
        scores = {f: {"score_evidence": {"joint_grid": [[1.0]]}} for f in (1, 2)}
        players = {}
        for leg in artifact.player_fixture_rows:
            k = (leg.fixture, 11)
            n = draws if k in (fixture_availability or {}) else 0
            minute_evidence[k] = MinuteEvidence(draws, n, n, 0, n, 90 * n, 90 * n, 0)
            players[k] = PlayerPredictionV3(
                11,
                "Example",
                "MID",
                105,
                leg.expected_points,
                0,
                leg.distribution,
                1.0,
                0.0,
                float(n > 0),
            )
        return teams, players, scores

    monkeypatch.setattr(job, "predict_horizon_v3", simulate)
    data = job._replay(
        Mock(), artifact, forecast=artifact_bytes(artifact), evidence=None, what_if_code=11
    )
    assert data["teams"] == {"105": "A", "106": "B"}
    assert data["scenarios"] == {"if_fit_after_1": [(2, 11)]}
    assert data["legs"][0]["variants"]["if_fit_after_1"]["conditional"] is None
    assert data["legs"][1]["variants"]["if_fit_after_1"]["counts"]["starts"] == 1400
    assert data["weeks"][0]["variants"]["paired_v3"]["xp"] == 0
    assert data["weeks"][0]["variants"]["if_fit_after_1"]["xp"] == 0.4
    assert data["weeks"][1]["variants"]["if_fit_after_1"]["pmf"] == (1.0,)


def test_missing_leg_refuses_whole_availability_experiment(monkeypatch):
    from unittest.mock import Mock

    from fpl.jobs import v31_availability_shadow as job
    from fpl.validate.v3_evidence_input import read_evidence_forecast
    from tests.test_v3_fixture_availability import sample

    raw, bootstrap = sample()
    monkeypatch.setattr(job, "prepare", lambda *args, **kwargs: Mock(bootstrap=bootstrap))
    with pytest.raises(ValueError, match="require all player legs"):
        job._replay(
            Mock(), read_evidence_forecast(raw), forecast=raw, evidence=None, what_if_code=11
        )
