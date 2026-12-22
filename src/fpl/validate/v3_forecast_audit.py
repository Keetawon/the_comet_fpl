"""Comet V3.1 offline integrity checks for one full-window copy. No outcome inputs."""

import hashlib
import json
import math
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator

from fpl.artifacts.prospective_points import ForecastTeamFixtureRow, ProspectivePointsArtifact
from fpl.artifacts.v3_score_evidence import read_score_evidence
from fpl.football_configuration import INCUMBENT_TEAM_ENGINE
from fpl.validate.v3_evidence_input import read_evidence_forecast, unique_fields, utc_instant

type Identifier = Annotated[str, Field(pattern=r"^\S+$")]
type Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
type Points = Annotated[float, Field(ge=0, allow_inf_nan=False)]
type Key = tuple[str, int, int]


class _Evidence(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    @field_validator(
        "as_of",
        "bootstrap_known_at",
        "recorded_at",
        "official_deadline",
        mode="before",
        check_fields=False,
    )
    @classmethod
    def _instant(cls, value: object) -> datetime | None:
        if value is None:
            return None
        return utc_instant(value)


class Original(_Evidence):
    run_id: Identifier | None = None
    artifact_sha256: Digest | None = None
    recorded_at: datetime | None = None
    official_deadline: datetime | None = None


class CopyRow(_Evidence):
    gw: PositiveInt
    code: PositiveInt
    fixture_ids: list[PositiveInt]
    raw_xp: Points
    adjusted_xp: Points

    @field_validator("fixture_ids")
    @classmethod
    def _legs(cls, ids: list[int]) -> list[int]:
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate fixture_ids")
        return sorted(ids)


class ForecastCopy(_Evidence):
    run_id: Identifier | None = None
    season: Identifier
    origin_gw: PositiveInt | None = None
    as_of: datetime | None = None
    role: Identifier | None = None
    bootstrap_payload_sha256: Digest | None = None
    bootstrap_known_at: datetime | None = None
    bootstrap_next_gw: PositiveInt | None = None
    schedule_capture_ids: list[Identifier] | None = None
    rows: list[CopyRow]

    @field_validator("schedule_capture_ids")
    @classmethod
    def _captures(cls, ids: list[str] | None) -> list[str] | None:
        if ids is None:
            return None
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate schedule_capture_ids")
        return sorted(ids)


class Comparison(_Evidence):
    original: Original
    copied: ForecastCopy = Field(alias="copy")


def _consistent_sides(record: dict[str, Any], sides: list[ForecastTeamFixtureRow]) -> bool:
    """Legacy diagnostics round to five decimal places and may omit clean sheets."""
    if len(sides) != 2 or sides[0].was_home == sides[1].was_home:
        return False
    for team, opponent in (sides, sides[::-1]):
        name = "home" if team.was_home else "away"
        if (
            team.opponent_team_id != opponent.team_id
            or team.gw != opponent.gw
            or team.kickoff_time != opponent.kickoff_time
        ):
            return False
        for field, expected in (
            (f"lambda_{name}", team.lambda_for),
            (f"cs_{name}", team.probability_clean_sheet),
        ):
            if field in record and (
                type(record[field]) not in (float, int)
                or not math.isclose(record[field], expected, rel_tol=0, abs_tol=5e-6 + 1e-12)
            ):
                return False
    return True


def _engines(artifact: ProspectivePointsArtifact) -> dict[str, str]:
    """Only the V3 adapter's per-match output directly witnesses that engine."""
    modes = artifact.manifest.component_modes
    fixtures = {f for row in artifact.rows for f in row.fixture_ids}
    fixtures.update(r.fixture for r in artifact.team_fixture_rows)
    engines = {str(f): "unknown" for f in sorted(fixtures)}
    raw = modes.get("football_environment.provenance")
    if not raw:
        return engines
    # A present key, including null, opts into the full V3.1 contract.
    has_scores = False

    def inspect_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        nonlocal has_scores
        fields = unique_fields(pairs)
        has_scores |= "score_evidence" in fields
        return fields

    provenance = json.loads(raw, object_pairs_hook=inspect_fields)
    if has_scores:
        scores = read_score_evidence(artifact)
        if not scores:
            raise ValueError("misplaced V3 score evidence in fixture diagnostics")
        engines.update({str(f): score.engine for f, score in scores.items()})
        return engines

    if (
        modes.get("football_environment.primary", "sdp_v2") != "sdp_v2"
        or modes.get("player_components.model", "comet_v3_full_engine") != "comet_v3_full_engine"
    ):
        return engines
    v3 = provenance.get("football_engine_v3") if isinstance(provenance, dict) else None
    if not isinstance(v3, dict) or not isinstance(v3.get("fixtures"), dict):
        return engines
    digest = v3.get("config_sha256")
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        return engines
    contract = artifact.manifest.contracts.get("player_components")
    if contract and (
        contract.sha256 != digest
        or contract.name != "comet_v3_full_engine"
        or contract.version != "1"
        or modes.get("player_components.model") != contract.name
    ):
        return engines
    sides: dict[str, list[ForecastTeamFixtureRow]] = defaultdict(list)
    for side in artifact.team_fixture_rows:
        sides[str(side.fixture)].append(side)
    for fixture in engines:
        record = v3["fixtures"].get(fixture)
        if isinstance(record, dict) and all(
            isinstance(value, (float, int))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value >= 0
            for value in (record.get("lambda_home"), record.get("lambda_away"))
        ):
            if artifact.manifest.schema_version > 1 and not _consistent_sides(
                record, sides[fixture]
            ):
                continue
            engine = record.get("engine", "football_engine_v3")
            if engine in ("football_engine_v3", INCUMBENT_TEAM_ENGINE):
                engines[fixture] = engine
    return engines


def _compare_rows(
    artifact: ProspectivePointsArtifact, copy: ForecastCopy, reasons: set[str]
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    reference = {(r.season, r.gw, r.code): r for r in artifact.rows}
    copied: dict[Key, list[CopyRow]] = defaultdict(list)
    for row in copy.rows:
        copied[copy.season, row.gw, row.code].append(row)
    counts = {
        "original": len(reference),
        "copy": len(copy.rows),
        "checked": 0,
        "duplicate_key": 0,
        "missing_key": 0,
        "extra_key": 0,
        "fixture_ids_mismatch": 0,
        "raw_xp_mismatch": 0,
        "adjusted_xp_mismatch": 0,
    }
    differences: list[dict[str, Any]] = []
    for key in sorted(reference.keys() | copied.keys()):
        season, gw, code = key
        rows = copied.get(key, [])
        issue: dict[str, Any] = {}
        original = reference.get(key)
        if not rows:
            issue["missing_key"] = True
        if not original:
            issue["extra_key"] = True
        if len(rows) > 1:
            issue["duplicate_key"] = len(rows)
        if original and len(rows) == 1:
            counts["checked"] += 1
            candidate = rows[0]
            if candidate.fixture_ids != list(original.fixture_ids):
                issue["fixture_ids_mismatch"] = {
                    "original": list(original.fixture_ids),
                    "copy": candidate.fixture_ids,
                }
            for name, expected, actual in (
                ("raw_xp", original.expected_points, candidate.raw_xp),
                (
                    "adjusted_xp",
                    original.availability_adjusted_expected_points,
                    candidate.adjusted_xp,
                ),
            ):
                if abs(Decimal(str(expected)) - Decimal(str(actual))) > Decimal("1e-8"):
                    issue[name + "_mismatch"] = {"original": expected, "copy": actual}
        if issue:
            for reason in issue:
                counts[reason] += 1
                reasons.add(reason)
            differences.append({"season": season, "gw": gw, "code": code, **issue})
    return counts, differences


def audit_forecast(forecast: bytes, comparison: bytes) -> dict[str, Any]:
    """Read each immutable snapshot once. Run and deadline assertions remain external."""
    artifact = read_evidence_forecast(forecast)
    pair = Comparison.model_validate(json.loads(comparison, object_pairs_hook=unique_fields))
    original, copy = pair.original, pair.copied
    manifest = artifact.manifest
    live = manifest.live_inputs
    cutoff = manifest.as_of
    known = live.bootstrap_known_at
    modes = manifest.component_modes
    digest = hashlib.sha256(forecast).hexdigest()
    role = modes.get("forecast_role")
    reasons: set[str] = set()
    review: list[str] = []
    copy_metadata = copy.model_dump(mode="json", exclude={"rows"})
    missing = [
        f"{prefix}.{field}"
        for prefix, meta in (("original", original.model_dump()), ("copy", copy_metadata))
        for field, value in meta.items()
        if value is None or value == []
    ]
    if not role:
        missing.append("artifact.forecast_role")
    if (role and role != "primary") or (copy.role and copy.role != "primary"):
        reasons.add("ineligible_role")
    if not live.schedule_capture_ids:
        missing.append("artifact.schedule_capture_ids")
    if not artifact.rows:
        missing.append("artifact.rows")
    # The artifact reader already enforces unique keys, horizon and roster*horizon count.
    if len({r.code for r in artifact.rows}) != manifest.roster_size:
        reasons.add("original_roster_mismatch")
    expected = {
        "run_id": original.run_id,
        "season": manifest.season,
        "origin_gw": manifest.gw_from,
        "as_of": cutoff,
        "role": role,
        "bootstrap_payload_sha256": live.bootstrap_payload_sha256,
        "bootstrap_known_at": known,
        "bootstrap_next_gw": manifest.gw_from,
        "schedule_capture_ids": list(live.schedule_capture_ids),
    }
    for key, value in expected.items():
        supplied = getattr(copy, key)
        if value and supplied and value != supplied:
            reasons.add(key + "_mismatch")
    if original.artifact_sha256 and original.artifact_sha256 != digest:
        reasons.add("artifact_sha256_mismatch")
    recorded, deadline = original.recorded_at, original.official_deadline
    if recorded and cutoff > recorded:
        review.append("legacy_cutoff_after_recording")
    if deadline and recorded and recorded > deadline:
        reasons.add("recorded_after_deadline")
    for side, source, as_of in (
        ("original", known, cutoff),
        ("copy", copy.bootstrap_known_at, copy.as_of),
    ):
        if deadline and as_of and as_of > deadline:
            reasons.add(side + "_cutoff_after_deadline")
        if source:
            for label, limit in (
                ("cutoff", as_of),
                ("recording", recorded),
                ("deadline", deadline),
            ):
                if limit and source > limit:
                    reasons.add(f"{side}_bootstrap_after_{label}")
    counts, differences = _compare_rows(artifact, copy, reasons)
    engines = _engines(artifact)
    model = modes.get("player_components.model") or "unknown"
    return {
        "status": "invalid" if reasons else "incomplete" if missing or review else "matched",
        "reasons": sorted(reasons),
        "missing": sorted(missing),
        "review": review,
        "original": original.model_dump(mode="json"),
        "copy": copy_metadata,
        "externally_asserted": ["run_id", "recorded_at", "official_deadline", "bootstrap_next_gw"],
        "artifact": {
            "artifact_sha256": digest,
            "season": manifest.season,
            "gw_from": manifest.gw_from,
            "gw_to": manifest.gw_to,
            "as_of": cutoff.isoformat(),
            "role": role,
            "live_inputs": live.model_dump(mode="json"),
            "football_environment.primary": modes.get("football_environment.primary"),
        },
        "player_model": model,
        "fixture_engines": engines,
        "counts": counts,
        "discrepancies": differences,
    }
