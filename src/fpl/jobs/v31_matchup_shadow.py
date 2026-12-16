"""Offline V3.1 matchup sensitivities. Never writes a forecast, ledger or serving package."""

import argparse
import math
from collections.abc import Callable, Iterator
from dataclasses import asdict
from functools import partial
from pathlib import Path

import duckdb

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.artifacts.v3_score_evidence import read_score_evidence
from fpl.jobs.v31_replay import Row, check_pmf, prepare, run_copy, write_report
from fpl.models.player_engine_v3 import PlayerPredictionV3
from fpl.models.v3_production_adapter import (
    predict_horizon_v3,
)
from fpl.models.v31_matchup import MatchupHistory
from fpl.storage.v31_matchup_facts import load_matchup_facts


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
    inputs = prepare(con, artifact, full_horizon=False)
    runtime, teams, names, targets = inputs.runtime, inputs.teams, inputs.names, inputs.targets
    saved = {(r.fixture, r.team_code): r for r in artifact.team_fixture_rows if r.gw == gw}
    players = {r.code: r for r in artifact.rows if r.gw == gw}
    facts = load_matchup_facts(con, season=season, cutoff=cutoff)
    if any(r.fixture in targets or r.team_code not in names for r in facts):
        raise ValueError("history conflicts with forecast fixtures")
    history = MatchupHistory(
        facts,
        season=season,
        cutoff=cutoff,
        prior=runtime.config.football_hyperparameters.prior_matches,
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
        schedule=inputs.schedule,
        team_map=teams,
        roster_players=inputs.roster,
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
                check_pmf(saved[key].goals_for_distribution, pmf)
        for fix, diag in diagnostics.items():
            grid = diag["score_evidence"]["joint_grid"]
            variants = fixtures[fix]["variants"]
            if label == "v3" and saved_grids:
                for old, new in zip(saved_grids[fix].joint_grid, grid, strict=True):
                    check_pmf(old, tuple(new))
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
                check_pmf(ref.distribution, result.distribution)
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
        "deadline": inputs.deadline.isoformat(),
        "config_sha256": runtime.config_sha256,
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


def run_shadow(forecast: bytes, database: Path) -> Row:
    return run_copy(forecast, database, version="comet_v3.1_matchups_2", replay=_replay)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    report = run_shadow(args.forecast.read_bytes(), args.database)
    write_report(args.output, report)
    print(
        f"Engineering replay {report['run_id']} | {len(report['fixtures'])} fixtures | "
        f"{len(report['players'])} player fixtures"
    )


if __name__ == "__main__":
    main()
