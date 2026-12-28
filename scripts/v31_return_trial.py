"""Freeze the V3.1 on-day and prior-role sensitivities before the opening deadline."""

import argparse
import hashlib
import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import duckdb
from scripts.v31_minutes_review import POOL, POOL_VERSION, read_paired_report
from scripts.v31_preinjury import evidence
from scripts.v31_return_review import summarize

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.jobs.v31_availability_shadow import (
    _Arm,
    _check_lineup_pair,
    _leg,
    _lineup_totals,
    _simulate_arm,
    _Simulation,
    _week,
)
from fpl.jobs.v31_replay import Row, prepare, run_copy, write_report
from fpl.models.player_engine_v3 import MinuteEvidence, PlayerEngineV3
from fpl.validate.v3_evidence_input import unique_fields, utc_instant
from fpl.validate.v3_fixture_availability import audit_availability
from fpl.validate.v31_injury_scenarios import Overrides, injury_scenarios

VERSION = "comet_v3.1_return_roles_1"
type Key = tuple[int, int]
type Roles = dict[Key, tuple[int, int, int]]


def _digest(report: Row) -> str:
    return hashlib.sha256(
        json.dumps(
            {k: v for k, v in report.items() if k != "trial_sha256"},
            sort_keys=True,
            allow_nan=False,
        ).encode()
    ).hexdigest()


def seal(report: Row) -> None:
    stamp = utc_instant(report["created_at"])
    if report["version"] != VERSION or not utc_instant(report["as_of"]) <= stamp < utc_instant(
        report["deadline"]
    ):
        raise ValueError("return trial must precede the original deadline")
    report["trial_sha256"] = _digest(report)


def read_trial(path: Path) -> Row:
    report: Row = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    if _digest(report) != report.get("trial_sha256"):
        raise ValueError("trial digest mismatch")
    seal(report)
    return report


def role_map(engine: PlayerEngineV3, meta: Row, eligible: Overrides) -> Roles:
    """Check the archived start record against the independent retained V3 inputs."""
    roles: Roles = {}
    for raw, row in meta["players"].items():
        if row["reason"] != "supported":
            continue
        code = int(raw)
        season = [p for p in engine._by_code.get(code, []) if p.season == engine._target_season]
        fs = row["fixtures"]
        recent = [p for p in season if p.fixture in fs]
        if (
            len(recent) != 3
            or [p.fixture for p in recent] != fs
            or any(p.team_code != row["club_code"] or not p.starts_observed for p in recent)
            or [p.minutes for p in recent] != row["minutes"]
            or [p.starts for p in recent] != row["start_flags"]
            or sum(p.starts for p in recent) != row["starts"]
        ):
            raise ValueError("start evidence conflict with retained model inputs")
        later = season[season.index(recent[-1]) + 1 :]
        if any(p.starts or p.minutes for p in later):
            row["reason"] = "played_since"
            continue
        if any(p.team_code != row["club_code"] for p in later):
            row["reason"] = "changed_club"
            continue
        for key in eligible:
            if key[1] == code:
                roles[key] = (fs[0], fs[1], fs[2])
    return roles


def check_change(old: Row, new: Row, *, own: bool, affected: bool, allow_flag: bool) -> None:
    if not affected and new != old:
        raise ValueError("unchanged fixture differs from control")
    if not allow_flag and (
        old["availability"] != new["availability"]
        or old["counts"]["available_trials"] != new["counts"]["available_trials"]
    ):
        raise ValueError("unexpected availability change")
    if not own and old["counts"] != new["counts"]:
        raise ValueError("opponent minutes changed")


def _same(actual: Row, saved: Row) -> None:
    if json.dumps(actual, sort_keys=True, allow_nan=False) != json.dumps(
        saved, sort_keys=True, allow_nan=False
    ):
        raise ValueError("archived forward pool replay failed to reproduce")


def _record(
    result: Row, prior: Row, arm: _Arm, simulation: _Simulation, affected: set[Key]
) -> None:
    """Validate and save every matched player, including teammates and unaffected clubs."""
    name = arm.label
    original = name in ("original", "after")
    previous = "inclusive" if name == "role" else "after"
    saved = POOL if name == "original" or not arm.overrides else POOL + "_if_fit_after_notice"
    goals, players, diagnostics, minutes = simulation
    legs = {(leg["fixture"], leg["code"]): leg for leg in result["legs"]}
    fixtures = {g["fixture"]: g for g in result["fixtures"]}
    if (
        players.keys() != legs.keys()
        or minutes.keys() != legs.keys()
        or diagnostics.keys() != fixtures.keys()
    ):
        raise ValueError("incomplete trial coverage")
    sides = {(f, legs[f, c]["team_code"]) for f, c in affected}
    changed = {f for f, c in affected}
    groups: dict[Key, list[MinuteEvidence]] = {}
    for leg, old in zip(result["legs"], prior["legs"], strict=True):
        key = leg["fixture"], leg["code"]
        team = leg["team_code"]
        groups.setdefault((key[0], team), []).append(minutes[key])
        p = players[key]
        if p.code != key[1] or p.team_code != team or minutes[key].draws != result["draws"]:
            raise ValueError("trial player identity or denominator changed")
        base = old["variants"][POOL]
        v = _leg(p, minutes[key], arm.overrides.get(key, base["availability"]))
        if original:
            _same(v, {k: x for k, x in old["variants"][saved].items() if k != "source"})
        else:
            check_change(
                leg["variants"][previous],
                v,
                own=(key[0], team) in sides,
                affected=key[0] in changed,
                allow_flag=name == "inclusive" and key in affected,
            )
        leg["variants"][name] = v
    if goals.keys() != groups.keys():
        raise ValueError("trial team coverage mismatch")
    for game, old in zip(result["fixtures"], prior["fixtures"], strict=True):
        f = game["fixture"]
        diag = diagnostics[f]
        for team in (game["home_code"], game["away_code"]):
            diag["lineups"][str(team)] = _lineup_totals(
                groups[f, team],
                diag["lineups"][str(team)],
                result["draws"],
                timed=True,
                single_forward=True,
                forward_subs=True,
                forward_pool=True,
            )
        if original:
            _same(diag, old["variants"][saved])
        else:
            control = game["variants"][previous]
            if f not in changed:
                _same(diag, control)
            if name == "role":
                _check_lineup_pair({k: v for k, v in control.items() if k != "lineups"}, diag)
        game["variants"][name] = diag
    for wk, old in zip(result["weeks"], prior["weeks"], strict=True):
        week = _week([legs[f, wk["code"]]["variants"][name] for f in wk["fixtures"]])
        if original:
            _same(week, old["variants"][saved])
        wk["variants"][name] = week


def _replay(
    con: duckdb.DuckDBPyConnection,
    a: ProspectivePointsArtifact,
    *,
    raw: bytes,
    prior: Row,
    daily: Path,
    history: Path,
    workers: int,
) -> Row:
    m = a.manifest
    inputs = prepare(con, a, full_horizon=True)
    audit = audit_availability(raw, inputs.bootstrap)
    if (
        prior["forecast_sha256"] != hashlib.sha256(raw).hexdigest()
        or prior["bootstrap_sha256"] != audit["bootstrap_sha256"]
        or prior["database_sha256"] != m.database_sha256
        or prior["seed"] != m.base_seed
        or prior["draws"] != max(1400, m.monte_carlo_draws)
        or utc_instant(prior["as_of"]) != m.as_of
        or utc_instant(prior["deadline"]) != inputs.deadline
        or prior["gw_from"] != m.gw_from
        or prior["gw_to"] != m.gw_to
        or prior["season"] != m.season
        or audit["summary"]["missing"]
        or utc_instant(prior["bootstrap_known_at"]) != m.live_inputs.bootstrap_known_at
    ):
        raise ValueError("forecast and archived controls disagree")
    source = {(leg["fixture"], w["code"]): leg for w in audit["rows"] for leg in w["legs"]}
    if source != {(leg["fixture"], leg["code"]): leg["audit"] for leg in prior["legs"]}:
        raise ValueError("original fixture evidence changed")
    scenarios, screen = injury_scenarios(audit, inputs.bootstrap, player="all", include_day=True)
    after = scenarios.get("if_fit_after_notice", {})
    inclusive = scenarios.get("if_fit_on_or_after", {})
    if not inclusive or sorted(after) != [
        tuple(q) for q in prior["scenarios"].get("if_fit_after_notice", [])
    ]:
        raise ValueError("missing eligible cohort or inconsistent control")
    meta = evidence(
        daily,
        history,
        as_of=m.live_inputs.bootstrap_known_at,
        bootstrap=inputs.bootstrap,
        codes={c for f, c in inclusive},
    )
    roles = role_map(inputs.runtime.player_engine, meta, inclusive)
    arms = [
        _Arm(
            name,
            overrides,
            True,
            True,
            True,
            True,
            True,
            roles if name == "role" and roles else None,
        )
        for name, overrides in (
            ("original", {}),
            ("after", after),
            ("inclusive", inclusive),
            ("role", inclusive),
        )
    ]
    result = {
        k: prior[k]
        for k in (
            "season",
            "gw_from",
            "gw_to",
            "as_of",
            "deadline",
            "bootstrap_sha256",
            "bootstrap_known_at",
            "database_sha256",
            "draws",
            "seed",
            "teams",
            "config_sha256",
            "source_commit",
        )
    }
    result.update(
        injury_screen=screen,
        preinjury=meta,
        prior_run_id=prior["run_id"],
        interventions={"on_date": sorted(inclusive.keys() - after.keys()), "role": sorted(roles)},
        interpretation="Joint conditional scenarios only. No recovery probabilities or scoring.",
    )
    for field in ("legs", "weeks", "fixtures"):
        result[field] = [dict(row, variants={}) for row in prior[field]]
    simulate = partial(_simulate_arm, inputs, m, prior["draws"])
    with ProcessPoolExecutor(
        max_workers=min(workers, 4), mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        for arm, sim in zip(arms, pool.map(simulate, arms), strict=True):
            affected = set(roles) if arm.label == "role" else inclusive.keys() - after.keys()
            _record(result, prior, arm, sim, affected)
    return result


def _sources() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    paths = [
        Path(__file__).resolve(),
        root / "docs/comet-v3-1-return-role-protocol.md",
        *(
            root / "scripts" / ("v31_" + n + ".py")
            for n in (
                "minutes_review",
                "return_review",
                "preinjury",
                "injury_coverage",
                "recovery_history",
            )
        ),
    ]
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("forecast", "database", "prior", "daily", "history", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    if args.workers < 1:
        raise ValueError("positive workers required")
    sources = _sources()
    prior_sha = hashlib.sha256(args.prior.read_bytes()).hexdigest()
    prior = read_paired_report(args.prior)
    if (
        prior["version"] != POOL_VERSION
        or prior["injury_return"] != "all"
        or utc_instant(prior["created_at"]) > datetime.now(UTC)
        or datetime.now(UTC) >= utc_instant(prior["deadline"])
    ):
        raise ValueError("require a pre-deadline joint pool control")
    summarize(prior)
    raw = args.forecast.read_bytes()
    result = run_copy(
        raw,
        args.database,
        version=VERSION,
        replay=partial(
            _replay,
            raw=raw,
            prior=prior,
            daily=args.daily,
            history=args.history,
            workers=args.workers,
        ),
    )
    if _sources() != sources or hashlib.sha256(args.prior.read_bytes()).hexdigest() != prior_sha:
        raise ValueError("return protocol or prior changed during replay")
    result.update(source_files=sources, prior_sha256=prior_sha)
    seal(result)
    write_report(args.output, result)
    print("Pre-deadline conditional trial", result["trial_sha256"])


if __name__ == "__main__":
    main()
