"""Offline V3.1 matchup sensitivities. Never writes a forecast, ledger or serving package."""

import argparse
import hashlib
import json
import math
import os
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import asdict
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import duckdb
import polars as pl

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.artifacts.v3_score_evidence import read_score_evidence
from fpl.config import config_dir, repo_root
from fpl.features.pit import AsOf, FeatureSource, PointInTimeView
from fpl.ingest.player_registry import selectable_player_registry_sha256
from fpl.jobs.prospective_points_v1 import (
    availability_multiplier,
    live_bootstrap_snapshot,
    player_metadata_live,
)
from fpl.models.player_engine_v3 import PlayerPredictionV3
from fpl.models.v3_production_adapter import (
    build_v3_runtime,
    load_v3_engine_config,
    predict_horizon_v3,
)
from fpl.models.v31_matchup import MatchupHistory
from fpl.publish.v31_matchup_sources import _snapshot
from fpl.publish.v31_player_history import _capture, _state
from fpl.storage.v31_matchup_facts import load_matchup_facts
from fpl.validate.prospective_player_history import load_player_history
from fpl.validate.v3_evidence_input import is_primary_v3, read_evidence_forecast
from fpl.validate.v3_forecast_audit import _engines

type Row = dict[str, Any]


def _check_pmf(saved: tuple[float, ...], new: tuple[float, ...]) -> None:
    if len(saved) != len(new) or any(
        not math.isclose(a, b, abs_tol=1e-12, rel_tol=0) for a, b in zip(saved, new, strict=True)
    ):
        raise ValueError("control replay differs from stored fixture distribution")


def _score(grid: list[list[float]]) -> Row:
    def side(home: bool) -> Row:
        cells = [
            (i if home else j, j if home else i, p)
            for i, row in enumerate(grid)
            for j, p in enumerate(row)
        ]
        return {
            "goals": math.fsum(i * p for i, _, p in cells),
            "p3": math.fsum(p for i, _, p in cells if i >= 3),
            "win_by_3": math.fsum(p for i, j, p in cells if i - j >= 3),
            "win": math.fsum(p for i, j, p in cells if i > j),
            "nonloss": math.fsum(p for i, j, p in cells if i >= j),
            "cs": math.fsum(p for _, j, p in cells if j == 0),
        }

    return {"joint_grid": grid, "home": side(True), "away": side(False)}


def _player(p: PlayerPredictionV3, availability: float) -> Row:
    decision = [v * availability for v in p.distribution]
    decision[0] += 1 - availability
    return {
        "if_available": p.expected_points if availability else None,
        "xp": p.expected_points * availability,
        "p_play": p.prob_appears_if_fit * availability,
        "p10": math.fsum(decision[10:]),
        "decision_pmf": decision,
    }


type Ratios = dict[int, tuple[float, float]]
type Simulation = tuple[
    dict[tuple[int, int], tuple[float, ...]],
    dict[tuple[int, int], PlayerPredictionV3],
    dict[int, Row],
]


def _simulate(
    predict: Callable[..., Simulation], venue: Ratios, matchup: Ratios, seed: int
) -> Iterator[tuple[str, Simulation]]:
    for label, ratios in (
        ("v3", None),
        ("paired_v3", None),
        ("venue", venue),
        ("matchup", matchup),
        ("exposure", None),
        ("seed_check", None),
    ):
        yield (
            label,
            predict(
                base_seed=seed + int(label == "seed_check"),
                research_ratios=ratios,
                coherent_exposure=label == "exposure",
                paired_trials=label not in ("v3", "seed_check"),
            ),
        )


def _replay(con: duckdb.DuckDBPyConnection, artifact: ProspectivePointsArtifact) -> Row:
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
    schedule = view.schedule(seasons=[season]).filter(
        (pl.col("season") == season) & (pl.col("gw") == gw)
    )
    targets = {g.id: g for g in snap.games.values() if g.event == gw}
    saved = {(r.fixture, r.team_code): r for r in artifact.team_fixture_rows if r.gw == gw}
    if (
        not targets
        or len(saved) != 2 * len(targets)
        or len(saved) != schedule.height
        or len(set(zip(schedule["fixture"], schedule["team_id"], strict=True))) != len(saved)
    ):
        raise ValueError("incomplete forecast or schedule")
    for rec in schedule.iter_rows(named=True):
        fix, tid, home = rec["fixture"], rec["team_id"], rec["was_home"]
        game = targets[fix]
        s = saved[fix, teams[tid]]
        if (
            game.finished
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
    facts = load_matchup_facts(con, season=season, cutoff=cutoff)
    if any(r.fixture in targets or r.team_code not in names for r in facts):
        raise ValueError("history conflicts with forecast fixtures")
    history = MatchupHistory(
        facts, season=season, cutoff=cutoff, prior=config.football_hyperparameters.prior_matches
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
    fixtures: dict[int, Row] = {}
    venue = {}
    matchup = {}
    for fix, g in sorted(targets.items()):
        h, a = teams[g.team_h], teams[g.team_a]
        he, ae = history.effect(h, a, True), history.effect(a, h, False)
        fixtures[fix] = {
            "fixture": fix,
            "home_code": h,
            "away_code": a,
            "home": names[h],
            "away": names[a],
            "home_effect": asdict(he),
            "away_effect": asdict(ae),
            "variants": {},
        }
        venue[fix] = (he.venue_ratio, ae.venue_ratio)
        matchup[fix] = (he.matchup_ratio, ae.matchup_ratio)
    saved_players = {(r.fixture, r.code): r for r in artifact.player_fixture_rows if r.gw == gw}
    saved_grids = read_score_evidence(artifact)
    output: dict[tuple[int, int], Row] = {}
    draws = max(1400, m.monte_carlo_draws)
    predict = partial(
        predict_horizon_v3,
        runtime,
        season=season,
        gw_from=gw,
        schedule=schedule,
        team_map=teams,
        roster_players=roster,
        use_sdp_football_v3=True,
        incumbent_team_scored={},
        draws=draws,
        max_points=m.fixture_points_support_max,
        include_v3_score_evidence=True,
    )
    for label, (goals, predictions, diagnostics) in _simulate(predict, venue, matchup, m.base_seed):
        if (
            goals.keys() != saved.keys()
            or predictions.keys() != saved_players.keys()
            or diagnostics.keys() != targets.keys()
        ):
            raise ValueError("replay coverage mismatch")
        if label in ("v3", "paired_v3", "exposure", "seed_check"):
            for key, pmf in goals.items():
                _check_pmf(saved[key].goals_for_distribution, pmf)
        for fix, diag in diagnostics.items():
            grid = diag["score_evidence"]["joint_grid"]
            variants = fixtures[fix]["variants"]
            if label == "v3" and saved_grids:
                for old, new in zip(saved_grids[fix].joint_grid, grid, strict=True):
                    _check_pmf(old, tuple(new))
            if (
                label in ("paired_v3", "exposure", "seed_check")
                and grid != variants["v3"]["joint_grid"]
            ):
                raise ValueError("player-only run must preserve the V3 grid")
            if label != "seed_check":
                variants[label] = _score(grid)
        for pk, result in sorted(predictions.items()):
            ref = saved_players[pk]
            player = players[ref.code]
            if (
                result.team_code != ref.team_code
                or result.position != ref.position
                or result.code != ref.code
            ):
                raise ValueError("player replay identity mismatch")
            if label == "v3":
                _check_pmf(ref.distribution, result.distribution)
                output[pk] = {
                    "fixture": ref.fixture,
                    "code": ref.code,
                    "name": player.web_name,
                    "team_code": ref.team_code,
                    "position": ref.position,
                    "availability": player.availability_multiplier,
                    "variants": {},
                }
            if label == "seed_check":
                output[pk]["seed_check_xp"] = (
                    result.expected_points * player.availability_multiplier
                )
            else:
                estimates = _player(result, player.availability_multiplier)
                arms = output[pk]["variants"]
                if (
                    label in ("venue", "matchup", "exposure")
                    and estimates["p_play"] != arms["paired_v3"]["p_play"]
                ):
                    raise ValueError("paired variants must share availability and minutes")
                arms[label] = estimates
    return {
        "season": season,
        "gw": gw,
        "as_of": cutoff.isoformat(),
        "deadline": event.deadline_time.isoformat(),
        "config_sha256": sha,
        "database_sha256": m.database_sha256,
        "source_commit": m.commit_sha,
        "seed": m.base_seed,
        "seed_check": m.base_seed + 1,
        "draws": draws,
        "history_sides": len(facts),
        "fastbreak_observed": sum(r.fastbreak_shots is not None for r in facts),
        "profiles": {str(code): asdict(history.profile(code)) for code in sorted(names)},
        "fixtures": list(fixtures.values()),
        "players": list(output.values()),
    }


def _code_hash() -> str:
    root = repo_root()
    digest = hashlib.sha256()
    for p in [
        *sorted((root / "src/fpl").rglob("*.py")),
        root / "docs/comet-v3-1-matchup-experiment.md",
    ]:
        digest.update(p.relative_to(root).as_posix().encode())
        digest.update(hashlib.sha256(p.read_bytes()).digest())
    return digest.hexdigest()


def run_shadow(forecast: bytes, database: Path) -> Row:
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
        report = _replay(con, artifact)
    if state != _state(database) or code != _code_hash():
        raise ValueError("database or implementation changed during replay")
    report.update(
        version="comet_v3.1_matchups_2",
        status="engineering_replay_only",
        forecast_sha256=hashlib.sha256(forecast).hexdigest(),
        implementation_sha256=code,
    )
    identity = json.dumps(report, allow_nan=False, sort_keys=True).encode()
    report.update(
        run_id=hashlib.sha256(identity).hexdigest(), created_at=datetime.now(UTC).isoformat()
    )
    return report


def _write(path: Path, report: Row) -> None:
    raw = json.dumps(report, allow_nan=False, ensure_ascii=False, sort_keys=True).encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        file.write(raw)
    try:
        os.link(tmp, path)
    finally:
        tmp.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    report = run_shadow(args.forecast.read_bytes(), args.database)
    _write(args.output, report)
    print(
        f"Engineering replay {report['run_id']} | {len(report['fixtures'])} fixtures | "
        f"{len(report['players'])} player fixtures"
    )


if __name__ == "__main__":
    main()
