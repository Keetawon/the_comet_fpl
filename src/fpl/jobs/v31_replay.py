"""Shared source checks and reconstruction of the original V3 research inputs."""

import hashlib
import json
import math
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.config import config_dir, repo_root
from fpl.features.pit import AsOf, FeatureSource, PointInTimeView
from fpl.ingest.player_registry import selectable_player_registry_sha256
from fpl.jobs.prospective_points_v1 import (
    availability_multiplier,
    live_bootstrap_snapshot,
    player_metadata_live,
)
from fpl.models.v3_production_adapter import (
    V3PreparedRuntime,
    build_v3_runtime,
    load_v3_engine_config,
)
from fpl.publish.v31_matchup_sources import _Game, _snapshot
from fpl.publish.v31_player_history import _capture, _state
from fpl.validate.prospective_player_history import load_player_history
from fpl.validate.v3_evidence_input import is_primary_v3, read_evidence_forecast
from fpl.validate.v3_forecast_audit import _engines

type Row = dict[str, Any]


def check_pmf(saved: tuple[float, ...], new: tuple[float, ...]) -> None:
    if len(saved) != len(new) or any(
        not math.isclose(a, b, abs_tol=1e-12, rel_tol=0) for a, b in zip(saved, new, strict=True)
    ):
        raise ValueError("control replay differs from stored fixture distribution")


@dataclass(frozen=True)
class ReplayInputs:
    runtime: V3PreparedRuntime
    bootstrap: bytes
    roster: list[Row]
    schedule: pl.DataFrame
    teams: dict[int, int]
    names: dict[int, str]
    targets: dict[int, _Game]
    deadline: datetime


def prepare(
    con: duckdb.DuckDBPyConnection, artifact: ProspectivePointsArtifact, *, full_horizon: bool
) -> ReplayInputs:
    m = artifact.manifest
    season, gw, cutoff = m.season, m.gw_from, m.as_of
    config, sha = load_v3_engine_config(config_dir())
    engines = _engines(artifact)
    if (
        not is_primary_v3(m)
        or "player_components" not in m.contracts
        or m.contracts["player_components"].sha256 != sha
        or set(engines.values()) != {"football_engine_v3"}
    ):
        raise ValueError("require primary V3 with matching config and fixture engine evidence")
    live = m.live_inputs
    payloads = _capture(con, m)
    snap = _snapshot(
        payloads["bootstrap-static", ""], payloads["fixtures", ""], live.bootstrap_known_at, season
    )
    event = snap.events.get(gw)
    bootstrap = live_bootstrap_snapshot(con, season, cutoff)
    if (
        not event
        or event.is_next is not True
        or event.deadline_time is None
        or event.deadline_time <= cutoff
        or bootstrap.capture_id != live.bootstrap_capture_id
        or bootstrap.known_at != live.bootstrap_known_at
        or bootstrap.payload_sha256 != live.bootstrap_payload_sha256
        or live.schedule_capture_ids != (bootstrap.capture_id,)
        or selectable_player_registry_sha256(bootstrap.data, season=season)
        != live.selectable_player_registry_sha256
    ):
        raise ValueError("require a single original pre-deadline capture for the next GW")
    teams = snap.clubs
    names = {t["code"]: t["short_name"] for t in bootstrap.data["teams"]}
    view = PointInTimeView(FeatureSource(con), AsOf(cutoff))
    last = m.gw_to if full_horizon else gw
    schedule = view.schedule(seasons=[season]).filter(
        (pl.col("season") == season) & pl.col("gw").is_between(gw, last)
    )
    targets = {
        g.id: g for g in snap.games.values() if g.event is not None and gw <= g.event <= last
    }
    saved = {(r.fixture, r.team_code): r for r in artifact.team_fixture_rows if gw <= r.gw <= last}
    if (
        not targets
        or len(saved) != 2 * len(targets)
        or len(saved) != schedule.height
        or len(set(zip(schedule["fixture"], schedule["team_id"], strict=True))) != len(saved)
    ):
        raise ValueError("incomplete forecast or schedule")
    for rec in schedule.iter_rows(named=True):
        fix, tid, home = rec["fixture"], rec["team_id"], rec["was_home"]
        if fix not in targets or tid not in teams or (fix, teams[tid]) not in saved:
            raise ValueError("unknown fixture team in schedule")
        game = targets[fix]
        s = saved[fix, teams[tid]]
        if (
            game.event != rec["gw"]
            or game.event != s.gw
            or game.finished
            or game.kickoff_time is None
            or game.kickoff_time <= cutoff
            or game.kickoff_time != s.kickoff_time
            or s.kickoff_time != rec["kickoff_time"]
            or home != s.was_home
            or tid != s.team_id
            or (tid, s.opponent_team_id)
            != ((game.team_h, game.team_a) if home else (game.team_a, game.team_h))
        ):
            raise ValueError("forecast fixture disagrees with original schedule")
    players = {r.code: r for r in artifact.rows if r.gw == gw}
    metadata = player_metadata_live(bootstrap)
    registry = view.player_registry()
    roster = []
    if registry.height != len(players) or set(registry["code"]) != players.keys():
        raise ValueError("incomplete forecast roster")
    for record in registry.iter_rows(named=True):
        p = players[record["code"]]
        meta = metadata[p.code]
        if (
            record["position"] != p.position
            or record["team_id"] != meta.team_id
            or meta.team_id != p.team_id
            or teams[p.team_id] != p.team_code
            or meta.now_cost != p.now_cost
            or availability_multiplier(meta.status, meta.chance_of_playing)
            != p.availability_multiplier
        ):
            raise ValueError("roster disagrees with original capture")
        roster.append(
            {
                "code": p.code,
                "web_name": p.web_name,
                "team_code": p.team_code,
                "team_id": p.team_id,
                "position": p.position,
                "now_cost": p.now_cost,
                "avail_mult": p.availability_multiplier,
            }
        )
    runtime = build_v3_runtime(
        con,
        repo=repo_root(),
        config=config,
        config_sha256=sha,
        as_of=cutoff,
        season=season,
        player_history=load_player_history(con, cutoff),
        bootstrap_data=bootstrap.data,
        team_map=teams,
    )

    return ReplayInputs(
        runtime,
        payloads["bootstrap-static", ""],
        roster,
        schedule,
        teams,
        names,
        targets,
        event.deadline_time,
    )


def _code_hash() -> str:
    root = repo_root()
    digest = hashlib.sha256()
    for p in [
        *sorted((root / "src/fpl").rglob("*.py")),
        root / "docs/comet-v3-1-matchup-experiment.md",
        root / "docs/comet-v3-1-availability-experiment.md",
        root / "docs/comet-v3-1-lineup-experiment.md",
        root / "docs/comet-v3-1-single-forward-experiment.md",
        root / "docs/comet-v3-1-injury-experiment.md",
        root / "docs/comet-v3-1-forward-pool-experiment.md",
    ]:
        digest.update(p.relative_to(root).as_posix().encode())
        digest.update(hashlib.sha256(p.read_bytes()).digest())
    return digest.hexdigest()


def run_copy(
    forecast: bytes,
    database: Path,
    *,
    version: str,
    replay: Callable[[duckdb.DuckDBPyConnection, ProspectivePointsArtifact], Row],
) -> Row:
    database = database.resolve(strict=True)
    if database.name != "forecast-source.duckdb":
        raise ValueError("require a retained forecast-source.duckdb copy")
    artifact = read_evidence_forecast(forecast)
    state = _state(database)
    code = _code_hash()
    with database.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != artifact.manifest.database_sha256:
            raise ValueError("retained database digest mismatch")
    if state != _state(database):
        raise ValueError("database changed during hashing")
    with duckdb.connect(
        str(database),
        read_only=True,
        config={"enable_external_access": "false", "threads": 3, "memory_limit": "1600MB"},
    ) as con:
        con.execute("SET TimeZone='UTC'")
        report = replay(con, artifact)
    if state != _state(database) or code != _code_hash():
        raise ValueError("database or implementation changed during replay")
    report.update(
        version=version,
        status="engineering_replay_only",
        forecast_sha256=hashlib.sha256(forecast).hexdigest(),
        implementation_sha256=code,
    )
    identity = json.dumps(report, allow_nan=False, sort_keys=True).encode()
    report.update(
        run_id=hashlib.sha256(identity).hexdigest(), created_at=datetime.now(UTC).isoformat()
    )
    return report


def write_report(path: Path, report: Row) -> None:
    raw = json.dumps(report, allow_nan=False, ensure_ascii=False, sort_keys=True).encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        file.write(raw)
    try:
        os.link(tmp, path)
    finally:
        tmp.unlink()
