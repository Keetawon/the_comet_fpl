"""Record attacking credits without changing the pre-deadline GW16 forward pool."""

import argparse
import hashlib
import math
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import duckdb
from scripts.v31_minutes_review import POOL, read_paired_report
from scripts.v31_return_trial import _digest, _record

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.jobs.v31_availability_shadow import _Arm, _simulate_arm
from fpl.jobs.v31_replay import Row, prepare, run_copy, write_report
from fpl.models.player_engine_v3 import (
    GOAL_PTS,
    AttackDraw,
    GoalCredit,
    MinuteEvidence,
    PlayerPredictionV3,
)
from fpl.validate.v3_evidence_input import utc_instant

VERSION = "comet_v3.1_attack_evidence_1"
PARENT = "81fd1a083c368857aebafbd803f9719882229a8d901d385776a942a37e274484"
type Counts = dict[str, int]


def counts_by_side(
    draws: Sequence[tuple[GoalCredit | None, ...]], players: set[int]
) -> tuple[Counts, dict[int, Counts]]:
    """Count contributions jointly within a draw. Uncovered goals retain their score."""
    side = {
        "team_goals": 0,
        "uncovered": 0,
        "player_goals": 0,
        "penalty_goals": 0,
        "assists": 0,
        "penalty_assists": 0,
    }
    counts = {
        code: {
            "goals": 0,
            "assists": 0,
            "penalty_goals": 0,
            "penalty_assists": 0,
            "goal_draws": 0,
            "assist_draws": 0,
            "one_plus": 0,
            "two_plus": 0,
        }
        for code in players
    }
    for goals in draws:
        involvement: Counter[int] = Counter()
        scorers = set()
        creators = set()
        side["team_goals"] += len(goals)
        for g in goals:
            if g is None:
                side["uncovered"] += 1
                continue
            if (
                g.scorer not in players
                or g.assister == g.scorer
                or (g.assister is not None and g.assister not in players)
                or not 1 <= g.minute <= 90
            ):
                raise ValueError("invalid match credit")
            side["player_goals"] += 1
            side["penalty_goals"] += int(g.penalty)
            counts[g.scorer]["goals"] += 1
            counts[g.scorer]["penalty_goals"] += int(g.penalty)
            involvement[g.scorer] += 1
            scorers.add(g.scorer)
            if g.assister is not None:
                side["assists"] += 1
                side["penalty_assists"] += int(g.penalty)
                counts[g.assister]["assists"] += 1
                counts[g.assister]["penalty_assists"] += int(g.penalty)
                involvement[g.assister] += 1
                creators.add(g.assister)
        for c, n in involvement.items():
            counts[c]["one_plus"] += 1
            counts[c]["two_plus"] += int(n >= 2)
            counts[c]["goal_draws"] += int(c in scorers)
            counts[c]["assist_draws"] += int(c in creators)
    if (
        sum(x["goals"] for x in counts.values()) + side["uncovered"] != side["team_goals"]
        or sum(x["assists"] for x in counts.values()) != side["assists"]
    ):
        raise ValueError("team credit mismatch")
    return side, counts


def decision(x: Counts, player: PlayerPredictionV3, e: MinuteEvidence, availability: float) -> Row:
    """The engine conditions on available draws, including unused bench players."""
    n = e.available_trials
    one = x["one_plus"]
    two = x["two_plus"]
    if (
        not 0 <= two <= one <= e.starts + e.sub_appearances <= n <= e.draws
        or not 0 <= availability <= 1
        or (not n and availability > 0)
        or not math.isclose(player.ga_prob_zero, 1 - one / n if n else 1, abs_tol=1e-12)
        or not math.isclose(player.ga_prob_one, (one - two) / n if n else 0, abs_tol=1e-12)
    ):
        raise ValueError("involvement disagrees with simulated distribution")
    totals = {
        "goals": x["goals"],
        "penalty_goals": x["penalty_goals"],
        "assists": x["assists"],
        "p_goal": x["goal_draws"],
        "p_assist": x["assist_draws"],
        "p_return": one,
        "p_multi": two,
        "attack_points": x["goals"] * GOAL_PTS[player.position] + 3 * x["assists"],
    }
    conditional = {k: v / n for k, v in totals.items()} if n else None
    adjusted = {k: v / n * availability if n else 0.0 for k, v in totals.items()}
    return {"counts": x, "conditional": conditional, "decision": adjusted}


def _replay(
    con: duckdb.DuckDBPyConnection,
    a: ProspectivePointsArtifact,
    *,
    prior: Row,
    source_files: dict[str, str],
) -> Row:
    m = a.manifest
    inputs = prepare(con, a, full_horizon=True)
    if (
        m.database_sha256 != prior["database_sha256"]
        or m.live_inputs.bootstrap_payload_sha256 != prior["bootstrap_sha256"]
        or m.as_of != utc_instant(prior["as_of"])
        or inputs.deadline != utc_instant(prior["deadline"])
        or prior["draws"] != max(1400, m.monte_carlo_draws)
        or prior["seed"] != m.base_seed
        or prior["config_sha256"] != m.contracts["player_components"].sha256
    ):
        raise ValueError("forecast differs from original control")
    arm = _Arm("original", {}, True, True, True, True, True)
    evidence: dict[int, list[AttackDraw]] = {}
    simulation = _simulate_arm(inputs, m, prior["draws"], arm, attack_evidence=evidence)
    _, players, _, minutes = simulation
    # Reuse the exact original-arm validation, including the fixture and weekly PMFs.
    control: Row = {
        k: [dict(row, variants={}) for row in prior[k]] for k in ("legs", "weeks", "fixtures")
    }
    control["draws"] = prior["draws"]
    _record(control, prior, arm, simulation, set())
    report = {
        k: prior[k]
        for k in (
            "season",
            "gw_from",
            "gw_to",
            "as_of",
            "deadline",
            "config_sha256",
            "database_sha256",
            "bootstrap_sha256",
            "bootstrap_known_at",
            "draws",
            "seed",
            "teams",
        )
    }
    report.update(
        parent_run_id=prior["run_id"],
        parent_created_at=prior["created_at"],
        source_files=source_files,
        arm=POOL,
        interpretation="Original availability, observational replay. No score or model change.",
    )
    weeks = {(w["gw"], w["code"]): w for w in prior["weeks"]}
    if any(len(w["fixtures"]) != 1 for w in weeks.values()):
        raise ValueError("attack overview requires one fixture per player-week")
    legs = {(leg["fixture"], leg["code"]): leg for leg in prior["legs"]}
    sides = []
    rows = []
    for fixture in prior["fixtures"]:
        f = fixture["fixture"]
        gw = fixture["gw"]
        h, t = fixture["home_code"], fixture["away_code"]
        for team, opp, home in ((h, t, True), (t, h, False)):
            codes = {
                code for fix, code in legs if fix == f and legs[fix, code]["team_code"] == team
            }
            draws = [d.home if home else d.away for d in evidence[f]]
            if len(draws) != prior["draws"]:
                raise ValueError("draw count differs from control")
            side, counts = counts_by_side(draws, codes)
            meta = {"fixture": f, "gw": gw, "team_code": team, "opponent_code": opp, "home": home}
            sides.append(dict(**meta, **side))
            for code in sorted(codes):
                key = f, code
                w = weeks[gw, code]
                p = players[key]
                if p.position != w["position"]:
                    raise ValueError("position mismatch")
                v = legs[key]["variants"][POOL]
                x = decision(counts[code], p, minutes[key], v["availability"])
                rows.append(
                    dict(
                        **meta,
                        code=code,
                        name=w["name"],
                        position=w["position"],
                        availability=v["availability"],
                        available_trials=minutes[key].available_trials,
                        xp=v["decision"]["xp"],
                        minutes=v["decision"]["minutes"],
                        **x,
                    )
                )
    if len(rows) != len(players) or len(sides) != 2 * len(evidence):
        raise ValueError("unmatched attack evidence")
    report.update(sides=sides, legs=rows)
    return report


def seal(report: Row) -> None:
    if report["version"] != VERSION or not utc_instant(report["as_of"]) <= utc_instant(
        report["created_at"]
    ) < utc_instant(report["deadline"]):
        raise ValueError("record before original deadline")
    report["trial_sha256"] = _digest(report)


def _sources() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    paths = [
        Path(__file__),
        root / "scripts/v31_return_trial.py",
        root / "scripts/v31_minutes_review.py",
        root / "docs/comet-v3-1-attack-protocol.md",
    ]
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("forecast", "database", "parent", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    sources = _sources()
    raw = args.forecast.read_bytes()
    prior = read_paired_report(args.parent)
    if (
        prior["run_id"] != PARENT
        or prior["forecast_sha256"] != hashlib.sha256(raw).hexdigest()
        or datetime.now(UTC) >= utc_instant(prior["deadline"])
    ):
        raise ValueError("require the pre-deadline GW16 forward pool and original forecast")
    result = run_copy(
        raw,
        args.database,
        version=VERSION,
        replay=partial(_replay, prior=prior, source_files=sources),
    )
    if sources != _sources():
        raise ValueError("source changed during replay")
    seal(result)
    write_report(args.output, result)
    print(result["trial_sha256"], len(result["legs"]), "player-fixtures")


if __name__ == "__main__":
    main()
