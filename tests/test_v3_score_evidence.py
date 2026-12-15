"""Synthetic, cutoff-free checks of the opt-in Comet V3.1 evidence boundary."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock

import polars as pl
import pytest

from fpl.artifacts.prospective_points import (
    ContractIdentity,
    ForecastTeamFixtureRow,
    ProspectivePointsArtifact,
    artifact_bytes,
    read_artifact_bytes,
)
from fpl.artifacts.v3_score_evidence import read_score_evidence
from fpl.config import config_dir
from fpl.jobs import prospective_points_v1 as job
from fpl.models.football_engine_v3 import MatchPredictionV3
from fpl.models.player_components_production import load_event_config
from fpl.models.v3_production_adapter import predict_horizon_v3
from tests.test_prospective_points_artifact import HASH, _manifest

NOW = datetime(2026, 12, 15, tzinfo=UTC)
PROVENANCE = "football_environment.provenance"
GRID = tuple(
    tuple({(0, 1): 0.25, (1, 0): 0.625, (10, 10): 0.125}.get((i, j), 0.0) for j in range(11))
    for i in range(11)
)
MATCH = MatchPredictionV3(
    season="2026-27",
    gw=14,
    fixture=43,
    home_code=91,
    away_code=92,
    lambda_home=1.875,
    lambda_away=1.5,
    home_pmf=(0.25, 0.625) + (0.0,) * 8 + (0.125,),
    away_pmf=(0.625, 0.25) + (0.0,) * 8 + (0.125,),
    cs_home=0.625,
    cs_away=0.25,
    p_home_win=0.6250000000000001,
    p_draw=0.125,
    p_away_win=0.25,
    most_likely_score=(1, 0),
    most_likely_score_prob=0.625,
    joint_grid=GRID,
)


def _predict(runtime: Mock, **options: Any) -> Any:
    runtime.comp_kickoffs_by_club = {}
    runtime.promoted_codes = frozenset()
    return predict_horizon_v3(
        runtime,
        season="2026-27",
        gw_from=14,
        schedule=pl.DataFrame(
            {
                "gw": [14, 14],
                "fixture": [43, 43],
                "kickoff_time": [NOW, NOW],
                "was_home": [False, True],
                "team_id": [2, 1],
            }
        ),
        team_map={1: 91, 2: 92},
        roster_players=[],
        use_sdp_football_v3=options.pop("use_sdp_football_v3", True),
        incumbent_team_scored={(43, 91): MATCH.home_pmf, (43, 92): MATCH.away_pmf},
        base_seed=8,
        draws=50,
        max_points=33,
        **options,
    )


@pytest.fixture
def diagnostics() -> dict[str, Any]:
    runtime = Mock()
    runtime.football_engine.predict_fixture.return_value = MATCH
    runtime.player_engine.simulate_fixture.return_value = {302: Mock()}
    return json.loads(json.dumps(_predict(runtime, include_v3_score_evidence=True)[2][43]))


def _artifact(diagnostics: dict[str, Any]) -> ProspectivePointsArtifact:
    base = _manifest(4)
    event, digest = load_event_config(config_dir())
    params = (config_dir() / "goal_involvement_production.json").read_bytes().decode("utf-8")
    model = "comet_v3_full_engine"
    manifest = base.model_copy(
        update={
            "gw_from": 14,
            "gw_to": 15,
            "schema_version": 3,
            "roster_size": 0,
            "row_count": 0,
            "fixture_count": 1,
            "player_fixture_row_count": 0,
            "team_fixture_row_count": 2,
            "contracts": {
                **base.contracts,
                "player_components": ContractIdentity(name=model, version="1", sha256=HASH),
                "goal_involvement": ContractIdentity(
                    name=event.name, version=str(event.version), sha256=digest
                ),
            },
            "component_modes": {
                PROVENANCE: json.dumps(
                    {"football_engine_v3": {"config_sha256": HASH, "fixtures": {"43": diagnostics}}}
                ),
                "forecast_role": "primary",
                "football_environment.primary": "sdp_v2",
                "player_components.model": model,
                "goal_involvement.parameters": params,
                "goal_involvement.serving": event.serving,
            },
        }
    )
    sides = tuple(
        ForecastTeamFixtureRow(
            season=MATCH.season,
            fixture=43,
            gw=14,
            kickoff_time=NOW,
            team_id=i,
            team_code=90 + i,
            opponent_team_id=3 - i,
            was_home=i == 1,
            lambda_for=MATCH.lambda_home if i == 1 else MATCH.lambda_away,
            lambda_against=MATCH.lambda_away if i == 1 else MATCH.lambda_home,
            goals_for_distribution=MATCH.home_pmf if i == 1 else MATCH.away_pmf,
            probability_clean_sheet=MATCH.cs_home if i == 1 else MATCH.cs_away,
            stage_a_league_average_team=False,
        )
        for i in (1, 2)
    )
    return ProspectivePointsArtifact(manifest=manifest, rows=(), team_fixture_rows=sides)


def test_opt_in_preserves_simulation_and_exact_engine_evidence() -> None:
    runtime = Mock()
    runtime.football_engine.predict_fixture.return_value = MATCH
    runtime.player_engine.simulate_fixture.return_value = {302: Mock()}
    original = _predict(runtime)
    updated = _predict(runtime, include_v3_score_evidence=True)
    calls = runtime.player_engine.simulate_fixture.call_args_list
    assert len(calls) == 2 and calls[0] == calls[1]
    assert calls[1].kwargs["match_pred"] is MATCH
    assert original[:2] == updated[:2]
    assert "score_evidence" not in original[2][43]
    evidence = read_score_evidence(_artifact(updated[2][43]))[43]
    del updated[2][43]["score_evidence"]
    assert original == updated
    assert evidence.joint_grid == GRID
    assert (evidence.p_home_win, evidence.p_draw, evidence.p_away_win) == (
        MATCH.p_home_win,
        MATCH.p_draw,
        MATCH.p_away_win,
    )
    assert (evidence.version, evidence.engine, evidence.tail_from) == (
        "3.1",
        "football_engine_v3",
        10,
    )


def test_legacy_and_fallback() -> None:
    artifact = _artifact({})
    assert read_score_evidence(artifact) == {}
    artifact.manifest.component_modes.clear()
    assert read_score_evidence(artifact) == {}
    runtime = Mock()
    runtime.player_engine.simulate_fixture.return_value = {}
    assert _predict(runtime, use_sdp_football_v3=False)[2] == {}
    with pytest.raises(ValueError, match="primary"):
        _predict(runtime, use_sdp_football_v3=False, include_v3_score_evidence=True)
    with pytest.raises(ValueError, match="primary"):
        job.predict_prospective_points(
            Mock(),
            as_of=NOW,
            football_environment_primary="disabled",
            include_v3_score_evidence=True,
            player_components="v3",
        )


def test_mismatched_engine_identity() -> None:
    runtime = Mock()
    runtime.football_engine.predict_fixture.return_value = replace(MATCH, fixture=44)
    with pytest.raises(ValueError, match="identity"):
        _predict(runtime, include_v3_score_evidence=True)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("version", "3"),
        ("season", "2025-26"),
        ("engine", "incumbent"),
        ("fixture", 42),
        ("gw", 15),
        ("home_code", 92),
        ("away_code", "92"),
        ("tail_from", 9),
        ("p_home_win", 0.61),
        ("p_draw", 0.0),
        ("p_away_win", float("inf")),
        ("joint_grid", GRID[:-1]),
    ],
)
def test_bad_evidence(diagnostics: dict[str, Any], key: str, bad: Any) -> None:
    diagnostics["score_evidence"][key] = bad
    with pytest.raises(ValueError, match=r"ScoreEvidence|identity"):
        read_score_evidence(_artifact(diagnostics))


@pytest.mark.parametrize("bad", [-1e-15, float("nan"), 0.01, False, "0"])
def test_bad_cell(diagnostics: dict[str, Any], bad: Any) -> None:
    diagnostics["score_evidence"]["joint_grid"][0][0] = bad
    with pytest.raises(ValueError, match="ScoreEvidence"):
        read_score_evidence(_artifact(diagnostics))


def test_inconsistent_marginal(diagnostics: dict[str, Any]) -> None:
    grid = diagnostics["score_evidence"]["joint_grid"]
    grid[1][0], grid[2][0] = 0.0, 0.625
    with pytest.raises(ValueError, match="marginal"):
        read_score_evidence(_artifact(diagnostics))


def test_incomplete_coverage(diagnostics: dict[str, Any]) -> None:
    artifact = _artifact(diagnostics)
    sides = artifact.team_fixture_rows + tuple(
        row.model_copy(update={"fixture": 44}) for row in artifact.team_fixture_rows
    )
    manifest = artifact.manifest.model_copy(
        update={"fixture_count": 2, "team_fixture_row_count": 4}
    )
    with pytest.raises(ValueError, match="coverage"):
        read_score_evidence(replace(artifact, manifest=manifest, team_fixture_rows=sides))


def test_diagnostic_and_reciprocal_checks(diagnostics: dict[str, Any]) -> None:
    artifact = _artifact(diagnostics)
    home, away = artifact.team_fixture_rows
    with pytest.raises(ValueError, match="identity"):
        read_score_evidence(
            replace(
                artifact, team_fixture_rows=(home, away.model_copy(update={"opponent_team_id": 3}))
            )
        )
    diagnostics["lambda_home"] = 0.0
    with pytest.raises(ValueError, match="lambda_home"):
        read_score_evidence(_artifact(diagnostics))


def test_unsupported_cli_rejected_before_database(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        job.main(["--include-v3-score-evidence", "--player-components", "trained"])
    assert exit_info.value.code == 2
    assert "primary V3" in capsys.readouterr().err


def test_cli_needs_output(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        job.main(["--include-v3-score-evidence"])
    assert exit_info.value.code == 2
    assert "--output" in capsys.readouterr().err


def test_engine_diagnostic_mismatch() -> None:
    runtime = Mock()
    runtime.football_engine.predict_fixture.return_value = replace(MATCH, cs_away=0.4)
    with pytest.raises(ValueError, match="clean sheet"):
        _predict(runtime, include_v3_score_evidence=True)


def test_duplicate_provenance(diagnostics: dict[str, Any]) -> None:
    artifact = _artifact(diagnostics)
    raw = artifact.manifest.component_modes[PROVENANCE]
    artifact.manifest.component_modes[PROVENANCE] = raw.replace('"43":', '"43": {}, "43":')
    with pytest.raises(ValueError, match="duplicate"):
        read_score_evidence(artifact)


@pytest.mark.parametrize("role", ["shadow_incumbent", None])
def test_unverified_role(diagnostics: dict[str, Any], role: str | None) -> None:
    artifact = _artifact(diagnostics)
    modes = artifact.manifest.component_modes
    if role is None:
        del modes["forecast_role"]
    else:
        modes["forecast_role"] = role
    with pytest.raises(ValueError, match="primary"):
        read_score_evidence(artifact)


def test_canonical_score_roundtrip(diagnostics: dict[str, Any]) -> None:
    original = _artifact(diagnostics)
    payload = artifact_bytes(original)
    restored = read_artifact_bytes(payload)
    assert artifact_bytes(restored) == payload
    assert read_score_evidence(restored) == read_score_evidence(original)
    assert read_score_evidence(restored)[43].p_home_win == MATCH.p_home_win


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("football_environment.primary", None),
        ("football_environment.primary", "disabled"),
        ("player_components.model", None),
        ("player_components.model", "incumbent"),
        ("config_sha256", None),
        ("config_sha256", "b" * 64),
        ("contract", None),
        ("name", "incumbent"),
        ("version", "2"),
    ],
)
def test_model_binding(diagnostics: dict[str, Any], key: str, value: str | None) -> None:
    artifact = _artifact(diagnostics)
    modes = artifact.manifest.component_modes
    contracts = artifact.manifest.contracts
    if key == "config_sha256":
        data = json.loads(modes[PROVENANCE])
        engine = data["football_engine_v3"]
        if value is None:
            del engine[key]
        else:
            engine[key] = value
        modes[PROVENANCE] = json.dumps(data)
    elif key == "contract":
        del contracts["player_components"]
    elif key in {"name", "version"}:
        contracts["player_components"] = contracts["player_components"].model_copy(
            update={key: value}
        )
    elif value is None:
        del modes[key]
    else:
        modes[key] = value
    with pytest.raises(ValueError, match="V3"):
        read_score_evidence(read_artifact_bytes(artifact_bytes(artifact)))
