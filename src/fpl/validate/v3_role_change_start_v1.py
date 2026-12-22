"""Single, preregistered archive-only V3 role-change experiment."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing
import os
import random
import stat
import subprocess
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
import yaml
from pydantic import BaseModel, ConfigDict

from fpl.features.pit import AsOf, FeatureSource, PointInTimeView
from fpl.jobs.capture_sdp_workload import DDL as COMPETITIVE_DDL
from fpl.models.player_engine_v3 import (
    DoubtfulRole,
    MinuteEvidence,
    PlayerEngineV3,
    PlayerHistoryObs,
    PlayerPredictionV3,
    PreparedPlayerState,
    RosterPlayerTarget,
    _scale_odds_to_sum,
)
from fpl.models.v3_production_adapter import (
    V3PreparedRuntime,
    build_v3_runtime,
    load_v3_engine_config,
    predict_horizon_v3,
)
from fpl.storage.db import connect, table_exists
from fpl.validate.dev_dc_predicted_environment import auc
from fpl.validate.ev_backtest_adapter import extract_target_roster_for_gw
from fpl.validate.metrics import crps
from fpl.validate.prospective_player_history import load_player_history

NAME = "v3_role_change_start_v1"
CONFIG = f"config/{NAME}.yaml"
RESULT = f"results/{NAME}.json"
PREREG = "docs/v3-role-change-start-v1-preregistration.md"
NEW_FILES = {CONFIG, PREREG, f"src/fpl/validate/{NAME}.py", f"tests/test_{NAME}.py"}
ARMS = ("control", "calibration", NAME, "diagnostic_missed")
COEFFICIENTS = ("a", "b", "WON1", "WON2", "SUB", "MISSED")
FIT_WIDTHS = dict(zip(ARMS[1:], (2, 5, 6), strict=True))
POSITIONS = ("GK", "DEF", "MID", "FWD")
PATTERNS = (*COEFFICIENTS[2:], "ALL5", "NONE5")
type Data = dict[str, Any]
type Flags = tuple[int, int, int, int, int, int]
type Key = tuple[int, int]  # fixture, permanent player code


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)


class Reproduction(StrictModel):
    season: str
    gw: int
    fixtures: int
    familywise_frequency_alpha: float


class Simulation(StrictModel):
    draws: int
    base_seed: int
    max_points: int


class Fit(StrictModel):
    feature_l2: float
    logit_input_floor: float
    max_steps: int
    max_gradient: float
    max_halvings: int


class Metrics(StrictModel):
    log_loss_floor: float
    bootstrap_draws: int
    bootstrap_seed: int
    minimum_control_lift: float
    max_position_regression: float
    max_stable_role_regression: float
    max_crps_regression: float


class Settings(StrictModel):
    name: str
    control_commit: str
    fit_seasons: list[str]
    held_out_season: str
    reproduction: Reproduction
    simulation: Simulation
    fit: Fit
    metrics: Metrics


def role_flags(
    history: Sequence[PlayerHistoryObs], target: RosterPlayerTarget, season: str, cutoff: float
) -> Flags | None:
    if target.position == "GK":
        return None
    rows = sorted(
        (
            row
            for row in history
            if row.code == target.code
            and row.season == season
            and row.team_code == target.team_code
            and row.kickoff_ts < cutoff
        ),
        key=lambda row: (row.kickoff_ts, row.fixture),
    )[-5:]
    if len(rows) < 5:
        return None
    long = [row.minutes >= 60 for row in rows]
    latest = rows[-1].minutes
    prior_two = sum(long[:-1]) >= 2
    return (
        int(long[-1] and not long[-2]),
        int(all(long[-2:]) and sum(long[:-2]) <= 1),
        int(1 <= latest < 60 and prior_two),
        int(latest == 0 and prior_two),
        int(all(long)),
        int(not any(long)),
    )


@dataclass(frozen=True, slots=True)
class Starter:
    code: int
    position: str
    raw_healthy: float
    cap: float
    p60_if_started: float


def starter(state: PreparedPlayerState) -> Starter:
    if state.target.avail_prob != 1:
        raise ValueError("archive experiment requires deterministic full availability")
    return Starter(
        state.target.code,
        state.target.position,
        state.raw_healthy_start,
        state.healthy_cap,
        state.p_60_if_start,
    )


def normalized_starts(roster: Sequence[Starter]) -> dict[int, float]:
    """Use the committed solver and ordering from the ordinary V3 simulation."""
    ordered = sorted(roster, key=lambda p: (POSITIONS.index(p.position), -p.raw_healthy, p.code))
    result: dict[int, float] = {}
    for keeper, total in ((True, 1.0), (False, 10.0)):
        group = [p for p in ordered if (p.position == "GK") == keeper]
        probabilities = _scale_odds_to_sum(
            [p.raw_healthy for p in group], [p.cap for p in group], total
        )
        result.update((p.code, x) for p, x in zip(group, probabilities, strict=True))
    return result


def design(control: float, flags: Flags, floor: float) -> tuple[float, ...]:
    p = min(1 - floor, max(floor, control))
    return (1.0, math.log(p) - math.log1p(-p), *flags[:4])


def logistic(x: float) -> float:
    if x >= 0:
        return 1 / (1 + math.exp(-x))
    odds = math.exp(x)
    return odds / (1 + odds)


@dataclass(frozen=True, slots=True)
class Club:
    code: int
    players: tuple[Starter, ...]
    flags: dict[int, Flags]
    control: dict[int, float]

    def raw_override(self, code: int, coefficients: tuple[float, ...], floor: float) -> float:
        x = design(self.control[code], self.flags[code], floor)
        return logistic(sum(b * t for b, t in zip(coefficients, x, strict=False)))

    def after(self, coefficients: tuple[float, ...], floor: float) -> dict[int, float]:
        if not coefficients:
            return self.control
        return normalized_starts(
            [
                replace(p, raw_healthy=self.raw_override(p.code, coefficients, floor))
                if p.code in self.flags
                else p
                for p in self.players
            ]
        )


class RoleStartEngine(PlayerEngineV3):
    """Share the fitted, read-only control state and change one prepared input."""

    def __init__(
        self,
        control: PlayerEngineV3,
        clubs: Mapping[int, Club],
        coefficients: tuple[float, ...],
        floor: float,
    ) -> None:
        super().__init__(control.params)
        self.__dict__.update(control.__dict__)
        self._role_clubs = clubs
        self._role_coefficients = coefficients
        self._role_floor = floor

    def _prepare_club_roster(
        self, roster: Sequence[RosterPlayerTarget], *, doubtful: DoubtfulRole | None = None
    ) -> list[PreparedPlayerState]:
        states = super()._prepare_club_roster(roster, doubtful=doubtful)
        if not states or not self._role_coefficients:
            return states
        if doubtful is not None:
            raise ValueError("experiment does not apply a doubtful role")
        club = self._role_clubs[states[0].target.team_code]
        if tuple(sorted((starter(s) for s in states), key=lambda p: p.code)) != club.players:
            raise ValueError("prepared fixture start inputs differ from the captured control")
        return [
            replace(
                state,
                raw_healthy_start=club.raw_override(
                    state.target.code, self._role_coefficients, self._role_floor
                ),
            )
            if state.target.code in club.flags
            else state
            for state in states
        ]


def solve_information(matrix: list[list[float]], gradient: list[float]) -> list[float]:
    """Pivoted elimination on the small Newton system."""
    rows = [[*row, y] for row, y in zip(matrix, gradient, strict=True)]
    n = len(rows)
    for j in range(n):
        pivot = max(range(j, n), key=lambda i: abs(rows[i][j]))
        rows[j], rows[pivot] = rows[pivot], rows[j]
        scale = rows[j][j]
        if abs(scale) < 1e-12:
            raise ValueError("singular logistic information matrix")
        rows[j] = [value / scale for value in rows[j]]
        for i in range(n):
            if i != j:
                mult = rows[i][j]
                rows[i] = [a - mult * b for a, b in zip(rows[i], rows[j], strict=True)]
    return [row[-1] for row in rows]


type FitRow = tuple[tuple[float, ...], bool]


def fit_coefficients(rows: Sequence[FitRow], width: int, settings: Fit) -> tuple[float, ...]:
    if not rows or {started for _, started in rows} != {False, True}:
        raise ValueError("logistic fit requires both observed start labels")
    data = [(x[:width], started) for x, started in rows]
    beta = [0.0, 1.0, *([0.0] * (width - 2))]
    penalty = settings.feature_l2

    def objective(coefficients: Sequence[float]) -> float:
        total = 0.5 * penalty * sum(b * b for b in coefficients[2:])
        for x, y in data:
            z = sum(a * b for a, b in zip(x, coefficients, strict=True))
            total += max(0.0, -z if y else z) + math.log1p(math.exp(-abs(z)))
        return total

    for _ in range(settings.max_steps):
        gradient = [0.0, 0.0, *[penalty * b for b in beta[2:]]]
        info = [[0.0] * width for _ in beta]
        for i in range(2, width):
            info[i][i] = penalty
        for x, started in data:
            p = logistic(sum(a * b for a, b in zip(x, beta, strict=True)))
            err, variance = p - int(started), p * (1.0 - p)
            for j, xj in enumerate(x):
                gradient[j] += xj * err
                for k in range(j + 1):
                    info[j][k] += xj * x[k] * variance
        if max(abs(g) for g in gradient) <= settings.max_gradient:
            return tuple(beta)
        for j in range(width):
            for k in range(j):
                info[k][j] = info[j][k]
        step = solve_information(info, gradient)
        before = objective(beta)
        for n in range(settings.max_halvings + 1):
            proposal = [a - b * 0.5**n for a, b in zip(beta, step, strict=True)]
            if objective(proposal) <= before + 1e-9:
                beta = proposal
                break
        else:
            raise ValueError("logistic line search did not converge")
    raise ValueError("logistic fit reached its iteration limit")


@dataclass(frozen=True, slots=True)
class Observation:
    fixture: int
    code: int
    club: int
    position: str
    started: bool
    sixty: bool
    points: int


@dataclass(frozen=True, slots=True)
class Fold:
    season: str
    gw: int
    cutoff: datetime
    clubs: dict[int, Club]
    targets: tuple[Observation, ...]


@dataclass(frozen=True, slots=True)
class PreparedFold:
    season: str
    gw: int
    cutoff: datetime
    clubs: dict[int, Club]
    runtime: V3PreparedRuntime
    schedule: pl.DataFrame
    team_map: dict[int, int]
    roster: list[Data]


def open_archive(database: Path) -> duckdb.DuckDBPyConnection:
    con = connect(database, read_only=True)
    try:
        # Historical copies can predate this optional live feed's schema. The
        # historical competitive kickoff archive remains available to the engine.
        if not table_exists(con, "sdp_competitive_match_version"):
            con.execute(COMPETITIVE_DDL.replace("CREATE TABLE", "CREATE TEMP TABLE", 1))
    except BaseException:
        con.close()
        raise
    return con


def archive_schedule(con: duckdb.DuckDBPyConnection, season: str) -> pl.DataFrame:
    # Pin the versioned schedule independently of the unversioned archive rows.
    archive_only = AsOf(datetime(2000, 1, 1, tzinfo=UTC))
    return PointInTimeView(FeatureSource(con), archive_only).schedule(seasons=[season])


def prepare_fold(con: duckdb.DuckDBPyConnection, root: Path, season: str, gw: int) -> PreparedFold:
    schedule = archive_schedule(con, season).filter(pl.col("gw") == gw)
    schedule = schedule.sort(
        ["kickoff_time", "fixture", "was_home"], descending=[False, False, True]
    )
    cutoff = schedule["kickoff_time"].min()
    if not isinstance(cutoff, datetime) or cutoff.utcoffset() is None:
        raise ValueError("observed GW has no aware first kickoff")
    team_map = {
        int(team_id): int(team_code)
        for team_id, team_code in con.execute(
            "SELECT team_id, team_code FROM mart_dim_team WHERE season=? ORDER BY team_id", [season]
        ).fetchall()
    }
    targets = extract_target_roster_for_gw(con, season, gw)
    roster_identity: dict[int, tuple[int, int, str]] = {}
    for target in targets:
        identity = (target.team_id, target.team_code, target.position.value)
        if roster_identity.setdefault(target.code, identity) != identity:
            raise ValueError("same-GW archive roster has contradictory player identities")
    history = load_player_history(con, cutoff)
    value = {
        int(code): int(price)
        for code, price in history.filter(pl.col("value") > 0).select("code", "value").iter_rows()
    }
    roster: list[Data] = [
        {
            "code": code,
            "team_id": team_id,
            "team_code": club,
            "position": position,
            "now_cost": value.get(code, 50),
            "avail_mult": 1.0,
            "web_name": str(code),
        }
        for code, (team_id, club, position) in sorted(roster_identity.items())
    ]
    config, digest = load_v3_engine_config(root / "config")
    runtime = build_v3_runtime(
        con,
        repo=root,
        config=config,
        config_sha256=digest,
        as_of=cutoff,
        season=season,
        player_history=history,
        bootstrap_data={},
        team_map=team_map,
    )
    club_targets: dict[int, list[RosterPlayerTarget]] = defaultdict(list)
    for r in roster:
        code, club = r["code"], r["team_code"]
        prior_pen, prior_corner, prior_fk = runtime.prior_setpieces.get(code, (None, None, None))
        club_targets[club].append(
            RosterPlayerTarget(
                code=code,
                web_name=r["web_name"],
                position=r["position"],
                team_code=club,
                cost_tenths=r["now_cost"],
                prior_pen_order=prior_pen,
                prior_corner_order=prior_corner,
                prior_fk_order=prior_fk,
            )
        )
    if runtime.comp_player_rows:
        raise ValueError("unexpected historical competitive lineup evidence")
    clubs: dict[int, Club] = {}
    for club, members in club_targets.items():
        states = runtime.player_engine._prepare_club_roster(members)
        players = tuple(sorted((starter(s) for s in states), key=lambda p: p.code))
        flags = {
            t.code: f
            for t in members
            if (
                f := role_flags(
                    runtime.player_obs_by_code.get(t.code, ()),
                    t,
                    season,
                    cutoff.timestamp(),
                )
            )
            is not None
        }
        clubs[club] = Club(club, players, flags, normalized_starts(players))
    if set(clubs) != {team_map[int(i)] for i in schedule["team_id"]}:
        raise ValueError("target roster and scheduled clubs differ")
    return PreparedFold(season, gw, cutoff, clubs, runtime, schedule, team_map, roster)


def labels(con: duckdb.DuckDBPyConnection, fold: PreparedFold) -> Fold:
    """Read labels separately from preparation and match the declared archive roster."""
    observations = []
    for fixture, code, team_id, position, minutes, starts, points in con.execute(
        """
        SELECT p.fixture,p.code,p.team_id,p.position,p.minutes,p.starts,t.points_under_rules_2025_26
        FROM mart_fact_player_fixture p
        JOIN mart_target_player_fixture t USING(season,gw,fixture,code)
        WHERE p.season=? AND p.gw=? AND p.minutes IS NOT NULL
        ORDER BY p.fixture,p.code
        """,
        [fold.season, fold.gw],
    ).fetchall():
        if starts is None or points is None:
            raise ValueError("missing start or recomputed full-points label")
        observations.append(
            Observation(
                fixture,
                code,
                fold.team_map[team_id],
                position,
                starts > 0 or minutes >= 60,
                minutes >= 60,
                points,
            )
        )
    expected = {
        (t.fixture, t.code) for t in extract_target_roster_for_gw(con, fold.season, fold.gw)
    }
    if (
        len(observations) != len(expected)
        or {(t.fixture, t.code) for t in observations} != expected
    ):
        raise ValueError("archive labels do not match declared roster")
    return Fold(fold.season, fold.gw, fold.cutoff, fold.clubs, tuple(observations))


def predict(
    fold: PreparedFold,
    runtime: V3PreparedRuntime,
    config: Simulation,
    *,
    schedule: pl.DataFrame | None = None,
    counts: dict[Key, MinuteEvidence] | None = None,
) -> tuple[dict[Key, tuple[float, ...]], dict[Key, PlayerPredictionV3], dict[int, Data]]:
    return predict_horizon_v3(
        runtime,
        season=fold.season,
        gw_from=fold.gw,
        schedule=fold.schedule if schedule is None else schedule,
        team_map=fold.team_map,
        roster_players=fold.roster,
        use_sdp_football_v3=True,
        incumbent_team_scored={},
        base_seed=config.base_seed,
        draws=config.draws,
        max_points=config.max_points,
        minute_evidence=counts,
    )


def reproduce(database: Path, root: Path, config: Settings) -> Data:
    s = config.reproduction
    with open_archive(database) as con:
        fold = prepare_fold(con, root, s.season, s.gw)
    fixtures = fold.schedule["fixture"].unique(maintain_order=True).to_list()[: s.fixtures]
    if len(fixtures) != s.fixtures:
        raise ValueError("reproduction sample missing fixtures")
    schedule = fold.schedule.filter(pl.col("fixture").is_in(fixtures))
    reference = predict(fold, fold.runtime, config.simulation, schedule=schedule)
    counts: dict[Key, MinuteEvidence] = {}
    model = RoleStartEngine(
        fold.runtime.player_engine, fold.clubs, (), config.fit.logit_input_floor
    )
    replay = predict(
        fold,
        replace(fold.runtime, player_engine=model),
        config.simulation,
        schedule=schedule,
        counts=counts,
    )
    if reference != replay or reference[1].keys() != counts.keys():
        raise ValueError("unmodified V3 and identity subclass differ")
    player_to_club = {p.code: c for c in fold.clubs.values() for p in c.players}
    players = {p.code: p for c in fold.clubs.values() for p in c.players}
    tolerance = math.sqrt(
        math.log(4 * len(counts) / s.familywise_frequency_alpha) / (2 * config.simulation.draws)
    )
    start_error = sixty_error = 0.0
    for (_, code), sample in counts.items():
        p = player_to_club[code].control[code]
        if sample.available_trials != config.simulation.draws:
            raise ValueError("sample failed deterministic availability")
        start_error = max(start_error, abs(p - sample.starts / sample.draws))
        sixty_error = max(
            sixty_error, abs(p * players[code].p60_if_started - sample.sixty_plus / sample.draws)
        )
    if max(start_error, sixty_error) > tolerance:
        raise ValueError("analytic probabilities disagree with unmodified V3 simulation")
    components = [
        [fixture, code, *prediction.distribution]
        for (fixture, code), prediction in sorted(reference[1].items())
    ]
    return {
        "season": s.season,
        "gw": s.gw,
        "fixtures": fixtures,
        "player_fixtures": len(counts),
        "exact": True,
        "draws": config.simulation.draws,
        "points_pmf_sha256": hashlib.sha256(
            json.dumps(components, separators=(",", ":")).encode()
        ).hexdigest(),
        "max_start_frequency_error": start_error,
        "max_sixty_frequency_error": sixty_error,
        "familywise_absolute_tolerance": tolerance,
    }


@dataclass(frozen=True, slots=True)
class Prediction:
    observed: Observation
    flags: Flags | None
    p60: dict[str, float]
    points: dict[str, tuple[float, ...]]


@dataclass(frozen=True, slots=True)
class ScoredFold:
    season: str
    gw: int
    cutoff: datetime
    rows: list[Prediction]
    normalization_errors: dict[str, dict[str, float]]


def fit_rows(folds: Sequence[Fold], floor: float) -> list[FitRow]:
    result = []
    for fold in folds:
        for t in fold.targets:
            club = fold.clubs[t.club]
            if t.code in club.flags:
                result.append((design(club.control[t.code], club.flags[t.code], floor), t.started))
    return result


type Coefficients = dict[str, tuple[float, ...]]


def fit_arms(folds: Sequence[Fold], config: Fit) -> Coefficients:
    rows = fit_rows(folds, config.logit_input_floor)
    return {
        ARMS[0]: (),
        **{arm: fit_coefficients(rows, width, config) for arm, width in FIT_WIDTHS.items()},
    }


def score_fold(
    fold: Fold,
    coefficients: Coefficients,
    floor: float,
    points: Mapping[str, Mapping[Key, tuple[float, ...]]] | None = None,
) -> ScoredFold:
    starts = {
        arm: {code: c.after(beta, floor) for code, c in fold.clubs.items()}
        for arm, beta in coefficients.items()
    }
    p60_start = {p.code: p.p60_if_started for c in fold.clubs.values() for p in c.players}
    errors = {
        arm: {
            "gk": max(
                abs(sum(starts[arm][c.code][p.code] for p in c.players if p.position == "GK") - 1)
                for c in fold.clubs.values()
            ),
            "outfield": max(
                abs(sum(starts[arm][c.code][p.code] for p in c.players if p.position != "GK") - 10)
                for c in fold.clubs.values()
            ),
        }
        for arm in ARMS
    }
    rows = [
        Prediction(
            observed=t,
            flags=fold.clubs[t.club].flags.get(t.code),
            p60={arm: starts[arm][t.club][t.code] * p60_start[t.code] for arm in ARMS},
            points={arm: points[arm][t.fixture, t.code] for arm in ARMS} if points else {},
        )
        for t in fold.targets
    ]
    return ScoredFold(fold.season, fold.gw, fold.cutoff, rows, errors)


def training_fold(database: Path, root: Path, season: str, gw: int) -> Fold:
    with open_archive(database) as con:
        return labels(con, prepare_fold(con, root, season, gw))


def held_out_fold(
    database: Path, root: Path, config: Settings, coefficients: Coefficients, gw: int
) -> ScoredFold:
    season = config.held_out_season
    with open_archive(database) as con:
        fold = prepare_fold(con, root, season, gw)
        points: dict[str, dict[Key, tuple[float, ...]]] = {}
        team_reference = None
        for arm, beta in coefficients.items():
            runtime = fold.runtime
            if beta:
                engine = RoleStartEngine(
                    runtime.player_engine, fold.clubs, beta, config.fit.logit_input_floor
                )
                runtime = replace(runtime, player_engine=engine)
            teams, predictions, _ = predict(fold, runtime, config.simulation)
            if team_reference is None:
                team_reference = teams
            elif team_reference != teams:
                raise ValueError("paired arm changed the team PMFs")
            points[arm] = {key: row.distribution for key, row in predictions.items()}
        result = score_fold(labels(con, fold), coefficients, config.fit.logit_input_floor, points)
    print(f"completed held-out GW{gw}", file=sys.stderr, flush=True)
    return result


def binary_loss(p: float, y: bool, floor: float) -> float:
    return -math.log(max(floor, p if y else 1 - p))


def mean(values: Sequence[float]) -> float:
    if not values:
        raise ValueError("required score population is empty")
    return math.fsum(values) / len(values)


def marginal(rows: Sequence[Prediction], floor: float) -> Data:
    if not rows:
        return {"n": 0, "observed": None, "arms": {}}
    outcomes = [r.observed.sixty for r in rows]
    return {
        "n": len(rows),
        "observed": mean(outcomes),
        "arms": {
            arm: {
                "p60": mean([r.p60[arm] for r in rows]),
                "log_loss": mean(
                    [binary_loss(r.p60[arm], y, floor) for r, y in zip(rows, outcomes, strict=True)]
                ),
                "brier": mean([(r.p60[arm] - y) ** 2 for r, y in zip(rows, outcomes, strict=True)]),
            }
            for arm in ARMS
        },
    }


def eligible(rows: Sequence[Prediction]) -> list[Prediction]:
    return [r for r in rows if r.flags is not None]


def full_points(rows: Sequence[Prediction]) -> Data:
    if not rows or not rows[0].points:
        return {}
    arms: Data = {}
    for arm in ARMS:
        scores, squares = [], []
        below = above = 0
        for row in rows:
            pmf = row.points[arm]
            y = row.observed.points
            last = len(pmf) - 1
            # The V3 PMF has nonnegative, finite support. Score the actual
            # signed label by integrating the CDF outside support as well.
            below += int(y < 0)
            above += int(y > last)
            scores.append(crps(pmf, y) + max(0, -y, y - last))
            xp = math.fsum(i * p for i, p in enumerate(pmf))
            squares.append((xp - y) ** 2)
        arms[arm] = {"crps": mean(scores), "rmse": math.sqrt(mean(squares))}
    return {"n": len(rows), "below_support": below, "above_support": above, "arms": arms}


def within_positions(rows: Sequence[Prediction]) -> dict[str, dict[str, float | None]]:
    by_position: dict[str, list[Prediction]] = defaultdict(list)
    for row in rows:
        by_position[row.observed.position].append(row)
    return {
        position: {
            arm: auc([p.p60[arm] for p in group], [int(p.observed.sixty) for p in group])
            for arm in ARMS
        }
        for position, group in by_position.items()
    }


def summarize(folds: Sequence[ScoredFold], floor: float) -> Data:
    all_rows = [r for fold in folds for r in fold.rows]
    rows = eligible(all_rows)
    groups = [
        group
        for fold in folds
        for group in within_positions(eligible(fold.rows)).values()
        if group[ARMS[0]] is not None
    ]
    return {
        "fixtures": sum(len({r.observed.fixture for r in f.rows}) for f in folds),
        "rows": len(all_rows),
        "n_excluded_gk": sum(r.observed.position == "GK" for r in all_rows),
        "n_excluded_short_history": sum(
            r.flags is None and r.observed.position != "GK" for r in all_rows
        ),
        "overall": marginal(rows, floor),
        "positions": {
            pos: marginal([r for r in rows if r.observed.position == pos], floor)
            for pos in POSITIONS[1:]
        },
        "patterns": {
            p: marginal([r for r in rows if r.flags and r.flags[i]], floor)
            for i, p in enumerate(PATTERNS)
        },
        "auc_groups": len(groups),
        "auc": {
            arm: mean([v for g in groups if (v := g[arm]) is not None]) if groups else None
            for arm in ARMS
        },
        "points": full_points(all_rows),
        "normalization_max_abs_error": {
            arm: {
                unit: max(f.normalization_errors[arm][unit] for f in folds)
                for unit in ("gk", "outfield")
            }
            for arm in ARMS
        },
        "per_gw": [
            {
                "gw": f.gw,
                "first_kickoff": f.cutoff.isoformat(),
                "fixture_count": len({r.observed.fixture for r in f.rows}),
                "sixty": marginal(eligible(f.rows), floor),
                "auc_by_position": within_positions(eligible(f.rows)),
                "points": full_points(f.rows),
            }
            for f in folds
        ],
    }


def paired_interval(folds: Sequence[ScoredFold], metrics: Metrics) -> Data:
    clusters = []
    for fold in folds:
        rows = eligible(fold.rows)
        differences = [
            binary_loss(r.p60[NAME], r.observed.sixty, metrics.log_loss_floor)
            - binary_loss(r.p60["calibration"], r.observed.sixty, metrics.log_loss_floor)
            for r in rows
        ]
        if rows:
            clusters.append((math.fsum(differences), len(rows)))
    rng = random.Random(metrics.bootstrap_seed)
    values = []
    for _ in range(metrics.bootstrap_draws):
        sample = rng.choices(clusters, k=len(clusters))
        values.append(math.fsum(d for d, _ in sample) / sum(n for _, n in sample))
    values.sort()

    def quantile(q: float) -> float:
        i = (len(values) - 1) * q
        j = int(i)
        return values[j] + (i - j) * (values[min(j + 1, len(values) - 1)] - values[j])

    return {
        "candidate_minus_calibration": math.fsum(d for d, _ in clusters)
        / sum(n for _, n in clusters),
        "lower": quantile(0.025),
        "upper": quantile(0.975),
        "nonempty_gws": len(clusters),
        "draws": metrics.bootstrap_draws,
        "seed": metrics.bootstrap_seed,
    }


def gates(summary: Data, interval: Data, config: Metrics) -> Data:
    def loss_change(group: Data) -> float:
        recorded = group["arms"]
        return float(recorded[NAME]["log_loss"] / recorded["control"]["log_loss"] - 1)

    change = loss_change(summary["overall"])
    by_pos = {pos: loss_change(row) for pos, row in summary["positions"].items()}
    by_stable = {p: loss_change(summary["patterns"][p]) for p in ("ALL5", "NONE5")}
    auc_delta = summary["auc"][NAME] - summary["auc"]["control"]
    points = summary["points"]["arms"]
    crps_delta = points[NAME]["crps"] / points["control"]["crps"] - 1
    return {
        "control_lift": {
            "measure": -change,
            "minimum": config.minimum_control_lift,
            "passed": -change >= config.minimum_control_lift,
        },
        "calibration_interval": {
            "measure": interval,
            "passed": interval["candidate_minus_calibration"] < 0 and interval["upper"] < 0,
        },
        "positions": {
            "relative_regression": by_pos,
            "maximum": config.max_position_regression,
            "passed": max(by_pos.values()) <= config.max_position_regression,
        },
        "stable_roles": {
            "relative_regression": by_stable,
            "maximum": config.max_stable_role_regression,
            "passed": max(by_stable.values()) <= config.max_stable_role_regression,
        },
        "auc": {"candidate_minus_control": auc_delta, "minimum": 0, "passed": auc_delta >= 0},
        "points": {
            "relative_crps_regression": crps_delta,
            "maximum": config.max_crps_regression,
            "passed": crps_delta <= config.max_crps_regression,
        },
    }


def observed_gws(database: Path, season: str) -> list[int]:
    with open_archive(database) as con:
        return sorted(int(gw) for gw in archive_schedule(con, season)["gw"].unique())


def report_coefficients(coefficients: Coefficients) -> Data:
    return {arm: dict(zip(COEFFICIENTS, beta, strict=False)) for arm, beta in coefficients.items()}


def evaluate(database: Path, root: Path, config: Settings, workers: int) -> Data:
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        fit_jobs = [
            pool.submit(training_fold, database, root, season, gw)
            for season in config.fit_seasons
            for gw in observed_gws(database, season)
        ]
        training = [job.result() for job in fit_jobs]
        loso: Data = {}
        for season in config.fit_seasons:
            folds = [fold for fold in training if fold.season != season]
            beta = fit_arms(folds, config.fit)
            scored = [
                score_fold(fold, beta, config.fit.logit_input_floor)
                for fold in training
                if fold.season == season
            ]
            loso[season] = {
                "train_seasons": [s for s in config.fit_seasons if s != season],
                "fit_rows": len(fit_rows(folds, config.fit.logit_input_floor)),
                "coefficients": report_coefficients(beta),
                "scores": summarize(scored, config.metrics.log_loss_floor),
            }
        fitted = fit_arms(training, config.fit)
        print(
            "training and leave-one-season-out complete; scoring held-out season once",
            file=sys.stderr,
            flush=True,
        )
        jobs = [
            pool.submit(held_out_fold, database, root, config, fitted, gw)
            for gw in observed_gws(database, config.held_out_season)
        ]
        held_out = [job.result() for job in jobs]
    summary = summarize(held_out, config.metrics.log_loss_floor)
    interval = paired_interval(held_out, config.metrics)
    checks = gates(summary, interval, config.metrics)
    return {
        "name": NAME,
        "scope": "development_only",
        "fit_rows": len(fit_rows(training, config.fit.logit_input_floor)),
        "coefficients": report_coefficients(fitted),
        "leave_one_season_out": loso,
        "held_out": {"season": config.held_out_season, "scores": summary, "gates": checks},
        "verdict": "SUPPORTED" if all(g["passed"] for g in checks.values()) else "INCONCLUSIVE",
    }


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True, encoding="utf-8").strip()


def sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def write_once(path: Path, payload: Data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, sort_keys=True, indent=2, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def reserve_claim(path: Path, payload: Data) -> None:
    try:
        write_once(path, payload)
    except FileExistsError as error:
        raise ValueError(
            "experiment already claimed. An interrupted run cannot be restarted"
        ) from error


def check_identity(root: Path, config: Settings, revision: str) -> None:
    if git(root, "status", "--porcelain") or git(root, "rev-parse", "HEAD") != revision:
        raise ValueError("require the clean, unchanged preregistration commit")
    changes = {
        tuple(line.split("\t"))
        for line in git(root, "diff", "--name-status", config.control_commit, revision).splitlines()
    }
    if changes != {("A", name) for name in NEW_FILES}:
        raise ValueError(
            "preregistration must add only its four registered files to the frozen base"
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-copy", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    config = Settings.model_validate(yaml.safe_load((root / CONFIG).read_bytes()))
    if (
        config.name != NAME
        or config.fit_seasons != ["2022-23", "2023-24", "2024-25"]
        or config.held_out_season != "2025-26"
        or config.reproduction.season not in config.fit_seasons
        or args.workers < 1
    ):
        raise ValueError("wrong fixed experiment scope")
    revision = git(root, "rev-parse", "HEAD")
    check_identity(root, config, revision)
    common_git = (root / git(root, "rev-parse", "--git-common-dir")).resolve()
    claim = common_git.parent / "data" / "evaluation-claims" / f"{NAME}.json"
    result = root / RESULT
    if claim.exists() or result.exists():
        raise ValueError("experiment already claimed or recorded. No second run")
    database = args.database_copy.resolve(strict=True)
    if not database.is_file() or database.stat().st_mode & stat.S_IWRITE:
        raise ValueError("pass a write-protected archive copy")
    if any(p.name in {"sdp_test", "v3-gk-bonus-fix"} for p in database.parents):
        raise ValueError("do not open a database under a protected worktree")
    if Path(f"{database}.wal").exists():
        raise ValueError("read a checkpointed archive copy without a WAL")
    paths = NEW_FILES | {
        "src/fpl/models/player_engine_v3.py",
        "src/fpl/models/football_engine_v3.py",
        "src/fpl/models/v3_production_adapter.py",
        "src/fpl/features/pit.py",
        "src/fpl/validate/prospective_player_history.py",
        "config/v3_engine_production.json",
        "config/historical_competitive_kickoffs_2021_2026.json",
        "config/scoring_2025_26.yaml",
        "uv.lock",
    }
    provenance: Data = {
        "preregistration_commit": revision,
        "control_commit": config.control_commit,
        "source_tree": git(root, "rev-parse", "HEAD:src/fpl"),
        "file_sha256": {name: sha(root / name) for name in sorted(paths)},
        "archive_copy_sha256": sha(database),
        "archive_bytes": database.stat().st_size,
        "versions": {
            "python": sys.version.split()[0],
            **{p: version(p) for p in ("duckdb", "polars", "pyarrow", "pydantic")},
        },
        "workers": args.workers,
    }
    proof = reproduce(database, root, config)
    print(f"unmodified control PMFs and frequencies verified: {proof}", file=sys.stderr, flush=True)
    check_identity(root, config, revision)
    if sha(database) != provenance["archive_copy_sha256"]:
        raise ValueError("archive changed before the claim")
    reserve_claim(
        claim,
        {
            "recorded_at": datetime.now(UTC).isoformat(),
            "provenance": provenance,
            "reproduction": proof,
        },
    )
    print("exclusive claim reserved; interruption consumes this run", file=sys.stderr, flush=True)
    answer = evaluate(database, root, config, args.workers)
    check_identity(root, config, revision)
    if sha(database) != provenance["archive_copy_sha256"]:
        raise ValueError("archive changed during the claimed run")
    write_once(
        result,
        {
            **answer,
            "provenance": provenance,
            "reproduction": proof,
            "claim_sha256": sha(claim),
            "finished_at": datetime.now(UTC).isoformat(),
            "settings": config.model_dump(mode="json"),
        },
    )
    print(answer["verdict"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
