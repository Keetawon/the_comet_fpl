"""Observed SDP dashboard sidecar; no predictions, source writes or inferred player stats."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

import duckdb
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fpl.config import SdpMetric, SdpMetricType, config_dir, load_sdp_metrics, load_sources
from fpl.features.pit import AsOf, FeatureSource, PointInTimeView
from fpl.ingest.fpl_api import ApiFixture, BootstrapStatic, ElementSummary, detect_season_skew
from fpl.ingest.live_snapshot import POSITION_BY_TYPE
from fpl.ingest.pl_sdp import (
    extract_items,
    is_completed_scored_match,
    parse_match_summary,
    parse_team_stats,
)
from fpl.jobs.competitive_participation_pilot import publish_bytes
from fpl.publish.fpl_team_xg import TABLES, FplXgSupplement, apply_team_xg_supplements
from fpl.publish.player_attacking_usage import _raw_capture
from fpl.publish.sdp_goal_patterns import (
    DESCRIPTION,
    LEGACY_DESCRIPTION,
    apply_goal_patterns,
    apply_source_goal_pattern,
    public_evidence_urls,
    validate_goal_patterns,
)
from fpl.storage.sdp_runtime import (
    CORE_FIELDS,
    SdpHealthError,
    _body,
    _nonneg_int,
    checked_metrics,
    corroborated_zero_ibox,
    corroborated_zero_sot,
    load_sdp_state,
    raw_at,
    workload_at,
)
from fpl.transform.competitive_participation import uint
from fpl.transform.pl_sdp import KICKOFF_TOLERANCE_SECONDS

SCHEMA = "fpl.sdp-stats"
# Reporting-only inventory; the frozen ingestion/model metric dictionary is unchanged.
OPEN_PLAY_GOALS = SdpMetric(
    local_field="open_play_goals",
    provider_fields=["goalsOpenplay"],
    type=SdpMetricType.INT,
    group="attack",
    description="Open-play goals as recorded in SDP goalsOpenplay; missing is unavailable.",
    verified_semantics=False,
)
DISPLAY_CORRECTIONS_FILE = "sdp_dashboard_display_corrections.yaml"
AUTO_CORROBORATED_ZERO_POLICY_RECORDED_AT = datetime.fromisoformat("2026-11-28T06:00:00+00:00")
AUTO_ZERO_EVIDENCE = "auto_corroborated_zero_display_correction"
CORRECTION_PROVIDER_FIELDS = {
    "shots_on_target": "ontargetScoringAtt",
    "shots_on_target_allowed": "ontargetScoringAtt",
    "shots_blocked": "blockedScoringAtt",
    "expected_goals_on_target": "expectedGoalsOnTarget",
    "shots_inside_box": "attemptsIbox",
}
OMITTED_ZERO_POLICY_RECORDED_AT = datetime.fromisoformat("2026-09-09T02:47:16.006705+00:00")
ZERO_SOT_XGOT_DISPLAY_RECORDED_AT = datetime.fromisoformat("2026-11-03T14:36:56+00:00")
# Display-only policy for sparse nonnegative counts. High-volume/core counts,
# percentages and continuous values remain unavailable when omitted.
OMITTED_ZERO_DISPLAY_FIELDS = frozenset(
    {
        "shots_inside_box",
        "shots_outside_box",
        "shots_blocked",
        "big_chances_created",
        "big_chances_scored",
        "big_chances_missed",
        "accurate_crosses",
        "corners",
        "blocks",
        "saves",
        "possession_won_attacking_third",
        "yellow_cards",
        "red_cards",
        "offsides",
    }
)
FPL_FIELDS = (
    "minutes",
    "starts",
    "total_points_as_recorded",
    "expected_goals",
    "expected_assists",
    "goals_scored",
    "assists",
    "saves",
    "defensive_contribution",
    "bonus",
    "bps",
    "yellow_cards",
    "red_cards",
    "clean_sheets",
    "goals_conceded",
    "expected_goals_conceded",
)
TEAM_FPL_FIELDS = ("goals_scored", "goals_conceded")
OPPONENT_METRICS = {
    "shots_allowed": "shots",
    "shots_on_target_allowed": "shots_on_target",
    "expected_goals_allowed": "expected_goals",
}
COMMON = {
    "season",
    "gw",
    "fixture",
    "kickoff_time",
    "team_code",
    "team_name",
    "team_short_name",
    "opponent_team_code",
    "opponent_name",
    "opponent_short_name",
    "was_home",
    "status",
    "known_at",
    "provider_match_id",
    "source_version",
}
TEAM_FIELDS = {"sdp", "fpl", "display_corrections", "display_assumptions"}
PLAYER_FIELDS = {
    "code",
    "provider_player_id",
    "web_name",
    "position",
    "provider_position",
    "provider_sub_position",
    "started",
    "bench",
    "appeared",
    "minutes_sdp",
    "nominal_minutes_sdp",
    "minutes_fpl",
    "sdp",
    "fpl",
}
STATUS_FIELDS = {
    "team_stats",
    "player_stats",
    "player_lineups",
    "fpl_enrichment",
    "latest_sdp_known_at",
    "latest_fpl_known_at",
    "latest_completed_kickoff",
    "notes",
}
COVERAGE_FIELDS = {
    "team_matches",
    "player_matches",
    "sdp_lineup_player_matches",
    "fpl_player_matches",
    "team_failures",
    "unmapped_players",
    "seasons",
}
DISPLAY_CORRECTION_FIELDS = {
    "correction_id",
    "value",
    "evidence_class",
    "owner_confirmation_recorded_at",
    "source_known_at",
    "provider_match_id",
    "provider_field",
    "provider_field_state",
    "raw_payload_sha256",
    "corroboration",
    "relation",
    "subject_team_code",
}
AUTO_DISPLAY_CORRECTION_FIELDS = (
    DISPLAY_CORRECTION_FIELDS - {"owner_confirmation_recorded_at"}
) | {"policy_recorded_at"}
DISPLAY_ASSUMPTION_FIELDS = {
    "value",
    "evidence_class",
    "policy_recorded_at",
    "source_known_at",
    "provider_match_id",
    "provider_field",
    "provider_field_state",
    "raw_payload_sha256",
}
SOT_TARGET_FIELDS = (
    "expectedGoalsOnTarget",
    "attIboxTarget",
    "attOboxTarget",
    "attHdTarget",
    "attLfTarget",
    "attRfTarget",
    "attObpTarget",
    "attIboxGoal",
    "attOboxGoal",
    "attPenGoal",
    "attFreekickGoal",
)


class DisplayCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    correction_id: str = Field(pattern=r"^[a-z0-9-]+$")
    season: str
    fixture: int = Field(gt=0)
    team_code: int = Field(gt=0)
    opponent_team_code: int = Field(gt=0)
    provider_match_id: int = Field(gt=0)
    provider_side: Literal["home", "away"]
    provider_field: Literal["ontargetScoringAtt", "blockedScoringAtt", "expectedGoalsOnTarget"]
    raw_payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_known_at: datetime
    owner_confirmation_recorded_at: datetime
    display_value: Literal[0]
    total_scoring_attempts: int = Field(gt=0)
    shot_off_target_attempts: int = Field(ge=0)
    blocked_attempts: int | None = Field(default=None, ge=0)
    opponent_goalkeeper_saves: Literal[0]
    fpl_goals_scored: Literal[0]

    @model_validator(mode="after")
    def _valid_times_and_sides(self) -> DisplayCorrection:
        source = AsOf(self.source_known_at).ts
        confirmed = AsOf(self.owner_confirmation_recorded_at).ts
        if source > confirmed or self.team_code == self.opponent_team_code:
            raise ValueError("invalid display-correction timing or team identity")
        return self


class DisplayCorrectionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_id: Literal["fpl.sdp-dashboard-display-corrections"]
    version: Literal[1, 2, 3]
    corrections: tuple[DisplayCorrection, ...]

    @model_validator(mode="after")
    def _unique_corrections(self) -> DisplayCorrectionPolicy:
        ids = [row.correction_id for row in self.corrections]
        keys = [
            (row.season, row.fixture, row.team_code, row.provider_field) for row in self.corrections
        ]
        if len(ids) != len(set(ids)) or len(keys) != len(set(keys)):
            raise ValueError("duplicate display correction")
        if self.version == 1 and any(
            r.provider_field != "ontargetScoringAtt" for r in self.corrections
        ):
            raise ValueError("blocked-shot corrections require policy version 2")
        if self.version < 3 and any(
            r.provider_field == "expectedGoalsOnTarget" for r in self.corrections
        ):
            raise ValueError("xGOT corrections require policy version 3")
        return self


def load_display_corrections(path: Path | None = None) -> DisplayCorrectionPolicy:
    return DisplayCorrectionPolicy.model_validate(
        yaml.safe_load((path or config_dir() / DISPLAY_CORRECTIONS_FILE).read_bytes())
    )


def _iso(value: datetime) -> str:
    return AsOf(value).ts.astimezone(UTC).isoformat()


def _version(*values: str | None) -> str:
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def _number(value: Any, *, integer: bool = False, signed: bool = False) -> float | int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result) or (not signed and result < 0):
        return None
    if integer and not result.is_integer():
        return None
    return int(result) if integer else result


def metric_value(stats: dict[str, Any], metric: SdpMetric) -> float | int | None:
    """Ambiguous aliases and invalid optional values stay unavailable."""
    raw = [stats[field] for field in metric.provider_fields if field in stats]
    if not raw:
        return None
    values = [_number(value, integer=metric.type == "int") for value in raw]
    if any(value is None for value in values) or len(set(values)) != 1:
        return None
    result = values[0]
    if metric.type == "percent" and result is not None and result > 100:
        return None
    return result


def _partial_current_stats(
    con: duckdb.DuckDBPyConnection,
    raw: list[dict[str, Any]],
    *,
    season: str,
    fixture: int,
    official: dict[str, Any],
    cutoff: datetime,
    observed_pair: list[dict[str, Any]] | None = None,
    quarantine_zero_sot_xgot: bool = False,
) -> tuple[dict[str, dict[str, Any]], datetime, str, int, str, dict[str, int | None]] | None:
    """Display measured fields of an incomplete core, never license model use.

    Recheck the latest immutable stats and metadata, exact crosswalk, PL identity,
    completion and both teams independently of the production health result.
    Missing fields stay missing; no older revision is substituted.
    """
    if quarantine_zero_sot_xgot and cutoff < ZERO_SOT_XGOT_DISPLAY_RECORDED_AT:
        return None
    config = load_sources().pl_sdp
    assert config is not None
    raw = [row for row in raw if row["fetched_at"] <= cutoff]
    crosswalk = con.execute(
        """SELECT sdp_match_id FROM stg_pl_sdp_fixture_crosswalk
           WHERE season=? AND fixture=? AND resolved_at<=?
             AND corroborated_kickoff AND corroborated_teams""",
        [season, fixture, cutoff],
    ).fetchall()
    # Historical normalized observations already carry the exact fixture mapping.
    # The mutable staging crosswalk may have been rebuilt later; never backdate it.
    if observed_pair is None:
        if len(crosswalk) != 1:
            return None
        match_id = crosswalk[0][0]
    else:
        if len(observed_pair) != 2 or {s["was_home"] for s in observed_pair} != {True, False}:
            return None
        home, away = sorted(observed_pair, key=lambda s: not s["was_home"])
        if (
            any(s["season"] != season or s["fixture"] != fixture for s in observed_pair)
            or any(s["known_at"] > cutoff for s in observed_pair)
            or any(s["kickoff_time"] != official["kickoff"] for s in observed_pair)
            or home["team_code"] != official["home"]
            or away["team_code"] != official["away"]
            or home["opponent_team_code"] != away["team_code"]
            or away["opponent_team_code"] != home["team_code"]
            or home["sdp_match_id"] != away["sdp_match_id"]
            or home["capture_id"] != away["capture_id"]
            or home["payload_sha256"] != away["payload_sha256"]
        ):
            return None
        match_id = home["sdp_match_id"]
        if crosswalk and (len(crosswalk) != 1 or crosswalk[0][0] != match_id):
            return None
    stats_versions = [
        r
        for r in raw
        if r["season"] == season
        and r["endpoint"] == "match_stats"
        and r["sdp_match_id"] == match_id
    ]
    if not stats_versions:
        return None
    capture = stats_versions[-1]
    if observed_pair is not None and any(
        s["capture_id"] != capture["payload_id"] or s["payload_sha256"] != capture["sha256"]
        for s in observed_pair
    ):
        return None  # Do not revive an older staged version after a rejected revision.
    metadata = [r for r in raw if r["season"] == season and r["endpoint"] in {"match", "matches"}]
    try:
        for receipt in reversed(metadata):
            payload = _body(receipt)
            records = [payload] if receipt["endpoint"] == "match" else extract_items(payload)
            selected = [
                r
                for r in records
                if uint(r.get("matchId", r.get("id")), "metadata match") == match_id
            ]
            if not selected:
                continue
            if len(selected) != 1:
                return None
            record = selected[0]
            match = parse_match_summary(record)
            if (
                uint(record.get("competitionId"), "competition") != config.competition
                or match.season_id != config.season_id(season)
                or not is_completed_scored_match(match, now=cutoff)
                or match.kickoff is None
                or abs((match.kickoff - official["kickoff"]).total_seconds())
                > KICKOFF_TOLERANCE_SECONDS
                or (match.home_team_id, match.away_team_id) != (official["home"], official["away"])
            ):
                return None
            stats_payload = _body(capture)
            if (
                isinstance(stats_payload, dict)
                and uint(stats_payload.get("matchId", match_id), "stats match") != match_id
            ):
                return None
            sides = parse_team_stats(stats_payload, match_id=match_id)
            if len(sides) != 2 or {s.side for s in sides} != {"home", "away"}:
                return None
            if any(s.team_id != official[s.side] for s in sides):
                return None
            display_sides = {side.side: dict(side.stats) for side in sides}
            if quarantine_zero_sot_xgot:
                quarantined = False
                for side_label, values in display_sides.items():
                    score = _number(official.get(f"{side_label}_score"), integer=True)
                    if score is None or _number(values.get("goals"), integer=True) != score:
                        return None
                    sot = _number(values.get("ontargetScoringAtt"), integer=True)
                    xgot = _number(values.get("expectedGoalsOnTarget"))
                    if score == 0 and sot == 0 and xgot is not None and xgot > 0:
                        # xGOT is optional. Withhold its contradictory observation;
                        # never replace it with zero or change the immutable source.
                        del values["expectedGoalsOnTarget"]
                        quarantined = True
                    # Every core field and every other supplied extra must still
                    # pass the unchanged production validator on both match sides.
                    checked_metrics(values)
                if not quarantined:
                    return None
            for values in display_sides.values():
                for part, total in (
                    ("ontargetScoringAtt", "totalScoringAtt"),
                    ("attemptsIbox", "totalScoringAtt"),
                    ("accuratePass", "totalPass"),
                    ("accurateCross", "totalCross"),
                    ("wonTackle", "totalTackle"),
                ):
                    left, right = _number(values.get(part)), _number(values.get(total))
                    if left is not None and right is not None and left > right:
                        return None
            return (
                display_sides,
                max(
                    capture["fetched_at"],
                    receipt["fetched_at"],
                    *(s["known_at"] for s in observed_pair or []),
                ),
                _version(capture["sha256"], receipt["sha256"]),
                match_id,
                capture["sha256"],
                {"home": match.home_score, "away": match.away_score},
            )
    except (ValueError, TypeError, KeyError):
        return None
    return None


def _apply_display_corrections(
    con: duckdb.DuckDBPyConnection,
    *,
    cutoff: datetime,
    season: str,
    fixtures: dict[int, dict[str, Any]],
    players: list[dict[str, Any]],
    teams: dict[tuple[str, int, int], dict[str, Any]],
    raw: list[dict[str, Any]],
) -> int:
    """Add cutoff-safe display values while leaving source values and health unchanged."""
    applied = 0
    for correction in load_display_corrections().corrections:
        confirmed = AsOf(correction.owner_confirmation_recorded_at).ts
        if correction.season != season or confirmed > cutoff or correction.fixture not in fixtures:
            continue
        fixture = fixtures[correction.fixture]
        target = fixture["home"] if correction.provider_side == "home" else fixture["away"]
        opponent = fixture["away"] if correction.provider_side == "home" else fixture["home"]
        if (target, opponent) != (correction.team_code, correction.opponent_team_code):
            raise ValueError("display correction differs from exact FPL fixture identity")
        crosswalk = con.execute(
            """SELECT sdp_match_id FROM stg_pl_sdp_fixture_crosswalk
               WHERE season=? AND fixture=? AND resolved_at<=?
                 AND corroborated_kickoff AND corroborated_teams""",
            [season, correction.fixture, cutoff],
        ).fetchall()
        if crosswalk != [(correction.provider_match_id,)]:
            raise ValueError("display correction differs from exact SDP crosswalk")
        sources = [
            row
            for row in raw
            if row["endpoint"] == "match_stats"
            and row["sdp_match_id"] == correction.provider_match_id
            and row["sha256"] == correction.raw_payload_sha256
        ]
        if len(sources) != 1:
            raise ValueError("display correction raw payload is missing or ambiguous")
        source = sources[0]
        if AsOf(source["fetched_at"]).ts != AsOf(correction.source_known_at).ts:
            raise ValueError("display correction raw source time changed")
        parsed = parse_team_stats(json.loads(source["body"]), match_id=correction.provider_match_id)
        side = next((row for row in parsed if row.side == correction.provider_side), None)
        if side is None or side.team_id != correction.team_code:
            raise ValueError("display correction differs from raw side identity")
        stats = dict(side.stats)
        if correction.provider_field in stats:
            raise ValueError("display correction cannot replace an explicit provider field")
        observed = {
            "total_scoring_attempts": _number(stats.get("totalScoringAtt"), integer=True),
            "shot_off_target_attempts": _number(stats.get("shotOffTarget"), integer=True),
            "blocked_attempts": _number(stats.get("blockedScoringAtt"), integer=True),
        }
        expected = {
            "total_scoring_attempts": correction.total_scoring_attempts,
            "shot_off_target_attempts": correction.shot_off_target_attempts,
            "blocked_attempts": correction.blocked_attempts,
        }
        observed_parts = [observed[key] for key in ("shot_off_target_attempts", "blocked_attempts")]
        if (
            observed != expected
            or not any(value is not None for value in observed_parts)
            or sum(value for value in observed_parts if value is not None)
            != correction.total_scoring_attempts
        ):
            raise ValueError("display correction shot accounting is not corroborated")
        blocked_correction = correction.provider_field == "blockedScoringAtt"
        sot_correction = correction.provider_field == "ontargetScoringAtt"
        if blocked_correction and (
            observed["shot_off_target_attempts"] != correction.total_scoring_attempts
            or ("ontargetScoringAtt" in stats and _number(stats["ontargetScoringAtt"]) != 0)
        ):
            raise ValueError("blocked-shot zero requires off-target attempts to exhaust all shots")
        if correction.provider_field == "expectedGoalsOnTarget" and (
            "ontargetScoringAtt" in stats and _number(stats["ontargetScoringAtt"]) != 0
        ):
            raise ValueError("xGOT zero contradicts explicit shots-on-target evidence")
        for field in SOT_TARGET_FIELDS:
            if field in stats and _number(stats[field]) != 0:
                raise ValueError("display correction has positive or malformed target evidence")
        direct = teams[season, correction.fixture, correction.team_code]
        mirror = teams[season, correction.fixture, correction.opponent_team_code]
        metric_key = {
            "blockedScoringAtt": "shots_blocked",
            "ontargetScoringAtt": "shots_on_target",
            "expectedGoalsOnTarget": "expected_goals_on_target",
        }[correction.provider_field]
        measured = direct["sdp"][metric_key]
        if measured is not None and (
            not sot_correction or measured == mirror["sdp"]["shots_on_target_allowed"]
        ):
            # A later validated provider observation supersedes the display-only
            # override. Keep the original confirmation and raw versions intact.
            continue
        if (
            direct["sdp"][metric_key] is not None
            or (sot_correction and mirror["sdp"]["shots_on_target_allowed"] is not None)
            or direct["fpl"]["goals_scored"] != correction.fpl_goals_scored
        ):
            raise ValueError("display correction would overwrite observed/provider evidence")
        goalkeeper_rows = [
            row
            for row in players
            if row["season"] == season
            and row["fixture"] == correction.fixture
            and row["team_code"] == correction.opponent_team_code
            and row["position"] == "GK"
            and row["minutes_fpl"] is not None
            and row["minutes_fpl"] > 0
        ]
        if (
            not goalkeeper_rows
            or sum(row["minutes_fpl"] for row in goalkeeper_rows) < 90
            or any(row["fpl"]["saves"] is None for row in goalkeeper_rows)
            or sum(row["fpl"]["saves"] for row in goalkeeper_rows)
            != correction.opponent_goalkeeper_saves
        ):
            raise ValueError("display correction lacks the pinned FPL goalkeeper proxy")
        public = {
            "correction_id": correction.correction_id,
            "value": correction.display_value,
            "evidence_class": "owner_confirmed_display_correction",
            "owner_confirmation_recorded_at": _iso(confirmed),
            "source_known_at": _iso(AsOf(correction.source_known_at).ts),
            "provider_match_id": correction.provider_match_id,
            "provider_field": correction.provider_field,
            "provider_field_state": "omitted",
            "raw_payload_sha256": correction.raw_payload_sha256,
            "corroboration": (
                "owner_confirmed_xgot_with_corroborated_zero_sot"
                if correction.provider_field == "expectedGoalsOnTarget"
                else "shot_accounting_and_fpl_goalkeeper_proxy_zero"
            ),
            "subject_team_code": correction.team_code,
        }
        direct.setdefault("display_assumptions", {}).pop(metric_key, None)
        direct["display_corrections"][metric_key] = {**public, "relation": "direct"}
        if sot_correction:
            mirror["display_corrections"]["shots_on_target_allowed"] = {
                **public,
                "relation": "opponent_mirror",
            }
        applied += 1
    return applied


def _apply_automatic_display_corrections(
    sides: dict[str, dict[str, Any]],
    rows: dict[str, dict[str, Any]],
    *,
    scores: dict[str, int | None],
    source_known_at: datetime,
    raw_sha256: str,
) -> int:
    applied = 0
    for side, opposite in (("home", "away"), ("away", "home")):
        stats = sides[side]
        row, mirror = rows[side], rows[opposite]
        goals = scores[side]
        fpl_goals = row["fpl"].get("goals_scored")
        zero_sot = (
            row["sdp"]["shots_on_target"] is None
            and (fpl_goals is None or fpl_goals == goals)
            and corroborated_zero_sot(stats, official_goals=goals, opponent_stats=sides[opposite])
        )
        total = _nonneg_int(stats, "totalScoringAtt")
        candidates = {
            "shots_on_target": zero_sot,
            "expected_goals_on_target": zero_sot,
            "shots_blocked": zero_sot
            and total is not None
            and _nonneg_int(stats, "shotOffTarget") == total,
            "shots_inside_box": corroborated_zero_ibox(stats),
        }
        for metric, proven in candidates.items():
            provider_field = CORRECTION_PROVIDER_FIELDS[metric]
            if (
                not proven
                or provider_field in stats
                or row["sdp"][metric] is not None
                or metric in row["display_corrections"]
                or (
                    metric == "shots_on_target"
                    and (
                        mirror["sdp"]["shots_on_target_allowed"] is not None
                        or "shots_on_target_allowed" in mirror["display_corrections"]
                    )
                )
            ):
                continue
            identity = f"{row['season']}-f{row['fixture']}-t{row['team_code']}"
            suffix = metric.replace("_", "-")
            public = {
                "correction_id": f"auto-{identity}-{suffix}",
                "value": 0,
                "evidence_class": AUTO_ZERO_EVIDENCE,
                "policy_recorded_at": _iso(AUTO_CORROBORATED_ZERO_POLICY_RECORDED_AT),
                "source_known_at": _iso(source_known_at),
                "provider_match_id": row["provider_match_id"],
                "provider_field": provider_field,
                "provider_field_state": "omitted",
                "raw_payload_sha256": raw_sha256,
                "corroboration": "shot_partition_and_zero_goals_v1",
                "subject_team_code": row["team_code"],
            }
            row["display_assumptions"].pop(metric, None)
            row["display_corrections"][metric] = {**public, "relation": "direct"}
            if metric == "shots_on_target":
                mirror["display_corrections"]["shots_on_target_allowed"] = {
                    **public,
                    "relation": "opponent_mirror",
                }
            applied += 1
    return applied


def _corrected_dashboard_valid(
    sides: dict[str, dict[str, Any]],
    rows: dict[str, dict[str, Any]],
    *,
    raw_sha256: str,
    cutoff: datetime,
) -> bool:
    """Validate effective dashboard data using confirmed values, never mutate raw/model data.

    Called only after the existing exact match/metadata/source checks and correction
    corroboration. Sparse-count assumptions do not satisfy this validation.
    """
    core_corrected = False
    if set(sides) != {"home", "away"} or set(rows) != set(sides):
        return False
    for side, stats in sides.items():
        effective = dict(stats)
        for correction in rows[side]["display_corrections"].values():
            if correction["relation"] != "direct":
                continue
            field = correction["provider_field"]
            if (
                correction["evidence_class"]
                not in {"owner_confirmed_display_correction", AUTO_ZERO_EVIDENCE}
                or correction["raw_payload_sha256"] != raw_sha256
                or correction["subject_team_code"] != rows[side]["team_code"]
                or correction["provider_match_id"] != rows[side]["provider_match_id"]
                or datetime.fromisoformat(
                    correction.get("owner_confirmation_recorded_at")
                    or correction["policy_recorded_at"]
                )
                > cutoff
                or field in effective
            ):
                return False
            effective[field] = correction["value"]
            core_corrected |= field in CORE_FIELDS
        try:
            checked_metrics(effective)
        except SdpHealthError:
            return False
    return core_corrected


def _omitted_zero_assumptions(
    stats: dict[str, Any],
    metrics: Sequence[SdpMetric],
    *,
    cutoff: datetime,
    source_known_at: datetime,
    provider_match_id: int,
    raw_payload_sha256: str,
) -> dict[str, dict[str, Any]]:
    """Mark raw omissions that the owner elects to view as sparse-count zeros."""
    if cutoff < OMITTED_ZERO_POLICY_RECORDED_AT:
        return {}
    assumptions: dict[str, dict[str, Any]] = {}
    for metric in metrics:
        if metric.local_field not in OMITTED_ZERO_DISPLAY_FIELDS:
            continue
        if any(field in stats for field in metric.provider_fields):
            continue
        assumptions[metric.local_field] = {
            "value": 0,
            "evidence_class": "owner_directed_omitted_count_assumption",
            "policy_recorded_at": _iso(OMITTED_ZERO_POLICY_RECORDED_AT),
            "source_known_at": _iso(source_known_at),
            "provider_match_id": provider_match_id,
            "provider_field": " | ".join(metric.provider_fields),
            "provider_field_state": "omitted",
            "raw_payload_sha256": raw_payload_sha256,
        }
    return assumptions


def metric_catalog() -> list[dict[str, Any]]:
    catalog: list[dict[str, Any]] = []
    for metric in [*load_sdp_metrics().metrics, OPEN_PLAY_GOALS]:
        catalog.append(
            {
                "key": metric.local_field,
                "label": metric.local_field.replace("_", " ").capitalize(),
                "group": metric.group,
                "source": "sdp",
                "scope": "team",
                "unit": "percent"
                if metric.type == "percent"
                else ("xg" if metric.local_field.startswith("expected_") else "count"),
                "aggregation": "mean" if metric.type == "percent" else "sum",
                "per90_denominator": None,
                "verified_semantics": metric.verified_semantics,
                "description": metric.description
                if metric.verified_semantics
                else ("Provider observation; not independently reconciled. " + metric.description),
                "provider_field": " | ".join(metric.provider_fields),
                "omitted_zero_display": metric.local_field in OMITTED_ZERO_DISPLAY_FIELDS,
            }
        )
    catalog[-1]["label"] = "Open-play goals"
    catalog.append(
        {
            **catalog[-1],
            "key": "set_piece_goals",
            "label": "Set-piece goals",
            "description": DESCRIPTION,
            "provider_field": None,
            "verified_semantics": True,
        }
    )
    for key, original in OPPONENT_METRICS.items():
        source = next(m for m in catalog if m["key"] == original)
        catalog.append(
            {
                **source,
                "key": key,
                "label": key.replace("_", " ").capitalize(),
                "group": "defence",
                "description": "Exact opponent observed value in the same fixture.",
                "provider_field": "opponent: " + source["provider_field"],
            }
        )
    for field in TEAM_FPL_FIELDS:
        catalog.append(
            {
                "key": field,
                "label": field.replace("_", " ").capitalize(),
                "group": "score",
                "source": "fpl",
                "scope": "team",
                "unit": "count",
                "aggregation": "sum",
                "per90_denominator": None,
                "verified_semantics": True,
                "description": "Official FPL fixture score for this exact home/away side.",
                "provider_field": "team_h_score / team_a_score",
                "omitted_zero_display": False,
            }
        )
    groups = {
        "minutes": "exposure",
        "starts": "exposure",
        "total_points_as_recorded": "FPL points",
        "expected_goals": "attack",
        "goals_scored": "attack",
        "expected_assists": "creation",
        "assists": "creation",
        "saves": "GK",
        "defensive_contribution": "defence",
        "clean_sheets": "defence",
        "goals_conceded": "defence",
        "expected_goals_conceded": "defence",
        "yellow_cards": "discipline",
        "red_cards": "discipline",
        "bonus": "FPL points",
        "bps": "FPL points",
    }
    for field in FPL_FIELDS:
        catalog.append(
            {
                "key": field,
                "label": field.replace("_", " ").capitalize(),
                "group": groups[field],
                "source": "fpl",
                "scope": "player",
                "unit": "xg" if field.startswith("expected_") else "count",
                "aggregation": "sum",
                "per90_denominator": None if field in {"minutes", "starts"} else "minutes_fpl",
                "verified_semantics": True,
                "description": "Observed FPL element-summary value, separate from SDP.",
                "provider_field": "total_points" if field == "total_points_as_recorded" else field,
                "omitted_zero_display": False,
            }
        )
    return catalog


def _base(
    *,
    season: str,
    gw: int,
    fixture: int,
    kickoff: datetime,
    team_code: int,
    opponent_code: int,
    was_home: bool,
    known_at: datetime,
    names: dict[tuple[str, int], tuple[str, str]],
    status: str = "FINAL",
) -> dict[str, Any]:
    team_name, short = names.get((season, team_code), (str(team_code), str(team_code)))
    opponent_name, opponent_short = names.get(
        (season, opponent_code), (str(opponent_code), str(opponent_code))
    )
    return {
        "season": season,
        "gw": gw,
        "fixture": fixture,
        "kickoff_time": _iso(kickoff),
        "team_code": team_code,
        "team_name": team_name,
        "team_short_name": short,
        "opponent_team_code": opponent_code,
        "opponent_name": opponent_name,
        "opponent_short_name": opponent_short,
        "was_home": was_home,
        "status": status,
        "known_at": _iso(known_at),
        "provider_match_id": None,
        "source_version": None,
    }


def _empty_player(base: dict[str, Any]) -> dict[str, Any]:
    return {
        **base,
        "code": None,
        "provider_player_id": None,
        "web_name": "Unknown",
        "position": None,
        "provider_position": None,
        "provider_sub_position": None,
        "started": None,
        "bench": None,
        "appeared": None,
        "minutes_sdp": None,
        "nominal_minutes_sdp": None,
        "minutes_fpl": None,
        "sdp": {},
        "fpl": dict.fromkeys(FPL_FIELDS),
    }


def _fpl_rows(
    con: duckdb.DuckDBPyConnection,
    season: str,
    cutoff: datetime,
    names: dict[tuple[str, int], tuple[str, str]],
    *,
    metadata_out: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]], datetime, list[dict[str, Any]]]:
    _, stamp, manifest_sha, payloads, sources = _raw_capture(con, season, cutoff)
    raw_bootstrap = payloads.get(("bootstrap-static", ""))
    if not isinstance(raw_bootstrap, dict) or any(
        not isinstance(raw_bootstrap.get(key), list) or not raw_bootstrap[key]
        for key in ("teams", "events", "elements")
    ):
        raise ValueError("incomplete FPL bootstrap")
    bootstrap = BootstrapStatic.model_validate(raw_bootstrap)
    teams = {team.id: team for team in bootstrap.teams}
    players = {player.id: player for player in bootstrap.elements}
    if (
        len(teams) != len(bootstrap.teams)
        or len(players) != len(bootstrap.elements)
        or len({p.code for p in players.values()}) != len(players)
        or len({t.code for t in teams.values()}) != len(teams)
        or any(t.code is None or t.code <= 0 for t in teams.values())
    ):
        raise ValueError("ambiguous FPL identity")
    supported = {p.id for p in players.values() if p.element_type in POSITION_BY_TYPE}
    raw_fixtures = payloads.get(("fixtures", ""))
    if not isinstance(raw_fixtures, list):
        raise ValueError("missing FPL fixture evidence")
    fixtures = [ApiFixture.model_validate(raw) for raw in raw_fixtures]
    skew = detect_season_skew(bootstrap, fixtures)
    if (
        not skew.is_consistent
        or skew.bootstrap_first_deadline is None
        or (skew.bootstrap_first_deadline.year != int(season[:4]))
    ):
        raise ValueError("FPL season mismatch")
    by_fixture = {fixture.id: fixture for fixture in fixtures}
    if len(by_fixture) != len(fixtures):
        raise ValueError("duplicate FPL fixture")
    for team in teams.values():
        assert team.code is not None
        names[season, team.code] = team.name, team.short_name
    fixture_rows: dict[int, dict[str, Any]] = {}
    raw_by_fixture = {raw["id"]: raw for raw in raw_fixtures}
    for scheduled in fixtures:
        if (
            scheduled.team_h == scheduled.team_a
            or scheduled.team_h not in teams
            or scheduled.team_a not in teams
        ):
            raise ValueError("invalid FPL scheduled sides")
        if (
            scheduled.kickoff_time is None
            or scheduled.kickoff_time >= min(stamp, cutoff)
            or not (scheduled.finished or scheduled.finished_provisional)
        ):
            continue
        if scheduled.event is None:
            raise ValueError("completed scheduled lacks GW")
        fixture_rows[scheduled.id] = {
            "gw": scheduled.event,
            "kickoff": scheduled.kickoff_time,
            "home": teams[scheduled.team_h].code,
            "away": teams[scheduled.team_a].code,
            "status": "FINAL" if scheduled.finished else "PROVISIONAL",
            "home_score": _number(raw_by_fixture[scheduled.id].get("team_h_score"), integer=True),
            "away_score": _number(raw_by_fixture[scheduled.id].get("team_a_score"), integer=True),
            "source_version": manifest_sha,
            "known_at": stamp,
        }
    gameweeks = [
        {
            "season": season,
            "gw": event.id,
            "finished": event.finished,
            "fixtures_total": sum(f.event == event.id for f in fixtures),
            "fixtures_completed": sum(
                f.event == event.id and f.id in fixture_rows for f in fixtures
            ),
            "source_known_at": _iso(stamp),
        }
        for event in sorted(bootstrap.events, key=lambda e: e.id)
    ]
    if metadata_out is not None:
        # Verified fixture evidence survives an optional player-summary failure.
        metadata_out.update(fixtures=fixture_rows, known_at=stamp, gameweeks=gameweeks)
    if {p for e, p in payloads if e == "element-summary"} != {str(p) for p in supported}:
        raise ValueError("incomplete FPL history population")
    conflicts = con.execute(
        """SELECT count(*) FROM (
        SELECT code FROM stg_live_player_version WHERE season=? AND known_at<=?
        GROUP BY code HAVING count(DISTINCT position)>1 OR count(DISTINCT element)>1
        UNION ALL SELECT element FROM stg_live_player_version WHERE season=? AND known_at<=?
        GROUP BY element HAVING count(DISTINCT code)>1)""",
        [season, stamp, season, stamp],
    ).fetchone()
    if conflicts is not None and conflicts[0]:
        raise ValueError("contradictory season-local player mapping")
    hashes = {(s["endpoint"], s["parameter"]): s["sha256"] for s in sources}
    result: list[dict[str, Any]] = []
    for element in sorted(supported):
        player = players[element]
        raw_summary = payloads["element-summary", str(element)]
        if not isinstance(raw_summary, dict) or not isinstance(raw_summary.get("history"), list):
            raise ValueError("missing history is not zero appearances")
        summary = ElementSummary.model_validate(raw_summary)
        seen: set[int] = set()
        for raw, observation in zip(raw_summary["history"], summary.history, strict=True):
            fixture = by_fixture.get(observation.fixture)
            if fixture is None or observation.fixture in seen or observation.element != element:
                raise ValueError("duplicate or unresolved player-fixture")
            seen.add(observation.fixture)
            if (
                observation.round != fixture.event
                or observation.kickoff_time != fixture.kickoff_time
                or observation.opponent_team
                != (fixture.team_a if observation.was_home else fixture.team_h)
                or not isinstance(raw.get("was_home"), bool)
            ):
                raise ValueError("contradictory fixture-time player identity")
            if fixture.id not in fixture_rows:
                continue
            side = fixture_rows[fixture.id]
            row = _empty_player(
                _base(
                    season=season,
                    gw=side["gw"],
                    fixture=fixture.id,
                    kickoff=side["kickoff"],
                    team_code=side["home"] if observation.was_home else side["away"],
                    opponent_code=side["away"] if observation.was_home else side["home"],
                    was_home=observation.was_home,
                    known_at=stamp,
                    names=names,
                    status=side["status"],
                )
            )
            metrics = {
                field: _number(
                    raw.get("total_points" if field == "total_points_as_recorded" else field),
                    integer=not field.startswith("expected_"),
                    signed=field in {"total_points_as_recorded", "bps"},
                )
                for field in FPL_FIELDS
            }
            if metrics["minutes"] is not None and metrics["minutes"] > 120:
                metrics["minutes"] = None
            if metrics["starts"] not in (0, 1, None):
                metrics["starts"] = None
            row.update(
                code=player.code,
                web_name=player.web_name,
                position=POSITION_BY_TYPE[player.element_type],
                minutes_fpl=metrics["minutes"],
                fpl=metrics,
                source_version=_version(manifest_sha, hashes["element-summary", str(element)]),
            )
            result.append(row)
    return result, fixture_rows, stamp, gameweeks


def _add_lineups(
    con: duckdb.DuckDBPyConnection,
    rows: list[dict[str, Any]],
    fixtures: dict[int, dict[str, Any]],
    *,
    season: str,
    cutoff: datetime,
    names: dict[tuple[str, int], tuple[str, str]],
) -> tuple[int, int]:
    crosswalk = {
        int(match): (int(fixture), datetime.fromisoformat(known))
        for match, fixture, known in con.execute(
            """SELECT sdp_match_id,fixture,CAST(resolved_at AS VARCHAR)
            FROM stg_pl_sdp_fixture_crosswalk
            WHERE season=? AND resolved_at<=? AND corroborated_kickoff AND corroborated_teams""",
            [season, cutoff],
        ).fetchall()
    }
    by_code = {(row["fixture"], row["code"]): row for row in rows}
    count = failures = 0
    for record in workload_at(con, cutoff):
        if record["season"] != season or record["competition"] != 8:
            continue
        mapped = crosswalk.get(record["provider_match_id"])
        if not record["valid"] or mapped is None or mapped[0] not in fixtures:
            failures += 1
            continue
        fixture, identity_known = mapped
        source = fixtures[fixture]
        stamp = max(datetime.fromisoformat(record["known_at"]), identity_known, source["known_at"])
        if stamp > cutoff or datetime.fromisoformat(record["kickoff_time"]) != source["kickoff"]:
            failures += 1
            continue
        pending: list[dict[str, Any]] = []
        seen: set[int] = set()
        seen_codes: set[int] = set()
        invalid = False
        for observed in record["rows"]:
            provider_id = observed["provider_player_id"]
            club = observed.get("team_code")
            code = observed.get("code")
            if provider_id in seen or club not in {source["home"], source["away"]}:
                invalid = True
                break
            seen.add(provider_id)
            if observed.get("identity_errors"):
                code = None
            if code is not None:
                if code in seen_codes:
                    invalid = True
                    break
                seen_codes.add(code)
            existing = by_code.get((fixture, code)) if code is not None else None
            if existing is not None and existing["team_code"] != club:
                invalid = True
                break
            row = (
                dict(existing)
                if existing
                else _empty_player(
                    _base(
                        season=season,
                        gw=source["gw"],
                        fixture=fixture,
                        kickoff=source["kickoff"],
                        team_code=club,
                        opponent_code=source["away"] if club == source["home"] else source["home"],
                        was_home=club == source["home"],
                        known_at=stamp,
                        names=names,
                        status=source["status"],
                    )
                )
            )
            raw_player = observed.get("raw_player", {})
            row.update(
                code=code,
                provider_player_id=provider_id,
                provider_match_id=record["provider_match_id"],
                provider_position=observed.get("provider_position"),
                provider_sub_position=raw_player.get("subPosition"),
                started=observed.get("started"),
                bench=observed.get("on_bench"),
                appeared=observed.get("appeared"),
                nominal_minutes_sdp=_number(observed.get("nominal_minutes")),
                known_at=_iso(max(stamp, datetime.fromisoformat(row["known_at"]))),
            )
            # Bind both public source versions without exposing internal payload/capture identities.
            row["source_version"] = _version(
                row["source_version"], record["version_id"], source["source_version"]
            )
            if existing is None:
                row["web_name"] = (
                    raw_player.get("knownName")
                    or " ".join(
                        str(raw_player.get(k, "")) for k in ("firstName", "lastName")
                    ).strip()
                    or "Unknown"
                )
            pending.append(row)
        if invalid:
            failures += 1
            continue
        for row in pending:
            key = (fixture, row["code"])
            existing = by_code.get(key) if row["code"] is not None else None
            if existing is None:
                rows.append(row)
            else:
                existing.update(row)
            count += 1
    return count, failures


def build_sdp_stats(
    con: duckdb.DuckDBPyConnection,
    *,
    as_of: datetime,
    season: str | None = None,
) -> dict[str, Any]:
    """Read cutoff-eligible observed sources; an invalid source remains visibly unavailable."""
    cutoff = AsOf(as_of).ts.astimezone(UTC)
    if cutoff > datetime.now(UTC):
        raise ValueError("descriptive export cutoff cannot be in the future")
    current = season or load_sources().current_season.season
    names = {
        (str(s), int(code)): (str(name), str(short))
        for s, code, name, short in con.execute(
            "SELECT season,team_code,team_name,short_name FROM mart_dim_team "
            "WHERE team_code IS NOT NULL"
        ).fetchall()
    }
    notes = [
        "Observed match statistics only. No predictions or player-role inference.",
        "Detailed SDP player statistics are not present in retained captures; "
        "FPL enrichment is labelled separately.",
        "SDP nominal participation intervals are not elapsed or FPL minutes "
        "and cannot be used for per90 rates.",
        "FINAL denotes an ended fixture; provider statistics and recorded FPL points "
        "may still be revised.",
    ]
    players: list[dict[str, Any]] = []
    fixtures: dict[int, dict[str, Any]] = {}
    gameweeks: list[dict[str, Any]] = []
    fpl_stamp: datetime | None = None
    frame: dict[str, Any] = {}
    try:
        players, fixtures, fpl_stamp, gameweeks = _fpl_rows(
            con, current, cutoff, names, metadata_out=frame
        )
    except (ValueError, KeyError, TypeError, duckdb.Error):
        notes.append(
            "Latest eligible FPL history failed completeness/identity validation; "
            "FPL enrichment is unavailable."
        )
    if frame:
        fixtures = frame["fixtures"]
        gameweeks = frame["gameweeks"]
    fixture_stamp = frame.get("known_at")
    state = load_sdp_state(con, cutoff=cutoff, season=current, corroborate_zero_sot=False)
    raw = raw_at(con, cutoff)
    raw_by_id = {r["payload_id"]: r for r in raw}
    metrics = [*load_sdp_metrics().metrics, OPEN_PLAY_GOALS]
    team_keys = [m.local_field for m in metrics] + list(OPPONENT_METRICS) + ["set_piece_goals"]
    teams: dict[tuple[str, int, int], dict[str, Any]] = {}
    partial_sources: dict[
        tuple[str, int],
        tuple[
            dict[str, dict[str, Any]],
            dict[str, dict[str, Any]],
            str,
            datetime,
            dict[str, int | None],
        ],
    ] = {}
    view = PointInTimeView(FeatureSource(con), AsOf(cutoff))
    metadata = view.observed_team_football(
        providers=["pl_sdp", "fpl_archive"],
        columns=[
            "season",
            "gw",
            "fixture",
            "kickoff_time",
            "team_code",
            "opponent_team_code",
            "was_home",
            "known_at",
        ],
    ).to_dicts()
    for row in metadata:
        if row["team_code"] is None or row["opponent_team_code"] is None or row["gw"] is None:
            continue
        key = (row["season"], row["fixture"], row["team_code"])
        teams[key] = {
            **_base(
                season=row["season"],
                gw=row["gw"],
                fixture=row["fixture"],
                kickoff=row["kickoff_time"],
                team_code=row["team_code"],
                opponent_code=row["opponent_team_code"],
                was_home=row["was_home"],
                known_at=row["known_at"],
                names=names,
                status="UNAVAILABLE",
            ),
            "sdp": dict.fromkeys(team_keys),
            "fpl": dict.fromkeys(TEAM_FPL_FIELDS),
            "display_corrections": {},
            "display_assumptions": {},
        }
    for fixture, row in fixtures.items():
        for home in (True, False):
            code = row["home"] if home else row["away"]
            teams[current, fixture, code] = {
                **_base(
                    season=current,
                    gw=row["gw"],
                    fixture=fixture,
                    kickoff=row["kickoff"],
                    team_code=code,
                    opponent_code=row["away"] if home else row["home"],
                    was_home=home,
                    known_at=fixture_stamp or cutoff,
                    names=names,
                    status="UNAVAILABLE",
                ),
                "sdp": dict.fromkeys(team_keys),
                "fpl": dict.fromkeys(TEAM_FPL_FIELDS),
                "display_corrections": {},
                "display_assumptions": {},
            }
    for fixture, source in fixtures.items():
        for home in (True, False):
            code = source["home"] if home else source["away"]
            teams[current, fixture, code]["fpl"] = {
                "goals_scored": source["home_score"] if home else source["away_score"],
                "goals_conceded": source["away_score"] if home else source["home_score"],
            }
            teams[current, fixture, code]["source_version"] = source["source_version"]
    current_goal_sources: dict[tuple[str, int, int], dict[str, Any]] = {}
    if state.global_failure is None:
        for observed in state.rows:
            source = raw_by_id[observed.provenance["payload_id"]]
            if observed.season == current:
                current_goal_sources[observed.key] = source
            parsed = parse_team_stats(
                json.loads(source["body"]), match_id=observed.provenance["provider_match_id"]
            )
            side = next(p for p in parsed if p.side == ("home" if observed.was_home else "away"))
            opponent = next(p for p in parsed if p.side != side.side)
            measured = {
                "set_piece_goals": None,
                **{m.local_field: metric_value(dict(side.stats), m) for m in metrics},
            }
            for metric_key, original in OPPONENT_METRICS.items():
                metric = next(m for m in metrics if m.local_field == original)
                measured[metric_key] = metric_value(dict(opponent.stats), metric)
            previous = teams.get(observed.key)
            known = datetime.fromisoformat(observed.provenance["known_at"])
            if previous is not None:
                known = max(known, datetime.fromisoformat(previous["known_at"]))
            teams[observed.key] = {
                **_base(
                    season=observed.season,
                    gw=observed.gw,
                    fixture=observed.fixture,
                    kickoff=observed.kickoff,
                    team_code=observed.team_code,
                    opponent_code=observed.opponent_team_code,
                    was_home=observed.was_home,
                    known_at=known,
                    names=names,
                ),
                "sdp": measured,
                "fpl": previous["fpl"] if previous is not None else dict.fromkeys(TEAM_FPL_FIELDS),
                "display_corrections": {},
                "display_assumptions": _omitted_zero_assumptions(
                    dict(side.stats),
                    metrics,
                    cutoff=cutoff,
                    source_known_at=source["fetched_at"],
                    provider_match_id=observed.provenance["provider_match_id"],
                    raw_payload_sha256=source["sha256"],
                ),
                "provider_match_id": observed.provenance["provider_match_id"],
                "source_version": _version(
                    source["sha256"],
                    observed.provenance["match_metadata_sha256"],
                    previous["source_version"] if previous is not None else None,
                ),
            }
        # Recover measured cells independently of whole-match core completeness.
        # Historical identity comes from the retained PIT-normalized pair, never
        # names, FPL pulse_id, or a retrospectively backdated staging crosswalk.
        historical_pairs: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for source_row in view.observed_team_football(
            providers=["pl_sdp"],
            columns=[
                "season",
                "fixture",
                "kickoff_time",
                "team_code",
                "opponent_team_code",
                "was_home",
                "sdp_match_id",
                "capture_id",
                "payload_sha256",
                "known_at",
            ],
        ).to_dicts():
            fixture_key = (source_row["season"], source_row["fixture"])
            if (
                fixture_key[0] != current
                and state.failures.get(fixture_key) == "SDP_INCOMPLETE_FALLBACK"
            ):
                historical_pairs.setdefault(fixture_key, []).append(source_row)
        partial_fixtures = {(current, fixture): official for fixture, official in fixtures.items()}
        for fixture_key, observed_pair in historical_pairs.items():
            if len(observed_pair) == 2 and {s["was_home"] for s in observed_pair} == {True, False}:
                home_row, away_row = sorted(observed_pair, key=lambda s: not s["was_home"])
                if all(
                    (fixture_key[0], fixture_key[1], s["team_code"]) in teams for s in observed_pair
                ):
                    partial_fixtures[fixture_key] = {
                        "home": home_row["team_code"],
                        "away": away_row["team_code"],
                        "kickoff": home_row["kickoff_time"],
                    }
        for (match_season, fixture), official in partial_fixtures.items():
            failure = state.failures.get((match_season, fixture))
            quarantine_xgot = failure == "SDP_SCHEMA_FALLBACK"
            if failure != "SDP_INCOMPLETE_FALLBACK" and not quarantine_xgot:
                continue
            partial = _partial_current_stats(
                con,
                raw,
                season=match_season,
                fixture=fixture,
                official=official,
                cutoff=cutoff,
                observed_pair=historical_pairs.get((match_season, fixture)),
                quarantine_zero_sot_xgot=quarantine_xgot,
            )
            if partial is None:
                continue
            if quarantine_xgot:
                notes.append(
                    f"{match_season} fixture {fixture}: positive xGOT contradicting explicit "
                    "zero SOT is withheld, not replaced with zero. Other match cells passed "
                    "separate source/identity, official-score and remaining-metric checks. "
                    "Provider health and forecast fallback are unchanged."
                )
            sides, known, version, provider_match_id, stats_sha256, scores = partial
            pair = {side: teams[match_season, fixture, official[side]] for side in sides}
            if match_season == current or cutoff >= AUTO_CORROBORATED_ZERO_POLICY_RECORDED_AT:
                partial_sources[match_season, fixture] = (sides, pair, stats_sha256, known, scores)
            for side_label, stats in sides.items():
                row = pair[side_label]
                opposite = sides["away" if side_label == "home" else "home"]
                row["sdp"] = {
                    "set_piece_goals": None,
                    **{m.local_field: metric_value(stats, m) for m in metrics},
                }
                for metric_key, original in OPPONENT_METRICS.items():
                    metric = next(m for m in metrics if m.local_field == original)
                    row["sdp"][metric_key] = metric_value(opposite, metric)
                row["known_at"] = _iso(max(known, datetime.fromisoformat(row["known_at"])))
                row["provider_match_id"] = provider_match_id
                row["source_version"] = _version(version, row["source_version"])
                row["display_assumptions"] = _omitted_zero_assumptions(
                    stats,
                    metrics,
                    cutoff=cutoff,
                    source_known_at=known,
                    provider_match_id=provider_match_id,
                    raw_payload_sha256=stats_sha256,
                )
    fpl_count = len(players)
    lineup_count, lineup_failures = _add_lineups(
        con,
        players,
        fixtures,
        season=current,
        cutoff=cutoff,
        names=names,
    )
    display_corrections = _apply_display_corrections(
        con,
        cutoff=cutoff,
        season=current,
        fixtures=fixtures,
        players=players,
        teams=teams,
        raw=raw,
    )
    for row in teams.values():
        row["dashboard_status"] = (
            "INCOMPLETE" if row["status"] == "UNAVAILABLE" else "PROVIDER_VALID"
        )
    automatic = 0
    automatic_enabled = cutoff >= AUTO_CORROBORATED_ZERO_POLICY_RECORDED_AT
    for sides, pair, stats_sha256, known, scores in partial_sources.values():
        owner_valid = _corrected_dashboard_valid(
            sides, pair, raw_sha256=stats_sha256, cutoff=cutoff
        )
        added = 0
        if automatic_enabled:
            added = _apply_automatic_display_corrections(
                sides, pair, scores=scores, source_known_at=known, raw_sha256=stats_sha256
            )
            automatic += added
        if owner_valid:
            status = "OWNER_CONFIRMED_VALID"
        elif added and _corrected_dashboard_valid(
            sides, pair, raw_sha256=stats_sha256, cutoff=cutoff
        ):
            status = "CORROBORATED_VALID"
        else:
            continue
        for row in pair.values():
            row["dashboard_status"] = status
    team_rows = [teams[k] for k in sorted(teams)]
    apply_goal_patterns(team_rows, raw)
    for row in team_rows:
        goal_source = current_goal_sources.get((row["season"], row["fixture"], row["team_code"]))
        if goal_source is not None:
            apply_source_goal_pattern(row, goal_source, interpreted_at=cutoff)
    notes.append(
        "Goal patterns retain exact pinned match audits where valid. Other current-season "
        "validated match sources use explicit open-play, penalty, direct free-kick and "
        "opponent own-goal counts, auto-classifying remaining non-open-play residuals as "
        "set pieces. Source corrections are reinterpreted at each export; old audits are "
        "never carried over to revised payloads. This is display-only accounting."
    )
    notes.extend(apply_team_xg_supplements(con, team_rows, cutoff=cutoff, current=current))
    notes.append(
        "Marked FPL xG supplements sum every recorded player (including GK) with measured xG "
        "and eleven explicit starters; xGA uses the opponent sum. Archive ingestion receipts "
        "establish actual capture time, not historical deadline availability. This is descriptive "
        "retrospective evidence; raw SDP and provider core validity are unchanged. "
        "Archive coverage does not independently prove that every substitute was recorded. "
        "SDP and rounded FPL player xG totals may differ; comparisons can contain both sources."
    )
    players.sort(
        key=lambda r: (r["season"], r["fixture"], r["code"] or 0, r["provider_player_id"] or 0)
    )
    failures = len(
        {
            (r["season"], r["fixture"])
            for r in team_rows
            if (
                r["dashboard_status"] == "INCOMPLETE"
                if automatic_enabled
                else r["status"] == "UNAVAILABLE"
            )
        }
    )
    valid = sum(r["status"] != "UNAVAILABLE" for r in team_rows)
    latest_sdp = max((r["fetched_at"] for r in raw), default=None)
    if failures:
        notes.append(
            f"{failures} fixture(s) lack valid complete SDP core evidence; "
            "UNAVAILABLE labels core health. Individually measured match cells "
            "can be displayed after separate raw/identity checks; raw omitted fields stay NULL."
        )
    if lineup_failures:
        notes.append(
            f"{lineup_failures} retained lineup bundle(s) failed identity/source validation."
        )
    if display_corrections:
        notes.append(
            f"{display_corrections} owner-confirmed display correction(s) are shown separately; "
            "raw provider fields remain missing and SDP core validity is unchanged."
        )
    if automatic:
        notes.append(
            f"{automatic} omitted shot metrics have deductively corroborated display zeros. "
            "Raw provider cells remain NULL."
        )
    display_assumptions = sum(len(row["display_assumptions"]) for row in team_rows)
    if display_assumptions:
        notes.append(
            f"{display_assumptions} omitted sparse-count cell(s) are shown as owner-directed "
            "display assumptions. Raw values remain NULL and provider core validity is unchanged."
        )
    document = {
        "schema": SCHEMA,
        "json_schema_version": 8,
        "as_of": _iso(cutoff),
        "source_status": {
            "team_stats": "UNAVAILABLE" if not valid else "PARTIAL" if failures else "AVAILABLE",
            "player_stats": "UNAVAILABLE",
            "player_lineups": "UNAVAILABLE" if not lineup_count else "PARTIAL",
            "fpl_enrichment": "AVAILABLE" if fpl_stamp is not None else "UNAVAILABLE",
            "latest_sdp_known_at": _iso(latest_sdp) if latest_sdp else None,
            "latest_fpl_known_at": _iso(fixture_stamp) if fixture_stamp else None,
            "latest_completed_kickoff": max((r["kickoff_time"] for r in team_rows), default=None),
            "notes": notes,
        },
        "coverage": {
            "team_matches": len(team_rows),
            "player_matches": len(players),
            "sdp_lineup_player_matches": lineup_count,
            "fpl_player_matches": fpl_count,
            "team_failures": failures,
            "unmapped_players": sum(r["code"] is None for r in players),
            "seasons": sorted({r["season"] for r in team_rows + players}),
        },
        "metrics": metric_catalog(),
        "gameweeks": gameweeks,
        "team_matches": team_rows,
        "player_matches": players,
    }
    validate_sdp_stats(document)
    return document


LEGACY_FOULS_PROVIDER_FIELD: Final[str] = "fk_foul_lost | fkFoulLost | fouls | total_fouls_conceded"


def validate_sdp_stats(document: dict[str, Any]) -> None:
    """Strict public allowlist: no PMFs, private capture identities, paths or source bodies."""
    if (
        set(document)
        != {
            "schema",
            "json_schema_version",
            "as_of",
            "source_status",
            "coverage",
            "metrics",
            "team_matches",
            "player_matches",
            "gameweeks",
        }
        or document["schema"] != SCHEMA
        or document["json_schema_version"] not in (3, 4, 5, 6, 7, 8)
    ):
        raise ValueError("invalid SDP sidecar envelope")
    cutoff = AsOf(datetime.fromisoformat(document["as_of"])).ts
    if (
        set(document["source_status"]) != STATUS_FIELDS
        or set(document["coverage"]) != COVERAGE_FIELDS
    ):
        raise ValueError("invalid SDP sidecar status/coverage")
    current_metrics = metric_catalog()
    legacy_catalogs = [
        current_metrics,
        [
            {**metric, "description": LEGACY_DESCRIPTION}
            if metric["key"] == "set_piece_goals"
            else metric
            for metric in current_metrics
        ],
        [
            {
                **metric,
                "description": (
                    LEGACY_DESCRIPTION
                    if metric["key"] == "set_piece_goals"
                    else metric["description"]
                ),
                "provider_field": (
                    LEGACY_FOULS_PROVIDER_FIELD
                    if metric["key"] == "fouls"
                    else metric["provider_field"]
                ),
            }
            for metric in current_metrics
        ],
        [
            {
                **metric,
                "provider_field": (
                    LEGACY_FOULS_PROVIDER_FIELD
                    if metric["key"] == "fouls"
                    else metric["provider_field"]
                ),
            }
            for metric in current_metrics
        ],
    ]
    if document["metrics"] not in legacy_catalogs:
        raise ValueError("metric catalog differs from the observed-source contract")
    for field in ("team_stats", "player_stats", "player_lineups", "fpl_enrichment"):
        if document["source_status"][field] not in {"AVAILABLE", "PARTIAL", "UNAVAILABLE"}:
            raise ValueError("invalid source availability")
    for field in ("latest_sdp_known_at", "latest_fpl_known_at", "latest_completed_kickoff"):
        stamp = document["source_status"][field]
        if stamp is not None and AsOf(datetime.fromisoformat(stamp)).ts > cutoff:
            raise ValueError("future-known source status")
    for field in COVERAGE_FIELDS - {"seasons"}:
        count = document["coverage"][field]
        if type(count) is not int or count < 0:
            raise ValueError("invalid coverage count")
    team_fields = (
        {m.local_field for m in load_sdp_metrics().metrics}
        | set(OPPONENT_METRICS)
        | {"open_play_goals", "set_piece_goals"}
    )
    for gw in document["gameweeks"]:
        if set(gw) != {
            "season",
            "gw",
            "finished",
            "fixtures_total",
            "fixtures_completed",
            "source_known_at",
        }:
            raise ValueError("invalid gameweek completeness witness")
        if (
            not isinstance(gw["finished"], bool)
            or not 0 <= gw["fixtures_completed"] <= gw["fixtures_total"]
        ):
            raise ValueError("invalid gameweek completeness")
        if datetime.fromisoformat(gw["source_known_at"]) > cutoff:
            raise ValueError("future-known gameweek completeness")
    correction_rows: dict[str, list[tuple[dict[str, Any], str, dict[str, Any]]]] = {}
    for scope in ("team", "player"):
        seen: set[tuple[Any, ...]] = set()
        for row in document[f"{scope}_matches"]:
            fields = COMMON | (TEAM_FIELDS if scope == "team" else PLAYER_FIELDS)
            if scope == "team" and document["json_schema_version"] >= 5:
                fields = fields | {"dashboard_status"}
            if scope == "team" and document["json_schema_version"] >= 6:
                fields = fields | {"display_supplements"}
            if scope == "team" and document["json_schema_version"] >= 7:
                fields = fields | {"goal_patterns"}
                validate_goal_patterns(row)
                pattern = row["goal_patterns"]
                if pattern is not None and pattern["method"] == "source_goal_accounting_v1":
                    if document["json_schema_version"] < 8 or datetime.fromisoformat(
                        pattern["interpreted_at"]
                    ) > datetime.fromisoformat(document["as_of"]):
                        raise ValueError("invalid goal-pattern interpretation version or time")
            if set(row) != fields:
                raise ValueError("unexpected public observed-row field")
            if row["status"] not in {"FINAL", "PROVISIONAL", "UNAVAILABLE"}:
                raise ValueError("unknown observed-row status")
            if scope == "team" and document["json_schema_version"] >= 6:
                supplements = row["display_supplements"]
                if not isinstance(supplements, dict):
                    raise ValueError("invalid FPL display supplements")
                for metric, supplement in supplements.items():
                    parsed = FplXgSupplement.model_validate(supplement)
                    opponent = metric == "expected_goals_allowed"
                    if (
                        metric not in {"expected_goals", "expected_goals_allowed"}
                        or row["sdp"].get(metric) is not None
                        or parsed.season != row["season"]
                        or parsed.fixture != row["fixture"]
                        or parsed.gw != row["gw"]
                        or parsed.subject_team_code
                        != row["opponent_team_code" if opponent else "team_code"]
                        or parsed.opponent_team_code
                        != row["team_code" if opponent else "opponent_team_code"]
                        or parsed.was_home != (not row["was_home"] if opponent else row["was_home"])
                        or AsOf(datetime.fromisoformat(parsed.kickoff_time)).ts
                        != datetime.fromisoformat(row["kickoff_time"])
                        or not datetime.fromisoformat(row["kickoff_time"])
                        <= AsOf(datetime.fromisoformat(parsed.source_known_at)).ts
                        <= min(cutoff, datetime.fromisoformat(row["known_at"]))
                        or parsed.appeared_players > parsed.player_rows
                        or set(parsed.source_sha256) != set(TABLES)
                        or any(
                            not re.fullmatch(r"[0-9a-f]{64}", h)
                            for h in parsed.source_sha256.values()
                        )
                    ):
                        raise ValueError("FPL supplement source/identity mismatch")
            if scope == "team" and document["json_schema_version"] >= 5:
                allowed = (
                    {"INCOMPLETE", "OWNER_CONFIRMED_VALID", "CORROBORATED_VALID"}
                    if row["status"] == "UNAVAILABLE"
                    else {"PROVIDER_VALID"}
                )
                if row["dashboard_status"] not in allowed:
                    raise ValueError("dashboard status contradicts provider status")
            for field in ("gw", "fixture", "team_code", "opponent_team_code"):
                if type(row[field]) is not int or row[field] <= 0:
                    raise ValueError("invalid observed numeric identity")
            for field in ("provider_match_id",) + (
                ("code", "provider_player_id") if scope == "player" else ()
            ):
                if row[field] is not None and (type(row[field]) is not int or row[field] <= 0):
                    raise ValueError("invalid provider/player identity")
            if row["source_version"] is not None and not re.fullmatch(
                "[0-9a-f]{64}", row["source_version"]
            ):
                raise ValueError("invalid opaque source version")
            if (
                datetime.fromisoformat(row["known_at"]) > cutoff
                or datetime.fromisoformat(row["kickoff_time"]) >= cutoff
            ):
                raise ValueError("future-known observed row")
            if (
                not isinstance(row["was_home"], bool)
                or row["team_code"] == row["opponent_team_code"]
            ):
                raise ValueError("invalid observed fixture identity")
            key = (
                row["season"],
                row["fixture"],
                row["team_code"]
                if scope == "team"
                else (
                    ("fpl", row["code"])
                    if row["code"] is not None
                    else ("sdp", row["provider_player_id"])
                ),
            )
            if key in seen:
                raise ValueError("duplicate observed identity")
            seen.add(key)
            if set(row["sdp"]) != (team_fields if scope == "team" else set()):
                raise ValueError("unexpected SDP metric/player allocation")
            if scope == "team" and row["sdp"]["set_piece_goals"] is not None:
                raise ValueError("set-piece goal classification is unavailable")
            if scope == "player" and (
                set(row["fpl"]) != set(FPL_FIELDS)
                or row["minutes_sdp"] is not None
                or row["minutes_fpl"] != row["fpl"]["minutes"]
            ):
                raise ValueError("invalid player metric source or denominator")
            if scope == "player":
                if row["position"] not in {None, "GK", "DEF", "MID", "FWD"}:
                    raise ValueError("invalid FPL registered position")
                for field in ("started", "bench", "appeared"):
                    if row[field] is not None and type(row[field]) is not bool:
                        raise ValueError("invalid observed membership marker")
            if scope == "team":
                if (
                    set(row["fpl"]) != set(TEAM_FPL_FIELDS)
                    or not isinstance(row["display_corrections"], dict)
                    or not isinstance(row["display_assumptions"], dict)
                ):
                    raise ValueError("invalid team FPL/display source")
                for metric, assumption in row["display_assumptions"].items():
                    if (
                        metric not in OMITTED_ZERO_DISPLAY_FIELDS
                        or not isinstance(assumption, dict)
                        or set(assumption) != DISPLAY_ASSUMPTION_FIELDS
                        or assumption["value"] != 0
                        or assumption["evidence_class"] != "owner_directed_omitted_count_assumption"
                        or assumption["provider_field_state"] != "omitted"
                        or assumption["provider_match_id"] != row["provider_match_id"]
                        or not isinstance(assumption["provider_field"], str)
                        or not assumption["provider_field"]
                        or not re.fullmatch(r"[0-9a-f]{64}", assumption["raw_payload_sha256"])
                        or row["sdp"][metric] is not None
                        or metric in row["display_corrections"]
                    ):
                        raise ValueError("invalid omitted-count display assumption")
                    source_known = AsOf(datetime.fromisoformat(assumption["source_known_at"])).ts
                    policy_recorded = AsOf(
                        datetime.fromisoformat(assumption["policy_recorded_at"])
                    ).ts
                    if (
                        source_known > cutoff
                        or policy_recorded != OMITTED_ZERO_POLICY_RECORDED_AT
                        or policy_recorded > cutoff
                    ):
                        raise ValueError("future or contradictory display assumption")
                for metric, correction in row["display_corrections"].items():
                    auto = (
                        isinstance(correction, dict)
                        and correction.get("evidence_class") == AUTO_ZERO_EVIDENCE
                    )
                    if (
                        metric not in CORRECTION_PROVIDER_FIELDS
                        or (metric == "shots_inside_box" and not auto)
                        or (
                            metric == "expected_goals_on_target"
                            and document["json_schema_version"] < 4
                        )
                        or not isinstance(correction, dict)
                        or set(correction)
                        != (AUTO_DISPLAY_CORRECTION_FIELDS if auto else DISPLAY_CORRECTION_FIELDS)
                        or correction["value"] != 0
                        or (
                            not auto
                            and correction["evidence_class"] != "owner_confirmed_display_correction"
                        )
                        or correction["provider_field"] != CORRECTION_PROVIDER_FIELDS[metric]
                        or (auto and correction["provider_match_id"] != row["provider_match_id"])
                        or correction["provider_field_state"] != "omitted"
                        or correction["corroboration"]
                        != (
                            "shot_partition_and_zero_goals_v1"
                            if auto
                            else "owner_confirmed_xgot_with_corroborated_zero_sot"
                            if metric == "expected_goals_on_target"
                            else "shot_accounting_and_fpl_goalkeeper_proxy_zero"
                        )
                        or not re.fullmatch(r"[a-z0-9-]+", correction["correction_id"])
                        or not re.fullmatch(r"[0-9a-f]{64}", correction["raw_payload_sha256"])
                        or type(correction["provider_match_id"]) is not int
                        or correction["provider_match_id"] <= 0
                        or type(correction["subject_team_code"]) is not int
                        or correction["subject_team_code"] <= 0
                        or row["sdp"][metric] is not None
                        or row["status"] != "UNAVAILABLE"
                    ):
                        raise ValueError("invalid display correction provenance")
                    source_known = AsOf(datetime.fromisoformat(correction["source_known_at"])).ts
                    confirmed = AsOf(
                        datetime.fromisoformat(
                            correction[
                                "policy_recorded_at" if auto else "owner_confirmation_recorded_at"
                            ]
                        )
                    ).ts
                    latest_source = (
                        AsOf(datetime.fromisoformat(row["known_at"])).ts if auto else confirmed
                    )
                    if (
                        source_known > latest_source
                        or confirmed > cutoff
                        or (auto and confirmed != AUTO_CORROBORATED_ZERO_POLICY_RECORDED_AT)
                    ):
                        raise ValueError("future or contradictory display correction")
                    if metric != "shots_on_target_allowed":
                        valid_relation = (
                            correction["relation"] == "direct"
                            and row["team_code"] == correction["subject_team_code"]
                        )
                    else:
                        valid_relation = (
                            correction["relation"] == "opponent_mirror"
                            and row["opponent_team_code"] == correction["subject_team_code"]
                        )
                    if not valid_relation:
                        raise ValueError("display correction relation contradicts row identity")
                    correction_rows.setdefault(correction["correction_id"], []).append(
                        (row, metric, correction)
                    )
            for source in ("sdp", "fpl"):
                for value in row[source].values():
                    if value is not None and (
                        isinstance(value, bool)
                        or not isinstance(value, (float, int))
                        or not math.isfinite(value)
                    ):
                        raise ValueError("non-finite/non-numeric observed metric")
    if document["json_schema_version"] >= 5:
        pairs: dict[tuple[str, int], list[dict[str, Any]]] = {}
        core_keys = {
            field: next(
                m.local_field for m in load_sdp_metrics().metrics if field in m.provider_fields
            )
            for field in CORE_FIELDS
        }
        for row in document["team_matches"]:
            if row["dashboard_status"] in {"OWNER_CONFIRMED_VALID", "CORROBORATED_VALID"}:
                pairs.setdefault((row["season"], row["fixture"]), []).append(row)
                effective = {field: row["sdp"][key] for field, key in core_keys.items()}
                for c in row["display_corrections"].values():
                    if c["relation"] == "direct" and c["provider_field"] in CORE_FIELDS:
                        effective[c["provider_field"]] = c["value"]
                try:
                    checked_metrics(effective)
                except SdpHealthError as error:
                    raise ValueError("corrected dashboard core remains invalid") from error
        for pair in pairs.values():
            if (
                len(pair) != 2
                or pair[0]["dashboard_status"] != pair[1]["dashboard_status"]
                or pair[0]["team_code"] != pair[1]["opponent_team_code"]
                or pair[1]["team_code"] != pair[0]["opponent_team_code"]
                or not any(
                    c["relation"] == "direct"
                    and c["provider_field"] in CORE_FIELDS
                    and c["evidence_class"]
                    == (
                        AUTO_ZERO_EVIDENCE
                        if pair[0]["dashboard_status"] == "CORROBORATED_VALID"
                        else "owner_confirmed_display_correction"
                    )
                    for row in pair
                    for c in row["display_corrections"].values()
                )
            ):
                raise ValueError("corrected dashboard fixture lacks paired correction evidence")
    for entries in correction_rows.values():
        # Blocked attacking attempts are not the opponent's defensive block count.
        if len(entries) == 1 and entries[0][1] in {
            "shots_blocked",
            "expected_goals_on_target",
            "shots_inside_box",
        }:
            continue
        if len(entries) != 2 or {entry[1] for entry in entries} != {
            "shots_on_target",
            "shots_on_target_allowed",
        }:
            raise ValueError("display correction lacks an exact opponent mirror")
        direct = next(entry for entry in entries if entry[1] == "shots_on_target")
        mirror = next(entry for entry in entries if entry[1] == "shots_on_target_allowed")
        if (
            direct[0]["season"] != mirror[0]["season"]
            or direct[0]["fixture"] != mirror[0]["fixture"]
            or direct[0]["team_code"] != mirror[0]["opponent_team_code"]
            or direct[0]["opponent_team_code"] != mirror[0]["team_code"]
            or {key: value for key, value in direct[2].items() if key != "relation"}
            != {key: value for key, value in mirror[2].items() if key != "relation"}
        ):
            raise ValueError("display correction mirror provenance differs")

    public_urls = public_evidence_urls()

    def check_strings(value: Any) -> None:
        if isinstance(value, dict):
            for child in value.values():
                check_strings(child)
        elif isinstance(value, list):
            for child in value:
                check_strings(child)
        elif (
            isinstance(value, str)
            and value not in public_urls
            and re.search(r"(?i)([a-z]:[/\\]|https?://|file://|\\\\)", value)
        ):
            raise ValueError("public observed data contains a path or URL")

    check_strings(document)
    json.dumps(document, allow_nan=False)


def sdp_stats_bytes(document: dict[str, Any]) -> bytes:
    validate_sdp_stats(document)
    return (
        json.dumps(
            document, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
        + "\n"
    ).encode("utf-8")


def export_sdp_stats(db: Path, output_file: Path, *, as_of: datetime) -> dict[str, Any]:
    if output_file.exists():
        raise ValueError("SDP export already exists; use a new immutable output path")
    con = duckdb.connect(str(db), read_only=True)
    try:
        document = build_sdp_stats(con, as_of=as_of)
    finally:
        con.close()
    body = sdp_stats_bytes(document)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    publish_bytes(output_file, body)
    return {
        "schema": SCHEMA,
        "sha256": hashlib.sha256(body).hexdigest(),
        "byte_count": len(body),
        "as_of": document["as_of"],
        "coverage": document["coverage"],
        "source_status": document["source_status"],
    }
