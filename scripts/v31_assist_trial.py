"""Seal a matched assist comparison before the first deadline, without publication."""

import argparse
import hashlib
import math
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import duckdb
from scripts.v31_assist_prior import prior
from scripts.v31_assist_shadow import ARMS, AssistObserver, Change
from scripts.v31_attack_review import read_trial as read_attacks
from scripts.v31_attack_trial import PARENT, counts_by_side, decision
from scripts.v31_minutes_review import POOL, read_paired_report
from scripts.v31_return_trial import _digest, _record, _same

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.jobs.v31_availability_shadow import _Arm, _simulate_arm
from fpl.jobs.v31_replay import Row, prepare, run_copy, write_report
from fpl.models.player_engine_v3 import AttackDraw
from fpl.validate.v3_evidence_input import utc_instant

VERSION = "comet_v3.1_assists_1"


def project(delta: Change, leg: Row, pmf: list[float], n: int) -> Row:
    """Store availability-adjusted point and event marginals without reweighting twice."""
    a = leg["availability"]
    total = leg["available_trials"] * n
    if (not total and (a or delta != Change())) or (total and not a):
        raise ValueError("transfer involving absent player")
    scale = a / total if total else 0.0
    dist = [v + scale * delta.pmf[i] for i, v in enumerate(pmf)]
    xp = leg["xp"] + delta.points * scale
    if (
        any(i < 0 or i >= len(pmf) for i in delta.pmf)
        or sum(delta.pmf.values()) != 0
        or sum(k * v for k, v in delta.pmf.items()) != delta.points
        or min(dist) < -1e-12
        or not math.isclose(math.fsum(dist), 1.0, abs_tol=1e-12)
        or not math.isclose(math.fsum(i * v for i, v in enumerate(dist)), xp, abs_tol=1e-12)
    ):
        raise ValueError("changed point distribution inconsistent")
    base = leg["decision"]
    assists = base["assists"] + scale * delta.assists
    p = base["p_assist"] + scale * delta.assisted
    ret = base["p_return"] + scale * delta.returns
    multi = base["p_multi"] + scale * delta.multi
    if (
        min(p, multi) < -1e-12
        or p > assists + 1e-12
        or max(multi, base["p_goal"], p) > ret + 1e-12
        or ret > min(a, p + base["p_goal"]) + 1e-12
        or multi + ret > assists + base["goals"] + 1e-12
    ):
        raise ValueError("inconsistent assist event counts")
    return {
        "assists": max(0.0, assists),
        "goals": base["goals"],
        "p_goal": base["p_goal"],
        "p_assist": max(0.0, p),
        "p_return": max(0.0, ret),
        "p_multi": max(0.0, multi),
        "xp": max(0.0, xp),
        "bonus_shift": delta.bonus * scale,
        "pmf": [max(0.0, v) for v in dist],
        "assist_count_shift": delta.assists,
    }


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
    observer = AssistObserver(
        inputs.runtime.player_engine, history, seed=m.base_seed, cap=m.fixture_points_support_max
    )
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
        or any(not v.keys() <= legs.keys() for v in observer.changes.values())
    ):
        raise ValueError("control coverage changed")
    stats = observer.stats
    n = observer.n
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
        for changes in observer.changes.values():
            if sum(changes[f, c].assists for c in codes if (f, c) in changes):
                raise ValueError("team assist total changed")
    for k, fld in (
        ("goals", "team_goals"),
        ("assists", "assists"),
        ("penalties", "penalty_goals"),
        ("penalty_assists", "penalty_assists"),
    ):
        if stats[k] != sum(x[fld] for x in attacks["sides"]):
            raise ValueError("event totals differ from original")
    rows = []
    for key, leg in legs.items():
        pmf = base[key]["pmf"]
        row = {k: v for k, v in leg.items() if k not in ("conditional", "decision", "counts", "xp")}
        row["control"] = {
            "xp": leg["xp"],
            "pmf": pmf,
            **leg["decision"],
            "assist_count": leg["counts"]["assists"],
        }
        for label in ARMS:
            delta = observer.changes[label].get(key, Change())
            row[label] = project(delta, leg, pmf, n)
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
        events=dict(stats),
        legs=rows,
        factors=observer.params,
        transfers={k: dict(v) for k, v in observer.moves.items()},
        interpretation="Fixed scores, lineups, penalty events and team assist counts.",
    )
    return report


def _sources() -> Row:
    root = Path(__file__).resolve().parents[1]
    paths = [
        "config/v31_assist_shadow.json",
        "config/scoring_2026_27.yaml",
        "docs/comet-v3-1-assists-protocol.md",
        *[
            "scripts/v31_" + s + ".py"
            for s in (
                "own_goal_prior",
                "assist_prior",
                "assist_shadow",
                "assist_trial",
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
    print(report["trial_sha256"], report["events"])


if __name__ == "__main__":
    main()
