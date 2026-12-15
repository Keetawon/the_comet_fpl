"""Validate raw prospective JSONL evidence before the shared reader can coerce it."""

import json
import math
import re
from datetime import datetime
from typing import Any

from fpl.artifacts.prospective_points import (
    ForecastArtifactManifest,
    ForecastArtifactRow,
    ForecastPlayerFixtureRow,
    ForecastTeamFixtureRow,
    ProspectivePointsArtifact,
    read_artifact_bytes,
)


def utc_instant(value: object) -> datetime:
    """Reject offset, naive or sub-microsecond times before any truncation."""
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)",
        value,
    ):
        raise ValueError("expected ISO 8601 UTC timestamp with at most six fractional digits")
    return datetime.fromisoformat(value)


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


def _finite(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("nonfinite forecast number")
    return parsed


def _parse(raw: str) -> Any:
    return json.loads(
        raw, object_pairs_hook=unique_fields, parse_constant=_finite, parse_float=_finite
    )


def _check_embedded(value: object) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _check_embedded(item)
    elif isinstance(value, list):
        for item in value:
            _check_embedded(item)
    elif isinstance(value, str) and re.fullmatch(
        r"[+-]?(?:inf(?:inity)?|nan)", value.strip(), re.I
    ):
        raise ValueError("nonfinite embedded forecast number")


def is_primary_v3(manifest: ForecastArtifactManifest) -> bool:
    """Require primary V3 modes and corroborate any recorded player contract."""
    modes = manifest.component_modes
    if (
        modes.get("forecast_role") != "primary"
        or modes.get("player_components.model") != "comet_v3_full_engine"
    ):
        return False
    contract = manifest.contracts.get("player_components")
    if contract is None:
        return True
    if contract.name != modes["player_components.model"] or contract.version != "1":
        return False
    raw = modes.get("football_environment.provenance")
    if raw is None:
        return True
    provenance = _parse(raw)
    engine = provenance.get("football_engine_v3") if isinstance(provenance, dict) else None
    if isinstance(engine, dict) and "config_sha256" in engine:
        return bool(engine["config_sha256"] == contract.sha256)
    return True


def read_evidence_forecast(payload: bytes) -> ProspectivePointsArtifact:
    """Enforce strict JSON types, then delegate all cross-row checks to the artifact reader."""
    for index, line in enumerate(payload.decode("utf-8").splitlines()):
        raw = _parse(line)
        if not isinstance(raw, dict):
            raise ValueError("each forecast record must be a JSON object")
        if index == 0:
            manifest = ForecastArtifactManifest.model_validate_json(line, strict=True)
            # Literal fields still equate True and 1 under strict validation.
            if "schema_version" in raw and type(raw["schema_version"]) is not int:
                raise ValueError("schema_version must be an integer")
            if "worktree_clean" in raw and raw["worktree_clean"] is not True:
                raise ValueError("worktree_clean must be true")
            utc_instant(raw["as_of"])
            utc_instant(raw["live_inputs"]["bootstrap_known_at"])
            for name, value in manifest.component_modes.items():
                if name.endswith((".provenance", ".parameters")):
                    _check_embedded(_parse(value))
        elif raw.get("record_type") == "forecast":
            ForecastArtifactRow.model_validate_json(line, strict=True)
            for instant in raw["kickoff_times"]:
                utc_instant(instant)
        elif raw.get("record_type") == "player_fixture":
            ForecastPlayerFixtureRow.model_validate_json(line, strict=True)
            utc_instant(raw["kickoff_time"])
        elif raw.get("record_type") == "team_fixture":
            ForecastTeamFixtureRow.model_validate_json(line, strict=True)
            utc_instant(raw["kickoff_time"])
    return read_artifact_bytes(payload)
