"""Offline V3.1 fixture availability and minutes. Conditional scenarios never change a forecast."""

import argparse
import hashlib
import math
import multiprocessing
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path

import duckdb

from fpl.artifacts.prospective_points import (
    ForecastArtifactManifest,
    ProspectivePointsArtifact,
    _convolve,
)
from fpl.artifacts.v3_score_evidence import read_score_evidence
from fpl.jobs.v31_replay import ReplayInputs, Row, check_pmf, prepare, run_copy, write_report
from fpl.models.player_engine_v3 import (
    AttackDraw,
    MinuteEvidence,
    PlayerPredictionV3,
    ReturnRole,
    ScoringObserver,
)
from fpl.models.v3_production_adapter import predict_horizon_v3
from fpl.validate.v3_fixture_availability import audit_availability
from fpl.validate.v31_injury_scenarios import Selection, injury_scenarios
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


def _check_lineup_pair(control: Row, candidate: Row) -> None:
    """Hold the whole team model fixed at the matching availability setting."""
    if control != {k: v for k, v in candidate.items() if k != "lineups"}:
        raise ValueError("team forecast changed under the same availability")


def _forward_counts(stats: Row, draws: int, *, bench: bool, pool: bool = False) -> Row:
    """Separate forward decision evidence from the shared lineup diagnostics."""
    keys = {
        "mixed_draws",
        "switchable_draws",
        "forced_start_draws",
        "forced_bench_draws",
        "mixed_starts",
        "restored_draws",
        "clipped_draws",
    }
    if bench:
        keys.add("forward_subs_used")
    if pool:
        keys.add("pool_draws")
    error = "inconsistent forward lineup totals"
    if any(type(stats.get(k)) is not int or not 0 <= stats[k] <= draws for k in keys):
        raise ValueError(error)
    mixed = stats["mixed_draws"]
    switchable = stats["switchable_draws"]
    forced = stats["forced_start_draws"]
    selected = stats["mixed_starts"]
    if (
        mixed != switchable + forced + stats["forced_bench_draws"]
        or not forced <= selected <= forced + switchable
        or stats["restored_draws"] > selected - forced
        or stats["clipped_draws"] > mixed
        or (pool and stats["pool_draws"] > mixed)
        or (bench and stats["forward_subs_used"] > mixed - selected)
    ):
        raise ValueError(error)
    for k in ("pooled_start_sum", "feasible_start_sum"):
        value = stats.get(k)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value <= mixed
        ):
            raise ValueError(error)
        keys.add(k)
    if abs(stats["pooled_start_sum"] - stats["feasible_start_sum"]) > stats["clipped_draws"] + 1e-8:
        raise ValueError(error)
    return {k: v for k, v in stats.items() if k not in keys}


def _lineup_totals(
    players: list[MinuteEvidence],
    stats: Row,
    draws: int,
    *,
    timed: bool = False,
    single_forward: bool = False,
    forward_subs: bool = False,
    forward_pool: bool = False,
) -> Row:
    """Conservation concerns realized trials, before any availability reweighting."""
    original = stats
    if single_forward:
        stats = _forward_counts(original, draws, bench=forward_subs, pool=forward_pool)
    minutes = sum(p.total_minutes for p in players)
    starts = sum(p.starts for p in players)
    subs = sum(p.sub_appearances for p in players)
    counters = {"fallback_draws", "relaxed_draws", "flex_draws"}
    required = counters | {"cross_role_subs"}
    if timed:
        required |= {"timed_subs", "short_subs"}
    if (
        draws <= 0
        or any(p.draws != draws for p in players)
        or minutes != 990 * draws
        or starts != 11 * draws
        or not 0 <= subs <= 5 * draws
        or stats.keys() != required
        or any(type(n) is not int or n < 0 for n in stats.values())
        or any(stats[k] > draws for k in counters)
        or stats["cross_role_subs"] > subs
        or (forward_subs and original["forward_subs_used"] > stats["cross_role_subs"])
        or (timed and not stats["short_subs"] <= stats["timed_subs"] <= subs)
    ):
        raise ValueError("inconsistent lineup totals or diagnostics")
    return {**original, "starts": starts, "total_minutes": minutes, "sub_appearances": subs}


def _check_timing(control: Row, candidate: Row) -> None:
    for key in ("draws", "available_trials", "starts", "sub_appearances", "sixty_plus"):
        if control["counts"][key] != candidate["counts"][key]:
            raise ValueError("substitution timing changed selection or 60+ exposure")


def _check_forward_pair(
    control: Row,
    candidate: Row,
    *,
    position: str,
    eligible_side: bool,
    eligible_match: bool,
    bench: bool,
) -> None:
    """Other clubs can see point effects from an opponent's changed allocation."""
    old, new = control["counts"], candidate["counts"]
    if (
        (not eligible_side and old != new)
        or ((bench or position in ("GK", "DEF")) and old["starts"] != new["starts"])
        or (not eligible_match and {**control, "source": None} != {**candidate, "source": None})
    ):
        raise ValueError("single forward experiment changed protected decisions")


@dataclass(frozen=True, slots=True)
class _Arm:
    label: str
    overrides: dict[Key, float]
    paired_lineups: bool
    timed: bool
    single_forward: bool = False
    forward_subs: bool = False
    forward_pool: bool = False
    return_roles: Mapping[Key, ReturnRole] | None = None


type _Simulation = tuple[
    dict[Key, tuple[float, ...]],
    dict[Key, PlayerPredictionV3],
    dict[int, Row],
    dict[Key, MinuteEvidence],
]


def _simulate_arm(
    inputs: ReplayInputs,
    m: ForecastArtifactManifest,
    draws: int,
    arm: _Arm,
    *,
    attack_evidence: dict[int, list[AttackDraw]] | None = None,
    scoring_observer: ScoringObserver | None = None,
) -> _Simulation:
    minutes: dict[Key, MinuteEvidence] = {}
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
        paired_trials=arm.label != "v3",
        paired_lineups=arm.paired_lineups,
        cameo_timing=arm.timed,
        single_forward=arm.single_forward,
        forward_subs=arm.forward_subs,
        forward_pool=arm.forward_pool,
        return_roles=arm.return_roles,
        coherent_exposure=arm.paired_lineups,
        minute_evidence=minutes,
        attack_evidence=attack_evidence,
        scoring_observer=scoring_observer,
        fixture_availability=arm.overrides or None,
    )
    return goals, players, diagnostics, minutes


def _replay(
    con: duckdb.DuckDBPyConnection,
    artifact: ProspectivePointsArtifact,
    *,
    forecast: bytes,
    evidence: bytes | None,
    what_if_code: int | None,
    injury_return: Selection | None = None,
    lineups: bool = False,
    cameo_timing: bool = False,
    single_forward: bool = False,
    forward_subs: bool = False,
    forward_pool: bool = False,
    workers: int = 1,
) -> Row:
    if (
        (single_forward and not cameo_timing)
        or (forward_subs and not single_forward)
        or (forward_pool and not forward_subs)
    ):
        raise ValueError("forward cases require the preceding paired control")
    if workers < 1:
        raise ValueError("workers must be positive")
    if cameo_timing and not lineups:
        raise ValueError("cameo timing requires --lineups")
    m = artifact.manifest
    inputs = prepare(con, artifact, full_horizon=True)
    audit = audit_availability(forecast, inputs.bootstrap, evidence)
    if audit["summary"]["missing"]:
        raise ValueError("require all player legs including doubles")
    injury_metadata: Row = {}
    if injury_return is None:
        scenarios = suspension_scenarios(audit, inputs.bootstrap, what_if_code=what_if_code)
    else:
        scenarios, screen = injury_scenarios(audit, inputs.bootstrap, player=injury_return)
        injury_metadata = {
            "injury_return": injury_return,
            "injury_screen": screen,
            "injury_assumptions": (
                "Opening GW unchanged. Assume fitness for later fixtures strictly after the UK "
                "advisory date or one fixture later. No recovery probabilities. "
                "Multiple returns are joint scenarios. Missing arms retain the control."
            ),
        }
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
    # Each lineup arm has a control with exactly the same availability overrides.
    matches: dict[str, str] = {}
    timed_controls: dict[str, str] = {}
    single_controls: dict[str, str] = {}
    bench_controls: dict[str, str] = {}
    pool_controls: dict[str, str] = {}
    if lineups:
        matches = {"lineup": "paired_v3", **{f"lineup_{s}": s for s in scenarios}}
        if cameo_timing:
            timed_controls = {f"timed_{arm}": arm for arm in matches}
            matches.update({arm: matches[ref] for arm, ref in timed_controls.items()})
        if single_forward:
            single_controls = {f"single_{fixed}": timed for timed, fixed in timed_controls.items()}
            matches.update({name: matches[ref] for name, ref in single_controls.items()})
        if forward_subs:
            bench_controls = {f"bench_{name}": name for name in single_controls}
            matches.update({name: matches[ref] for name, ref in bench_controls.items()})
        if forward_pool:
            pool_controls = {
                name.replace("bench_single_lineup", "pool_lineup", 1): name
                for name in bench_controls
            }
            matches.update({name: matches[ref] for name, ref in pool_controls.items()})
        runs.update({name: runs[ref] for name, ref in matches.items()})
    forward_controls = single_controls | bench_controls | pool_controls
    arms = [
        _Arm(
            key,
            changes,
            key in matches,
            key in timed_controls or key in forward_controls,
            key in forward_controls,
            key in bench_controls or key in pool_controls,
            key in pool_controls,
        )
        for key, changes in runs.items()
    ]
    simulate = partial(_simulate_arm, inputs, m, draws)
    # Only prepared, cutoff-known objects cross process boundaries. Spawn workers
    # without inheriting a database connection and keep control order deterministic.
    if workers > 1:
        with ProcessPoolExecutor(
            max_workers=min(workers, len(arms)), mp_context=multiprocessing.get_context("spawn")
        ) as pool:
            simulations = list(pool.map(simulate, arms))
    else:
        simulations = [simulate(arm) for arm in arms]
    for arm, simulation in zip(arms, simulations, strict=True):
        label, overrides = arm.label, arm.overrides
        paired_lineups = arm.paired_lineups
        goals, players, diagnostics, minutes = simulation
        changed = {fixture for fixture, _ in overrides}
        changed_sides = {(k[0], saved[k].team_code) for k in overrides}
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
        if paired_lineups:
            by_side: dict[Key, list[MinuteEvidence]] = {}
            for k, counts in minutes.items():
                club = saved[k].team_code
                if club is None:
                    raise ValueError("unknown lineup club")
                by_side.setdefault((k[0], club), []).append(counts)
            if by_side.keys() != teams.keys():
                raise ValueError("incomplete lineup sides")
            for (fix, team), group in by_side.items():
                stats = diagnostics[fix]["lineups"]
                stats[str(team)] = _lineup_totals(
                    group,
                    stats[str(team)],
                    draws,
                    timed=arm.timed,
                    single_forward=arm.single_forward,
                    forward_subs=arm.forward_subs,
                    forward_pool=arm.forward_pool,
                )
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
            if paired_lineups:
                if diag["lineups"].keys() != {
                    str(fixtures[fix]["home_code"]),
                    str(fixtures[fix]["away_code"]),
                }:
                    raise ValueError("unexpected club lineup")
                _check_lineup_pair(fixtures[fix]["variants"][matches[label]], diag)
                if arm.forward_pool:
                    prior = fixtures[fix]["variants"][pool_controls[label]]["lineups"]
                    for club, current in diag["lineups"].items():
                        if (
                            current["mixed_draws"]
                            != prior[club]["mixed_draws"] + current["pool_draws"]
                        ):
                            raise ValueError("forward pool changed the lone-forward cohort")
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
            if paired_lineups:
                old = variants[matches[label]]
                if old["counts"]["available_trials"] != minutes[k].available_trials:
                    raise ValueError("lineup changed availability draws")
                if label in timed_controls:
                    _check_timing(variants[timed_controls[label]], value)
                if arm.single_forward:
                    counters = diagnostics[ref.fixture]["lineups"]
                    counter = "pool_draws" if arm.forward_pool else "mixed_draws"
                    _check_forward_pair(
                        variants[forward_controls[label]],
                        value,
                        position=p.position,
                        eligible_side=bool(counters[str(ref.team_code)][counter]),
                        eligible_match=any(c[counter] for c in counters.values()),
                        bench=label in bench_controls,
                    )
                if overrides:
                    base = variants[label.removesuffix("_" + matches[label])]
                    _check_pair(base, value, changed=ref.fixture in changed)
                    if (ref.fixture, ref.team_code) not in changed_sides and (
                        base["counts"] != value["counts"]
                    ):
                        raise ValueError("lineup changed opponent minutes")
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
        **injury_metadata,
        **(
            {
                "pool_interpretation": (
                    "Compare pool_lineup with bench_single_lineup at the same availability. "
                    "pool_draws counts multi-forward trials. mixed_draws includes lone forwards."
                )
            }
            if forward_pool
            else {}
        ),
        "scenarios": {label: sorted(changes) for label, changes in scenarios.items()},
        **(
            {
                "forward_controls": forward_controls,
                "forward_interpretation": (
                    "Compare single_lineup to timed_lineup for starts and bench_single_lineup "
                    "to single_lineup for substitutions. Match availability across arms."
                ),
            }
            if single_forward
            else {}
        ),
        **(
            {
                "timing_controls": timed_controls,
                "recent_cameo_lengths": {
                    str(team): inputs.runtime.player_engine.recent_cameo_lengths(team)
                    for team in sorted(inputs.names)
                },
            }
            if cameo_timing
            else {}
        ),
        **(
            {
                "lineup_controls": matches,
                "recent_starting_roles": {
                    str(team): inputs.runtime.player_engine.recent_lineup_shapes(team)
                    for team in sorted(inputs.names)
                },
                "lineup_interpretation": (
                    "Compare each return with the same lineup method at original availability. "
                    "Role counts use FPL positions. "
                    "The lineup arms also use shared goal times. No return is verified."
                ),
            }
            if lineups
            else {}
        ),
        "interpretation": (
            "Conditional only. No verified clearance. Use paired_v3 for V3 scenarios and "
            "the corresponding lineup control for each V3.1 scenario."
            if lineups
            else "Conditional only. No verified clearance. Compare to paired_v3."
        ),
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
    injury_return: Selection | None = None,
    lineups: bool = False,
    cameo_timing: bool = False,
    single_forward: bool = False,
    forward_subs: bool = False,
    forward_pool: bool = False,
    workers: int = 1,
) -> Row:
    version = "comet_v3.1_lineups_1" if lineups else "comet_v3.1_availability_1"
    if cameo_timing:
        version = "comet_v3.1_lineups_cameos_1"
    if single_forward:
        version = "comet_v3.1_single_forward_1"
    if injury_return is not None:
        if evidence is not None or what_if_code is not None:
            raise ValueError("cannot mix injury and suspension scenarios")
        version = "comet_v3.1_injury_returns_1"
    if forward_pool:
        if not forward_subs:
            raise ValueError("forward pool requires the forward substitute control")
        version = "comet_v3.1_forward_pool_1"
    return run_copy(
        forecast,
        database,
        version=version,
        replay=partial(
            _replay,
            forecast=forecast,
            evidence=evidence,
            what_if_code=what_if_code,
            injury_return=injury_return,
            lineups=lineups,
            cameo_timing=cameo_timing,
            single_forward=single_forward,
            forward_subs=forward_subs,
            forward_pool=forward_pool,
            workers=workers,
        ),
    )


def _injury_selection(value: str) -> Selection:
    if value == "all":
        return "all"
    if not value.isascii() or not value.isdecimal() or int(value) <= 0:
        raise argparse.ArgumentTypeError("expected all or a positive player code")
    return int(value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecast", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--lineups", action="store_true", help="Also run paired XIs and linked replacements"
    )
    mode = parser.add_mutually_exclusive_group()
    parser.add_argument(
        "--cameo-timing", action="store_true", help="Test observed short appearances with --lineups"
    )
    mode.add_argument("--what-if-code", type=int)
    mode.add_argument("--evidence", type=Path)
    parser.add_argument(
        "--injury-return",
        type=_injury_selection,
        metavar="CODE_OR_ALL",
        help="Compare hypothetical injury returns after an advisory date and one fixture later",
    )
    parser.add_argument("--workers", type=int, default=1, help="Parallel replay processes")
    parser.add_argument(
        "--single-forward",
        action="store_true",
        help="Test one joint forward selection with --cameo-timing",
    )
    parser.add_argument(
        "--forward-subs",
        action="store_true",
        help="Also test midfield replacements with --single-forward",
    )
    parser.add_argument(
        "--forward-pool", action="store_true", help="Test a shared forward slot with --forward-subs"
    )
    args = parser.parse_args()
    if args.forward_pool and not args.forward_subs:
        parser.error("--forward-pool requires --forward-subs")
    if args.injury_return is not None and (
        args.what_if_code is not None or args.evidence is not None
    ):
        parser.error("cannot mix injury and suspension scenarios")
    if args.forward_subs and not args.single_forward:
        parser.error("--forward-subs requires --single-forward")
    if args.single_forward and not args.cameo_timing:
        parser.error("--single-forward requires --cameo-timing")
    if args.cameo_timing and not args.lineups:
        parser.error("--cameo-timing requires --lineups")
    if args.output.exists():
        raise FileExistsError(args.output)
    result = run_availability(
        args.forecast.read_bytes(),
        args.database,
        evidence=args.evidence.read_bytes() if args.evidence else None,
        what_if_code=args.what_if_code,
        injury_return=args.injury_return,
        lineups=args.lineups,
        cameo_timing=args.cameo_timing,
        single_forward=args.single_forward,
        forward_subs=args.forward_subs,
        forward_pool=args.forward_pool,
        workers=args.workers,
    )
    write_report(args.output, result)
    print(
        f"Engineering replay {result['run_id']} | {len(result['legs'])} player fixtures | "
        f"{len(result['scenarios'])} conditional scenarios"
    )


if __name__ == "__main__":
    main()
