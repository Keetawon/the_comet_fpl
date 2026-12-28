"""Seal a matched own-goal sensitivity before the first deadline, without publication."""

import argparse
import hashlib
import math
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import duckdb
from scripts.v31_attack_review import read_trial as read_attacks
from scripts.v31_attack_trial import PARENT, counts_by_side, decision
from scripts.v31_minutes_review import POOL, read_paired_report
from scripts.v31_own_goal_prior import prior
from scripts.v31_own_goal_shadow import Changes, OwnGoalObserver
from scripts.v31_return_trial import _digest, _record, _same

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.jobs.v31_availability_shadow import _Arm, _simulate_arm
from fpl.jobs.v31_replay import Row, prepare, run_copy, write_report
from fpl.models.player_engine_v3 import AttackDraw
from fpl.validate.v3_evidence_input import utc_instant

VERSION = "comet_v3.1_own_goals_1"


def projection(x: Changes, leg: Row, pmf: list[float], replicates: int) -> Row:
    """Apply paired count differences to availability-adjusted control marginals."""
    n = leg["available_trials"] * replicates
    availability = leg["availability"]
    if (not n and (availability or x != Changes())) or (n and not availability):
        raise ValueError("absent player received simulated credit")
    w = availability / n if n else 0.0
    base = leg["decision"]
    result: Row = {
        "goals": base["goals"] - w * x.removed,
        "p_return": base["p_return"] - w * x.return_loss,
        "p_multi": base["p_multi"] - w * x.multi_loss,
        "own_goals": w * x.liability,
    }
    if (
        not -1e-12 <= result["p_multi"] <= result["p_return"] + 1e-12 <= 1 + 2e-12
        or result["goals"] < -1e-12
    ):
        raise ValueError("invalid contribution counts")
    for k in ("goals", "p_return", "p_multi"):
        result[k] = max(0.0, result[k])
    for arm, delta in (("credit", x.credit), ("full", x.full)):
        prob = [v + w * delta.pmf[i] for i, v in enumerate(pmf)]
        mean = leg["xp"] + w * delta.points
        if (
            any(i < 0 or i >= len(pmf) for i in delta.pmf)
            or sum(delta.pmf.values()) != 0
            or sum(i * v for i, v in delta.pmf.items()) != delta.points
            or min(prob) < -1e-12
            or not math.isclose(math.fsum(prob), 1.0, abs_tol=1e-12)
            or not math.isclose(math.fsum(i * v for i, v in enumerate(prob)), mean, abs_tol=1e-12)
        ):
            raise ValueError("score distribution mismatch")
        result[arm] = {
            "xp": max(0.0, mean),
            "pmf": [max(0.0, p) for p in prob],
            "unbounded_shift": w * delta.unbounded,
            "bonus_shift": w * delta.bonus,
        }
    return result


def _replay(
    con: duckdb.DuckDBPyConnection,
    a: ProspectivePointsArtifact,
    *,
    pool: Row,
    attacks: Row,
    history: Row,
    files: Row,
) -> Row:
    m = a.manifest
    inputs = prepare(con, a, full_horizon=True)
    if (
        pool["database_sha256"] != m.database_sha256
        or pool["bootstrap_sha256"] != m.live_inputs.bootstrap_payload_sha256
        or pool["seed"] != m.base_seed
        or pool["draws"] != max(1400, m.monte_carlo_draws)
        or utc_instant(pool["as_of"]) != m.as_of
        or utc_instant(pool["deadline"]) != inputs.deadline
        or pool["config_sha256"] != m.contracts["player_components"].sha256
    ):
        raise ValueError("original control inputs changed")
    observer = OwnGoalObserver(history, seed=m.base_seed, cap=m.fixture_points_support_max)
    evidence: dict[int, list[AttackDraw]] = {}
    arm = _Arm("original", {}, True, True, True, True, True)
    sim = _simulate_arm(
        inputs, m, pool["draws"], arm, attack_evidence=evidence, scoring_observer=observer
    )
    _, players, _, minutes = sim
    control: Row = {
        k: [dict(row, variants={}) for row in pool[k]] for k in ("legs", "weeks", "fixtures")
    }
    control["draws"] = pool["draws"]
    _record(control, pool, arm, sim, set())
    base = {
        (leg["fixture"], leg["code"]): leg["variants"][POOL]["decision"] for leg in pool["legs"]
    }
    legs = {(x["fixture"], x["code"]): x for x in attacks["legs"]}
    if (
        legs.keys() != players.keys()
        or len(legs) != len(attacks["legs"])
        or observer.draws != {g["fixture"]: pool["draws"] for g in pool["fixtures"]}
        or not observer.changes.keys() <= legs.keys()
    ):
        raise ValueError("control coverage changed")
    stats = observer.stats
    n = observer.replicates
    for side in attacks["sides"]:
        f = side["fixture"]
        codes = {
            c for fix, c in legs if fix == f and legs[fix, c]["team_code"] == side["team_code"]
        }
        actual, counts = counts_by_side(
            [d.home if side["home"] else d.away for d in evidence[f]], codes
        )
        _same(actual, {k: side[k] for k in actual})
        for c in codes:
            leg = legs[f, c]
            record = decision(counts[c], players[f, c], minutes[f, c], leg["availability"])
            _same(record, {k: leg[k] for k in record})
    for k, fld in (("goals", "team_goals"), ("assists", "assists"), ("penalties", "penalty_goals")):
        if stats[k] != n * sum(x[fld] for x in attacks["sides"]):
            raise ValueError("event totals differ from attack control")
    if (
        sum(x.removed for x in observer.changes.values()) != stats["own_goals"]
        or sum(x.liability for x in observer.changes.values()) != stats["own_goals"]
        or stats["own_goals"] > stats["goals"] - stats["penalties"]
    ):
        raise ValueError("unbalanced scorer credit")
    rows = []
    for key, leg in legs.items():
        pmf = base[key]["pmf"]
        x = observer.changes.get(key, Changes())
        candidate = projection(x, leg, pmf, n)
        row = {k: v for k, v in leg.items() if k not in ("conditional", "decision", "counts", "xp")}
        row.update(
            control={"xp": leg["xp"], "pmf": pmf, **leg["decision"]},
            removed_count=x.removed,
            liability_count=x.liability,
            **candidate,
        )
        rows.append(row)
    report = {
        k: attacks[k]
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
            "parent_run_id",
        )
    }
    report.update(
        attack_sha256=attacks["trial_sha256"],
        source_files=files,
        prior=history,
        settings=observer.settings.model_dump(),
        replicate_totals=dict(stats),
        legs=rows,
        interpretation="Team scores, availability and assists held fixed.",
    )
    return report


def _sources() -> Row:
    root = Path(__file__).resolve().parents[1]
    paths = [
        "config/v31_own_goal_shadow.json",
        "config/scoring_2026_27.yaml",
        "docs/comet-v3-1-own-goals-protocol.md",
        *[
            "scripts/v31_" + s + ".py"
            for s in (
                "own_goal_prior",
                "own_goal_shadow",
                "own_goal_trial",
                "attack_review",
                "attack_trial",
                "minutes_review",
                "return_trial",
            )
        ],
    ]
    return {k: hashlib.sha256((root / k).read_bytes()).hexdigest() for k in paths}


def seal(report: Row) -> None:
    if report["version"] != VERSION or not utc_instant(report["as_of"]) <= utc_instant(
        report["created_at"]
    ) < utc_instant(report["deadline"]):
        raise ValueError("trial must precede opening deadline")
    report["trial_sha256"] = _digest(report)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("forecast", "database", "parent", "attacks", "archive", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    files = _sources()
    history = prior(args.archive)
    pool = read_paired_report(args.parent)
    attacks = read_attacks(args.attacks)
    raw = args.forecast.read_bytes()
    if (
        pool["run_id"] != PARENT
        or attacks["parent_run_id"] != pool["run_id"]
        or pool["forecast_sha256"] != hashlib.sha256(raw).hexdigest()
        or datetime.now(UTC) >= utc_instant(pool["deadline"])
    ):
        raise ValueError("require pre-deadline controls from the original forecast")
    report = run_copy(
        raw,
        args.database,
        version=VERSION,
        replay=partial(_replay, pool=pool, attacks=attacks, history=history, files=files),
    )
    if files != _sources():
        raise ValueError("sources changed during run")
    seal(report)
    write_report(args.output, report)
    print(report["trial_sha256"], report["replicate_totals"])


if __name__ == "__main__":
    main()
