"""Offline V3.1 fixture availability and minutes. Conditional scenarios never change a forecast."""

import argparse
import hashlib
import math
from dataclasses import asdict
from functools import partial
from pathlib import Path

import duckdb

from fpl.artifacts.prospective_points import ProspectivePointsArtifact, _convolve
from fpl.artifacts.v3_score_evidence import read_score_evidence
from fpl.jobs.v31_replay import Row, check_pmf, prepare, run_copy, write_report
from fpl.models.player_engine_v3 import MinuteEvidence, PlayerPredictionV3
from fpl.models.v3_production_adapter import predict_horizon_v3
from fpl.validate.v3_fixture_availability import audit_availability
from fpl.validate.v31_suspension_scenarios import suspension_scenarios

type Key = tuple[int, int]


def _leg(p: PlayerPredictionV3, e: MinuteEvidence, availability: float) -> Row:
    """Recover conditional and marginal measurements from the *same* trials."""
    n = e.available_trials
    played = e.starts + e.sub_appearances
    counts = asdict(e)
    if (
        not 0 <= availability <= 1
        or e.draws <= 0
        or min(counts.values()) < 0
        or n > e.draws
        or (n == 0) != (availability == 0)
        or (availability == 1 and n != e.draws)
        or e.sixty_plus > played
        or played > n
        or e.starter_minutes + e.sub_minutes != e.total_minutes
        or not e.starts <= e.starter_minutes <= 90 * e.starts
        or not e.sub_appearances <= e.sub_minutes <= 90 * e.sub_appearances
        or not math.isclose(p.prob_appears_if_fit, played / n if n else 0, abs_tol=1e-12)
    ):
        raise ValueError("inconsistent availability trials or minute counts")
    conditional = None
    values = {
        "p_play": played,
        "p_start": e.starts,
        "p_sub": e.sub_appearances,
        "p60": e.sixty_plus,
        "minutes": e.total_minutes,
    }
    if n:
        conditional = {
            "pmf": p.distribution,
            "xp": p.expected_points,
            **{k: v / n for k, v in values.items()},
        }
    pmf = [availability * x for x in p.distribution]
    pmf[0] += 1 - availability
    decision: Row = {
        "pmf": tuple(pmf),
        "xp": availability * p.expected_points,
        **{k: (v / n) * availability if n else 0.0 for k, v in values.items()},
    }
    if not math.isclose(math.fsum(pmf), 1, abs_tol=1e-12) or not math.isclose(
        math.fsum(i * x for i, x in enumerate(pmf)), decision["xp"], abs_tol=1e-12
    ):
        raise ValueError("availability distribution mismatch")
    return {
        "availability": availability,
        "counts": counts,
        "conditional": conditional,
        "decision": decision,
    }


def _week(legs: list[Row]) -> Row:
    """Convolve decision distributions under independent fixture draws, including blanks."""
    pmf: tuple[float, ...] = (1.0,)
    decisions = [leg["decision"] for leg in legs]
    for d in decisions:
        pmf = _convolve(pmf, d["pmf"])
    xp = math.fsum(d["xp"] for d in decisions)
    if not math.isclose(math.fsum(i * v for i, v in enumerate(pmf)), xp, abs_tol=1e-10):
        raise ValueError("weekly points mismatch")
    return {
        "pmf": pmf,
        "xp": xp,
        "minutes": math.fsum(d["minutes"] for d in decisions),
        **{k: 1 - math.prod(1 - d[k] for d in decisions) for k in ("p_play", "p_start", "p60")},
    }


def _check_pair(control: Row, candidate: Row, *, changed: bool) -> None:
    if not changed and candidate != control:
        raise ValueError("unchanged fixture differs from paired control")


def _replay(
    con: duckdb.DuckDBPyConnection,
    artifact: ProspectivePointsArtifact,
    *,
    forecast: bytes,
    evidence: bytes | None,
    what_if_code: int | None,
) -> Row:
    m = artifact.manifest
    inputs = prepare(con, artifact, full_horizon=True)
    audit = audit_availability(forecast, inputs.bootstrap, evidence)
    if audit["summary"]["missing"]:
        raise ValueError("require all player legs including doubles")
    scenarios = suspension_scenarios(audit, inputs.bootstrap, what_if_code=what_if_code)
    week_info = {(r["gw"], r["code"]): r for r in audit["rows"]}
    proof = {(leg["fixture"], r["code"]): leg for r in audit["rows"] for leg in r["legs"]}
    saved = {(r.fixture, r.code): r for r in artifact.player_fixture_rows}
    teams = {(r.fixture, r.team_code): r for r in artifact.team_fixture_rows}
    grids = read_score_evidence(artifact)
    expected_weeks = {
        (gw, code)
        for gw in range(m.gw_from, m.gw_to + 1)
        for code in {row.code for row in artifact.rows}
    }
    if expected_weeks != week_info.keys() or proof.keys() != saved.keys():
        raise ValueError("incomplete player weeks or schedule evidence")
    if not all(arm.keys() <= saved.keys() for arm in scenarios.values()):
        raise ValueError("scenario outside original forecast")

    fixtures: dict[int, Row] = {}
    legs: dict[Key, Row] = {}
    weeks: dict[Key, Row] = {}
    draws = max(1400, m.monte_carlo_draws)
    runs: dict[str, dict[Key, float]] = {"v3": {}, "paired_v3": {}, **scenarios}
    for label, overrides in runs.items():
        minutes: dict[Key, MinuteEvidence] = {}
        changed = {fixture for fixture, _ in overrides}
        goals, players, diagnostics = predict_horizon_v3(
            inputs.runtime,
            season=m.season,
            gw_from=m.gw_from,
            schedule=inputs.schedule,
            team_map=inputs.teams,
            roster_players=inputs.roster,
            use_sdp_football_v3=True,
            incumbent_team_scored={},
            base_seed=m.base_seed,
            draws=draws,
            max_points=m.fixture_points_support_max,
            include_v3_score_evidence=True,
            paired_trials=label != "v3",
            minute_evidence=minutes,
            fixture_availability=overrides or None,
        )
        if (
            goals.keys() != teams.keys()
            or players.keys() != saved.keys()
            or minutes.keys() != saved.keys()
            or diagnostics.keys() != inputs.targets.keys()
        ):
            raise ValueError("availability replay coverage mismatch")
        for key, pmf in goals.items():
            if key[0] not in changed:
                check_pmf(teams[key].goals_for_distribution, pmf)
        for fix, diag in sorted(diagnostics.items()):
            game = inputs.targets[fix]
            grid = diag["score_evidence"]["joint_grid"]
            if label == "v3":
                if grids:
                    for old, new in zip(grids[fix].joint_grid, grid, strict=True):
                        check_pmf(old, tuple(new))
                fixtures[fix] = {
                    "fixture": fix,
                    "gw": game.event,
                    "home_code": inputs.teams[game.team_h],
                    "away_code": inputs.teams[game.team_a],
                    "variants": {},
                }
            elif (
                fix not in changed
                and grid != fixtures[fix]["variants"]["v3"]["score_evidence"]["joint_grid"]
            ):
                raise ValueError("unchanged team forecast differs from control")
            fixtures[fix]["variants"][label] = diag
        for k, p in sorted(players.items()):
            ref = saved[k]
            w = week_info[ref.gw, ref.code]
            if (p.code, p.team_code, p.position) != (ref.code, ref.team_code, ref.position):
                raise ValueError("player assignment changed")
            if label == "v3":
                check_pmf(ref.distribution, p.distribution)
                legs[k] = {
                    "gw": ref.gw,
                    "code": ref.code,
                    "team_code": ref.team_code,
                    "fixture": ref.fixture,
                    "home": ref.was_home,
                    "audit": proof[k],
                    "variants": {},
                }
            value = _leg(p, minutes[k], overrides.get(k, w["availability_multiplier"]))
            if minutes[k].draws != draws:
                raise ValueError("incorrect draw count")
            variants = legs[k]["variants"]
            value["source"] = label if k in overrides else "original_bootstrap"
            if label in scenarios:
                _check_pair(variants["paired_v3"], value, changed=ref.fixture in changed)
            variants[label] = value
        for row in artifact.rows:
            wk = row.gw, row.code
            info = week_info[wk]
            if label == "v3":
                weeks[wk] = {
                    "code": row.code,
                    "gw": row.gw,
                    "team_code": row.team_code,
                    "name": row.web_name,
                    "position": row.position,
                    "fixtures": row.fixture_ids,
                    "variants": {},
                    "audit": {
                        k: info[k]
                        for k in (
                            "input_role",
                            "notice_kind",
                            "notice_date",
                            "availability_status",
                            "uncertain",
                            "source",
                            "schedule",
                        )
                    },
                }
            total = _week([legs[f, row.code]["variants"][label] for f in row.fixture_ids])
            if label == "v3" and not math.isclose(
                total["xp"], row.availability_adjusted_expected_points, abs_tol=1e-9, rel_tol=0
            ):
                raise ValueError("original weekly adjusted xP disagrees with replay")
            weeks[wk]["variants"][label] = total
    return {
        "season": m.season,
        "gw_from": m.gw_from,
        "gw_to": m.gw_to,
        "as_of": m.as_of.isoformat(),
        "deadline": inputs.deadline.isoformat(),
        "bootstrap_sha256": m.live_inputs.bootstrap_payload_sha256,
        "bootstrap_known_at": m.live_inputs.bootstrap_known_at.isoformat(),
        "schedule_capture_ids": m.live_inputs.schedule_capture_ids,
        "database_sha256": m.database_sha256,
        "source_commit": m.commit_sha,
        "config_sha256": inputs.runtime.config_sha256,
        "draws": draws,
        "seed": m.base_seed,
        # Use the same key type before and after JSON serialization for the run hash.
        "teams": {str(k): v for k, v in inputs.names.items()},
        "summary": audit["summary"],
        "evidence_sha256": hashlib.sha256(evidence).hexdigest() if evidence is not None else None,
        "what_if_code": what_if_code,
        "scenarios": {label: sorted(changes) for label, changes in scenarios.items()},
        "interpretation": "Conditional only. No verified clearance. Compare to paired_v3.",
        "weekly_dependence": "independent fixture draws including availability",
        "fixtures": list(fixtures.values()),
        "legs": list(legs.values()),
        "weeks": list(weeks.values()),
    }


def run_availability(
    forecast: bytes,
    database: Path,
    *,
    evidence: bytes | None = None,
    what_if_code: int | None = None,
) -> Row:
    return run_copy(
        forecast,
        database,
        version="comet_v3.1_availability_1",
        replay=partial(_replay, forecast=forecast, evidence=evidence, what_if_code=what_if_code),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--what-if-code", type=int)
    mode.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    result = run_availability(
        args.forecast.read_bytes(),
        args.database,
        evidence=args.evidence.read_bytes() if args.evidence else None,
        what_if_code=args.what_if_code,
    )
    write_report(args.output, result)
    print(
        f"Engineering replay {result['run_id']} | {len(result['legs'])} player fixtures | "
        f"{len(result['scenarios'])} conditional scenarios"
    )


if __name__ == "__main__":
    main()
