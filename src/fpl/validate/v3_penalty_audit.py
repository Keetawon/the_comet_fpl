"""Describe original V3 penalty evidence without fitting or changing the forecast."""

import hashlib
import json
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from fpl.storage.v3_penalty_evidence import resolve_v3_penalty_evidence
from fpl.validate.prospective_player_history import load_player_history
from fpl.validate.v3_evidence_input import read_evidence_forecast

type Row = dict[str, Any]


class AuditInputError(ValueError):
    """A fixed message safe for console display."""


def _source_state(path: Path) -> tuple[int, ...]:
    if not path.is_file() or Path(str(path) + ".wal").exists():
        raise AuditInputError("require a checkpointed database")
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def audit_penalties(forecast: bytes, database: Path) -> Row:
    manifest = read_evidence_forecast(forecast).manifest
    modes = manifest.component_modes
    if (
        modes.get("forecast_role") != "primary"
        or modes.get("player_components.model") != "comet_v3_full_engine"
    ):
        raise AuditInputError("expected a primary V3 forecast")
    if manifest.live_inputs.bootstrap_known_at > manifest.as_of:
        raise AuditInputError("forecast bootstrap is later than the cutoff")
    database = database.resolve(strict=True)
    state = _source_state(database)
    with database.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256")
    if digest.hexdigest() != manifest.database_sha256:
        raise AuditInputError("database digest mismatch")
    if state != _source_state(database):
        raise AuditInputError("database changed during hashing")
    with duckdb.connect(
        str(database), read_only=True, config={"enable_external_access": "false"}
    ) as con:
        con.execute("SET TimeZone='UTC'")
        report = _report(con, manifest.season, manifest.as_of)
    if state != _source_state(database):
        raise AuditInputError("database changed during audit")
    report.update(
        audit_version="v3.1-penalties",
        season=manifest.season,
        as_of=manifest.as_of,
        forecast_sha256=hashlib.sha256(forecast).hexdigest(),
        database_sha256=digest.hexdigest(),
        forecast_role=modes["forecast_role"],
        player_model=modes["player_components.model"],
    )
    return dict(json.loads(json.dumps(report, default=datetime.isoformat, allow_nan=False)))


def _schedule(con: duckdb.DuckDBPyConnection, season: str, cutoff: datetime) -> dict[int, Row]:
    rows = con.execute(
        """
        WITH fixtures AS (
            SELECT fixture,gw,kickoff_time,team_h,team_a,finished,finished_provisional,
                   known_at,capture_id,
                   CASE WHEN kickoff_time<? AND finished THEN team_h_score END AS team_h_score,
                   CASE WHEN kickoff_time<? AND finished THEN team_a_score END AS team_a_score
            FROM stg_live_fixture_version WHERE season=? AND known_at<=?
            QUALIFY row_number() OVER (
                PARTITION BY season,fixture ORDER BY known_at DESC,capture_id DESC
            )=1
        ), teams AS (
            SELECT team_id,team_code FROM stg_live_team_version WHERE season=? AND known_at<=?
            QUALIFY row_number() OVER (
                PARTITION BY season,team_id ORDER BY known_at DESC,capture_id DESC
            )=1
        ), unique_teams AS (
            SELECT * FROM teams QUALIFY count(*) OVER (PARTITION BY team_code)=1
        )
        SELECT f.*,h.team_code AS home_code,a.team_code AS away_code
        FROM fixtures f LEFT JOIN unique_teams h ON h.team_id=f.team_h
                        LEFT JOIN unique_teams a ON a.team_id=f.team_a
    """,
        [cutoff, cutoff, season, cutoff, season, cutoff],
    ).pl()
    return {r["fixture"]: r for r in rows.iter_rows(named=True)}


def _exclude(f: Row, rows: list[Row], cutoff: datetime) -> str | None:
    if f["kickoff_time"] is None or f["kickoff_time"] >= cutoff:
        return "future_or_unscheduled"
    if f["finished"] is not True:
        return "provisional" if f["finished_provisional"] else "not_final"
    if f.get("invalid_live_kickoff"):
        return "live_kickoff_mismatch"
    if f.get("missing_minutes"):
        return "incomplete_live_history"
    if not rows:
        return "missing_history"
    if f.get("history_codes", []) != sorted(r["code"] for r in rows):
        return "live_player_mismatch"
    if not all((f[k] or 0) > 0 for k in ("home_code", "away_code", "team_h", "team_a")):
        return "missing_club_identity"
    if f["home_code"] == f["away_code"] or {r["was_home"] for r in rows} != {True, False}:
        return "invalid_sides"
    for r in rows:
        team, other, code = (
            ("team_h", "team_a", "home_code")
            if r["was_home"]
            else ("team_a", "team_h", "away_code")
        )
        if (
            r["team_id"] != f[team]
            or r["opponent_team_id"] != f[other]
            or r["team_code"] != f[code]
            or r["kickoff_time"] != f["kickoff_time"]
            or (r["code"] or 0) <= 0
            or f["gw"] is None
            or r["gw"] != f["gw"]
        ):
            return "history_mismatch"
    for home, key in ((True, "team_h_score"), (False, "team_a_score")):
        goals = [r["goals_scored"] if r["was_home"] == home else r["own_goals"] for r in rows]
        if any(g is None or g < 0 for g in goals) or sum(goals) != f[key]:
            return "missing_or_conflicting_score"
    return None


def _report(con: duckdb.DuckDBPyConnection, season: str, cutoff: datetime) -> Row:
    history = load_player_history(con, cutoff).filter(pl.col("season") == season)
    by_fixture: dict[int, list[Row]] = defaultdict(list)
    for row in history.iter_rows(named=True):
        by_fixture[row["fixture"]].append(row)
    schedule = _schedule(con, season, cutoff)
    versions = con.execute(
        """
        WITH latest AS (
            SELECT fixture,code,known_at,capture_id,kickoff_time,
                   kickoff_time<? AS eligible, minutes IS NULL AS missing
            FROM mart_fact_player_fixture_live WHERE season=? AND known_at<=?
            QUALIFY row_number() OVER (
                PARTITION BY season,fixture,code ORDER BY known_at DESC,capture_id DESC
            )=1
        )
        SELECT fixture,
               min(kickoff_time) AS first_kickoff,max(kickoff_time) AS last_kickoff,
               count(*) FILTER (WHERE kickoff_time IS NULL) AS missing_kickoffs,
               count(*) FILTER (WHERE eligible) AS history_count,
               list(code ORDER BY code) FILTER (WHERE eligible) AS history_codes,
               max(known_at) FILTER (WHERE eligible) AS latest_history_known_at,
               list(DISTINCT capture_id ORDER BY capture_id)
                   FILTER (WHERE eligible) AS history_captures,
               count(*) FILTER (WHERE eligible AND missing) AS missing_minutes
        FROM latest GROUP BY fixture
    """,
        [cutoff, season, cutoff],
    ).pl()
    for version in versions.iter_rows(named=True):
        if (
            version["fixture"] in schedule
            and (kickoff := schedule[version["fixture"]]["kickoff_time"])
            and kickoff < cutoff
        ):
            # An eligible archive row can outlive a moved live kickoff in the merged history.
            first = version.pop("first_kickoff")
            last = version.pop("last_kickoff")
            if version.pop("missing_kickoffs") or first != kickoff or last != kickoff:
                version["invalid_live_kickoff"] = True
            schedule[version["fixture"]].update(version)
    included = []
    excluded = []
    for fixture in sorted(schedule.keys() | by_fixture.keys()):
        f = schedule.get(fixture)
        if f is None:
            excluded.append({"fixture": fixture, "reason": "missing_fixture_version"})
            continue
        reason = _exclude(f, by_fixture[fixture], cutoff)
        f.pop("history_codes", None)
        if reason:
            excluded.append({**f, "reason": reason})
        else:
            included.append(fixture)
    decisions = resolve_v3_penalty_evidence(
        con,
        season=season,
        as_of=cutoff,
        player_history=history.filter(pl.col("fixture").is_in(included)),
    )
    fixtures = []
    for fixture in included:
        f = schedule[fixture]
        sides = []
        for name in ("home", "away"):
            team = f[name + "_code"]
            d = decisions[season, fixture, team]
            misses = {
                r["code"]: r["penalties_missed"]
                for r in by_fixture[fixture]
                if r["team_code"] == team
            }
            sides.append(
                {
                    "side": name,
                    "team_code": team,
                    "player_misses": misses,
                    "taker_verified": d.verified_penalty_goals is not None,
                    "attempts_reconciled": d.attempt_reason in ("verified_post", "no_change"),
                    **asdict(d),
                }
            )
        status = (
            "verified"
            if all(s["taker_verified"] and s["attempts_reconciled"] for s in sides)
            else "unresolved"
        )
        fixtures.append({**f, "status": status, "sides": sides})
    all_sides = [s for f in fixtures for s in f["sides"]]
    return {
        "fixtures": fixtures,
        "excluded": excluded,
        "summary": {
            "audited_fixtures": len(fixtures),
            "excluded_fixtures": len(excluded),
            "audited_sides": len(all_sides),
            "verified_taker_sides": sum(s["taker_verified"] for s in all_sides),
            "unresolved_taker_sides": sum(not s["taker_verified"] for s in all_sides),
            "verified_penalty_goals": sum(
                sum(s["verified_penalty_goals"].values()) for s in all_sides if s["taker_verified"]
            ),
            "unresolved_penalty_goals": sum(
                s["baseline_goals"]
                for s in all_sides
                if not s["taker_verified"] and s["baseline_goals"] is not None
            ),
            "unknown_goal_sides": sum(s["baseline_goals"] is None for s in all_sides),
            "reconciled_attempt_sides": sum(s["attempts_reconciled"] for s in all_sides),
            "unresolved_attempt_sides": sum(not s["attempts_reconciled"] for s in all_sides),
            "verified_attempts": sum(
                s["corrected_attempts"]
                if s["corrected_attempts"] is not None
                else s["baseline_attempts"]
                for s in all_sides
                if s["attempts_reconciled"]
            ),
            "attempt_increments": sum(
                s["corrected_attempts"] - s["baseline_attempts"]
                for s in all_sides
                if s["corrected_attempts"] is not None
            ),
        },
    }
