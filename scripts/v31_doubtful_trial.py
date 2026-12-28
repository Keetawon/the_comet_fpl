"""Freeze paired V3.1 hypothetical returns with independently corroborated doubtful zeros."""

import argparse
import hashlib
import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Literal

import duckdb
from scripts.v31_doubtful_evidence import evidence
from scripts.v31_minutes_review import POOL
from scripts.v31_return_trial import _digest, _record, _same, read_trial, role_map

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.jobs.v31_availability_shadow import _Arm, _simulate_arm, _Simulation
from fpl.jobs.v31_replay import Row, prepare, run_copy, write_report
from fpl.models.player_engine_v3 import DoubtfulRole, ReturnRole
from fpl.validate.v3_evidence_input import unique_fields, utc_instant
from fpl.validate.v3_fixture_availability import audit_availability
from fpl.validate.v31_injury_scenarios import Overrides, injury_scenarios

VERSION = "comet_v3.1_doubtful_zeros_1"
# This exercise is paired to one sealed prospective trial, including its actual clock.
PARENT = "14f8ea65de653c4d4fedd8941359cde65dd71e130b3e94a446d5a35f857cfb6b"
METHODS: tuple[Literal["weight", "absence", "full"], ...] = ("weight", "absence", "full")
_KEYS = ("legs", "weeks", "fixtures")
type Roles = dict[tuple[int, int], ReturnRole]


def interventions(
    meta: Row, eligible: Overrides, restored: dict[tuple[int, int], tuple[int, int, int]]
) -> dict[str, Roles]:
    players = meta["players"]
    if (
        not eligible
        or any(v != 1 for v in eligible.values())
        or {str(c) for f, c in eligible} != players.keys()
        or not restored.keys() <= eligible.keys()
        or any((v["reason"] == "linked") != bool(v["fixtures"]) for v in players.values())
    ):
        raise ValueError("return evidence and eligible roster disagree")
    plans: dict[str, Roles] = {"inclusive": {}, "role": dict(restored)}
    for method in METHODS:
        plans[method] = {
            (f, c): DoubtfulRole(tuple(players[str(c)]["fixtures"]), method)
            for f, c in eligible
            if players[str(c)]["reason"] == "linked"
        }
    return plans


def verify_time(result: Row) -> None:
    if not (
        utc_instant(result["as_of"])
        <= utc_instant(result["parent_created_at"])
        <= utc_instant(result["created_at"])
        < utc_instant(result["deadline"])
    ):
        raise ValueError("trial must follow the parent and precede its deadline")


def read_result(path: Path) -> Row:
    result: Row = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    if (
        result.get("version") != VERSION
        or result.get("parent_sha256") != PARENT
        or _digest(result) != result.get("trial_sha256")
    ):
        raise ValueError("invalid trial identity or digest")
    verify_time(result)
    return result


def adapter(parent: Row) -> Row:
    """Restore the in-memory leg contract required by the prior replay's verifier."""
    legs = []
    for leg in parent["legs"]:
        variants = leg["variants"]
        baseline = variants["inclusive"].copy()
        for field in ("conditional", "decision"):
            item = baseline[field]
            if item is not None:
                baseline[field] = dict(item, pmf=tuple(item["pmf"]))
        legs.append(
            dict(leg, variants={**variants, POOL: variants["original"], "inclusive": baseline})
        )
    return dict(parent, legs=legs)


def record_arm(
    result: Row, prior: Row, label: str, arm: _Arm, roles: Roles, sim: _Simulation
) -> None:
    # _record verifies a single start-role change relative to the inclusive control.
    # Keep its two-slot working layout separate from the five stored variants.
    working = {**result}
    for key in _KEYS:
        working[key] = [
            dict(row, variants={"inclusive": row["variants"]["inclusive"]}) for row in prior[key]
        ]
    _record(working, prior, arm, sim, set(roles))
    for key in _KEYS:
        for old, temp, dest in zip(prior[key], working[key], result[key], strict=True):
            v = temp["variants"]["role"]
            if label in ("role", "inclusive"):
                _same(v, old["variants"][label])
            dest["variants"][label] = v


def _sources() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    paths = [
        Path(__file__).resolve(),
        root / "docs/comet-v3-1-doubtful-protocol.md",
        root / "scripts/v31_doubtful_evidence.py",
        root / "scripts/v31_return_trial.py",
    ]
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def _run(
    con: duckdb.DuckDBPyConnection,
    a: ProspectivePointsArtifact,
    *,
    raw: bytes,
    prior: Row,
    workers: int,
    sources: dict[str, str],
) -> Row:
    m = a.manifest
    if (
        prior["forecast_sha256"] != hashlib.sha256(raw).hexdigest()
        or m.database_sha256 != prior["database_sha256"]
        or prior["seed"] != m.base_seed
        or prior["bootstrap_sha256"] != m.live_inputs.bootstrap_payload_sha256
        or utc_instant(prior["as_of"]) != m.as_of
        or prior["draws"] != max(1400, m.monte_carlo_draws)
    ):
        raise ValueError("wrong original forecast or simulation")
    inputs = prepare(con, a, full_horizon=True)
    audit = audit_availability(raw, inputs.bootstrap)
    scenarios, screen = injury_scenarios(audit, inputs.bootstrap, player="all", include_day=True)
    eligible = scenarios["if_fit_on_or_after"]
    expected = {
        (leg["fixture"], leg["code"])
        for leg in prior["legs"]
        if leg["variants"]["inclusive"]["availability"]
        != leg["variants"]["original"]["availability"]
    }
    if (
        eligible.keys() != expected
        or screen != prior["injury_screen"]
        or inputs.deadline != utc_instant(prior["deadline"])
        or audit["summary"]["missing"]
    ):
        raise ValueError("trial inputs or timing differ from parent")
    meta = evidence(con, a, inputs, {c for f, c in eligible})
    restored = role_map(
        inputs.runtime.player_engine, json.loads(json.dumps(prior["preinjury"])), eligible
    )
    if sorted(restored) != [tuple(q) for q in prior["interventions"]["role"]]:
        raise ValueError("pre-injury control cohort changed")
    plans = interventions(meta, eligible, restored)
    prior = adapter(prior)
    result = {
        k: prior[k]
        for k in (
            "season",
            "as_of",
            "gw_from",
            "gw_to",
            "deadline",
            "bootstrap_sha256",
            "bootstrap_known_at",
            "teams",
            "config_sha256",
            "database_sha256",
            "draws",
            "seed",
            "injury_screen",
        )
    }
    result.update(
        parent_created_at=prior["created_at"],
        parent_sha256=prior["trial_sha256"],
        evidence=meta,
        linked_legs=sorted(plans["weight"]),
        source_files=sources,
        interpretation="Joint assumed eligibility. No fit probabilities or accuracy comparison.",
    )
    for key in _KEYS:
        result[key] = [dict(row, variants={}) for row in prior[key]]
    arms = [
        _Arm("role", eligible, True, True, True, True, True, plan or None)
        for plan in plans.values()
    ]
    simulate = partial(_simulate_arm, inputs, m, prior["draws"])
    with ProcessPoolExecutor(
        max_workers=min(workers, len(arms)), mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        for label, arm, sim in zip(plans, arms, pool.map(simulate, arms), strict=True):
            record_arm(result, prior, label, arm, plans[label], sim)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("forecast", "database", "parent", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    if args.workers < 1:
        raise ValueError("workers must be positive")
    prior = read_trial(args.parent)
    if prior["trial_sha256"] != PARENT or datetime.now(UTC) >= utc_instant(prior["deadline"]):
        raise ValueError("require the pre-deadline GW16 role trial")
    sources = _sources()
    raw = args.forecast.read_bytes()
    result = run_copy(
        raw,
        args.database,
        version=VERSION,
        replay=partial(_run, raw=raw, prior=prior, workers=args.workers, sources=sources),
    )
    if sources != _sources():
        raise ValueError("source changed during replay")
    verify_time(result)
    result["trial_sha256"] = _digest(result)
    if datetime.now(UTC) >= utc_instant(result["deadline"]):
        raise ValueError("missed trial deadline")
    write_report(args.output, result)
    print(result["trial_sha256"], len(result["linked_legs"]), "linked player-fixtures")


if __name__ == "__main__":
    main()
