"""Optional Comet V3.1 diagnostics copied from the simulated match, never inferred."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fpl.artifacts.prospective_points import ForecastTeamFixtureRow, ProspectivePointsArtifact
from fpl.models.football_engine_v3 import MatchPredictionV3

_TAIL = 10
_SIZE = _TAIL + 1
_Probability = Annotated[float, Field(strict=True, ge=0, le=1)]
_Id = Annotated[int, Field(strict=True, gt=0)]


def _check(actual: float, expected: float, name: str, tolerance: float = 1e-9) -> None:
    if not math.isclose(actual, expected, abs_tol=tolerance, rel_tol=0):
        raise ValueError(f"V3 score evidence mismatch for {name}: {actual} vs {expected}")


class ScoreEvidence(BaseModel):
    """The simulation's joint table, indexed by home then away goals (10+ top-coded)."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    version: Literal["3.1"]
    engine: Literal["football_engine_v3"]
    season: str = Field(min_length=1)
    gw: _Id
    fixture: _Id
    home_code: _Id
    away_code: _Id
    tail_from: Annotated[int, Field(strict=True, ge=_TAIL, le=_TAIL)]
    joint_grid: tuple[tuple[_Probability, ...], ...]
    p_home_win: _Probability
    p_draw: _Probability
    p_away_win: _Probability

    @model_validator(mode="after")
    def _validate_grid(self) -> Self:
        if self.home_code == self.away_code:
            raise ValueError("V3 score evidence needs distinct clubs")
        grid = self.joint_grid
        if len(grid) != _SIZE or any(len(row) != _SIZE for row in grid):
            raise ValueError("V3 score evidence requires an 11x11 grid")
        _check(math.fsum(map(math.fsum, grid)), 1.0, "grid mass")
        # The engine compares capped indices, counting the (10+,10+) cell as a draw.
        _check(
            self.p_home_win, math.fsum(p for i, row in enumerate(grid) for p in row[:i]), "home win"
        )
        _check(self.p_draw, math.fsum(row[i] for i, row in enumerate(grid)), "draw")
        _check(
            self.p_away_win,
            math.fsum(p for i, row in enumerate(grid) for p in row[i + 1 :]),
            "away win",
        )
        _check(self.p_home_win + self.p_draw + self.p_away_win, 1.0, "result mass")
        return self

    def check_marginals(self, home: tuple[float, ...], away: tuple[float, ...]) -> None:
        if len(home) != _SIZE or len(away) != _SIZE:
            raise ValueError("V3 score evidence requires two 10+ marginals")
        for i, row in enumerate(self.joint_grid):
            _check(math.fsum(row), home[i], "home marginal")
            _check(math.fsum(r[i] for r in self.joint_grid), away[i], "away marginal")

    @classmethod
    def from_prediction(
        cls,
        match: MatchPredictionV3,
        *,
        season: str,
        gw: int,
        fixture: int,
        home_code: int,
        away_code: int,
    ) -> Self:
        if (match.season, match.gw, match.fixture, match.home_code, match.away_code) != (
            season,
            gw,
            fixture,
            home_code,
            away_code,
        ):
            raise ValueError("V3 score evidence identity differs from schedule")
        evidence = cls(
            version="3.1",
            engine="football_engine_v3",
            season=season,
            gw=gw,
            fixture=fixture,
            home_code=home_code,
            away_code=away_code,
            tail_from=_TAIL,
            joint_grid=match.joint_grid,
            p_home_win=match.p_home_win,
            p_draw=match.p_draw,
            p_away_win=match.p_away_win,
        )
        evidence.check_marginals(match.home_pmf, match.away_pmf)
        _check(match.cs_home, match.away_pmf[0], "home clean sheet")
        _check(match.cs_away, match.home_pmf[0], "away clean sheet")
        for rate, pmf in ((match.lambda_home, match.home_pmf), (match.lambda_away, match.away_pmf)):
            _check(rate, math.fsum(i * p for i, p in enumerate(pmf)), "expected goals")
        return evidence


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key in football environment provenance")
    return obj


def read_score_evidence(artifact: ProspectivePointsArtifact) -> dict[int, ScoreEvidence]:
    """Legacy artifacts have no evidence. Any evidence must cover the entire horizon."""
    manifest = artifact.manifest
    raw = manifest.component_modes.get("football_environment.provenance")
    if raw is None:
        return {}
    provenance = json.loads(raw, object_pairs_hook=_unique_object)
    if not isinstance(provenance, dict):
        raise ValueError("expected football environment provenance object")
    if "football_engine_v3" not in provenance:
        return {}
    engine = provenance["football_engine_v3"]
    if not isinstance(engine, dict) or not isinstance(engine.get("fixtures"), dict):
        raise ValueError("invalid V3 fixture diagnostics")
    fixtures = engine["fixtures"]
    if not all(isinstance(d, dict) for d in fixtures.values()):
        raise ValueError("invalid V3 fixture diagnostic")
    if not any("score_evidence" in d for d in fixtures.values()):
        return {}

    if manifest.component_modes.get("forecast_role") != "primary":
        raise ValueError("V3 score evidence requires a primary forecast")

    # The primary writer binds both engines to the same immutable V3 configuration.
    contract = manifest.contracts.get("player_components")
    if (
        manifest.component_modes.get("football_environment.primary") != "sdp_v2"
        or contract is None
        or contract.name != "comet_v3_full_engine"
        or contract.version != "1"
        or manifest.component_modes.get("player_components.model") != contract.name
        or engine.get("config_sha256") != contract.sha256
    ):
        raise ValueError(
            "V3 score evidence requires matching primary engine configuration and player contract"
        )

    sides: dict[int, list[ForecastTeamFixtureRow]] = defaultdict(list)
    for row in artifact.team_fixture_rows:
        sides[row.fixture].append(row)
    if (
        len(sides) != manifest.fixture_count
        or set(fixtures) != {str(k) for k in sides}
        or any("score_evidence" not in d for d in fixtures.values())
    ):
        raise ValueError("incomplete V3 score evidence fixture coverage")

    result = {}
    for fixture, rows in sides.items():
        diagnostic = fixtures[str(fixture)]
        score = ScoreEvidence.model_validate(diagnostic["score_evidence"])
        if len(rows) != 2:
            raise ValueError(f"expected reciprocal sides for fixture {fixture}")
        home, away = sorted(rows, key=lambda r: not r.was_home)
        if not (
            home.was_home
            and not away.was_home
            and score.fixture == fixture
            and score.season == manifest.season == home.season == away.season
            and manifest.gw_from <= score.gw <= manifest.gw_to
            and score.gw == home.gw == away.gw
            and home.team_code == score.home_code
            and away.team_code == score.away_code
            and home.team_id == away.opponent_team_id
            and away.team_id == home.opponent_team_id
            and home.kickoff_time == away.kickoff_time
        ):
            raise ValueError(f"V3 score evidence identity differs from fixture {fixture}")
        score.check_marginals(home.goals_for_distribution, away.goals_for_distribution)
        for name, team, opponent in (("home", home, away), ("away", away, home)):
            cs = opponent.goals_for_distribution[0]
            _check(team.probability_clean_sheet, cs, "clean sheet")
            _check(team.lambda_against, opponent.lambda_for, "goals against")
            # Existing diagnostics use five decimal places, unlike the stored table.
            for field, value in ((f"lambda_{name}", team.lambda_for), (f"cs_{name}", cs)):
                reported = diagnostic.get(field)
                if type(reported) not in (int, float) or not 0 <= reported <= _TAIL:
                    raise ValueError(f"invalid V3 diagnostic {field}")
                _check(reported, value, field, 5e-6 + 1e-12)
        result[fixture] = score
    return result
