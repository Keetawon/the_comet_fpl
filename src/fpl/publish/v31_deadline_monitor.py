"""Descriptive V3 deadline monitoring from verified forecasts and independent final outcomes."""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from math import fsum
from typing import Annotated, Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt

from fpl.artifacts.prospective_points import ForecastTeamFixtureRow
from fpl.publish.dashboard_json import _discrete_crps
from fpl.publish.v31_deadline_inputs import (
    PLAYER_MODEL,
    SEASON,
    DeadlineInputs,
    Fixture,
    Origin,
    PlayerOutcome,
    TeamOutcome,
)
from fpl.validate.attacking_role_premium_v1_metrics import average, spearman
from fpl.validate.v3_evidence_input import is_primary_v3, utc_instant

type Data = dict[str, Any]
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type Week = Annotated[int, Field(ge=1, le=38)]
type Nonnegative = Annotated[float, Field(ge=0)]
POSITIONS = ("GK", "DEF", "MID", "FWD")


class _Public(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class _Coverage(_Public):
    total: NonNegativeInt
    blank: NonNegativeInt
    changed: NonNegativeInt
    pending: NonNegativeInt
    missing: NonNegativeInt
    scored: NonNegativeInt

    def check(self, complete: bool) -> None:
        if self.total != self.blank + self.changed + self.pending + self.missing + self.scored or (
            self.pending if complete else self.scored + self.missing
        ):
            raise ValueError("invalid deadline coverage")


class _Errors(_Public):
    raw_bias: float | None
    adjusted_bias: float | None
    raw_mae: Nonnegative | None
    adjusted_mae: Nonnegative | None

    def check(self, n: int) -> None:
        for bias, mae in [(self.raw_bias, self.raw_mae), (self.adjusted_bias, self.adjusted_mae)]:
            if (bias is None) != (n == 0) or (mae is None) != (n == 0):
                raise ValueError("error denominator mismatch")
            if (
                bias is not None
                and mae is not None
                and (abs(bias) > mae + 1e-12 or (n == 1 and abs(bias) != mae))
            ):
                raise ValueError("inconsistent signed and absolute errors")


class _Engines(_Public):
    v3: NonNegativeInt
    other: NonNegativeInt
    unknown: NonNegativeInt


class _Lead(_Public):
    lead: Annotated[int, Field(ge=1, le=5)]
    target_gw: Week
    status: Literal["preview", "pending", "complete"]
    engines: _Engines
    players: _Coverage
    teams: _Coverage
    errors: _Errors
    goal_crps: Nonnegative | None
    clean_sheet_brier: Annotated[float, Field(ge=0, le=1)] | None

    def check(self, gw: int, preview: bool, last: int | None, roster: int) -> None:
        done = self.status == "complete"
        if (
            self.target_gw != gw
            or (self.status == "preview") != preview
            or (done and (last is None or gw > last))
            or self.players.total != roster
            or self.teams.total != self.engines.v3
            or self.teams.blank
            or any(n % 2 for n in (self.engines.v3, self.engines.unknown, self.engines.other))
            or (self.goal_crps is None) != (self.teams.scored == 0)
            or (self.clean_sheet_brier is None) != (self.teams.scored == 0)
        ):
            raise ValueError("invalid lead status, engine or team score")
        self.players.check(done)
        self.teams.check(done)
        self.errors.check(self.players.scored)


class _Position(_Public):
    position: str
    eligible: NonNegativeInt
    scored: NonNegativeInt
    spearman: Annotated[float, Field(ge=-1, le=1)] | None


class _Horizon(_Public):
    weeks: PositiveInt
    eligible: NonNegativeInt
    scored: NonNegativeInt
    missing: NonNegativeInt
    errors: _Errors
    positions: list[_Position]

    def check(self, leads: list[_Lead]) -> None:
        if (
            tuple(p.position for p in self.positions) != POSITIONS
            or self.eligible
            < leads[0].players.total - sum(lead.players.blank for lead in leads[: self.weeks])
            or self.missing
            > sum(
                lead.players.changed + lead.players.pending + lead.players.missing
                for lead in leads[: self.weeks]
            )
            or sum(p.eligible for p in self.positions) != self.eligible
            or sum(p.scored for p in self.positions) != self.scored
            or self.scored + self.missing != self.eligible
            or any(
                p.scored > p.eligible or (p.scored < 2 and p.spearman is not None)
                for p in self.positions
            )
            or any(
                self.eligible > lead.players.total - lead.players.blank
                or self.scored > lead.players.scored
                for lead in leads[: self.weeks]
            )
        ):
            raise ValueError("invalid cumulative horizon")
        self.errors.check(self.scored)


class _Captain(_Public):
    eligible: NonNegativeInt
    code: PositiveInt | None
    adjusted_xp: Nonnegative | None
    points: int | None


class _Origin(_Public):
    gw: Week
    deadline: str
    status: Literal["locked", "preview"]
    eligible_count: PositiveInt
    run_id: Digest
    as_of: str
    created_at: str
    leads: list[_Lead] = Field(min_length=1, max_length=5)
    horizons: list[_Horizon]
    captain: _Captain

    def check(self, clock: datetime, last: int | None) -> None:
        deadline = utc_instant(self.deadline)
        preview = clock < deadline
        if (self.status == "preview") != preview or not utc_instant(self.as_of) <= utc_instant(
            self.created_at
        ) <= deadline:
            raise ValueError("invalid origin clocks")
        first = self.leads[0].players
        for i, lead in enumerate(self.leads, 1):
            if lead.lead != i:
                raise ValueError("non-contiguous leads")
            lead.check(self.gw + i - 1, preview, last, first.total)
        if [h.weeks for h in self.horizons] != [n for n in (3, 5) if n <= len(self.leads)]:
            raise ValueError("unexpected horizons")
        for horizon in self.horizons:
            horizon.check(self.leads)
        if len(self.horizons) == 2:
            short, long = self.horizons
            if any(
                b.eligible > a.eligible or b.scored > a.scored
                for a, b in zip(short.positions, long.positions, strict=True)
            ):
                raise ValueError("inconsistent nested horizons")
        c = self.captain
        if (
            (preview and c.eligible)
            or c.eligible > first.total - first.blank
            or (c.code is None) != (c.points is None)
            or (c.code is None) != (c.adjusted_xp is None)
            or (c.code is not None and not (c.eligible and first.scored))
            or (c.code is None and c.eligible and first.scored == first.total - first.blank)
        ):
            raise ValueError("captain eligibility or finality mismatch")


class _Monitor(_Public):
    schema_version: int
    season: str
    player_model: str
    anchor_run_id: Digest
    as_of: str
    bootstrap_known_at: str
    export_created_at: str
    source_sha256: Digest
    last_checked_gw: Week | None
    primary_count: PositiveInt
    excluded_shadow: NonNegativeInt
    excluded_older: NonNegativeInt
    excluded_late: NonNegativeInt
    origins: list[_Origin] = Field(min_length=1, max_length=38)
    appearance_calibration: None
    minutes_60_calibration: None

    def check(self) -> None:
        anchor = self.origins[-1]
        clock, cutoff = utc_instant(self.bootstrap_known_at), utc_instant(self.as_of)
        recorded = utc_instant(anchor.created_at)
        if (
            self.schema_version != 1
            or self.season != SEASON
            or self.player_model != PLAYER_MODEL
            or anchor.run_id != self.anchor_run_id
            or utc_instant(anchor.as_of) != cutoff
            or not clock <= cutoff <= recorded <= utc_instant(self.export_created_at)
            or self.primary_count
            != self.excluded_late + sum(o.eligible_count for o in self.origins)
            or len({o.run_id for o in self.origins}) != len(self.origins)
            or [o.gw for o in self.origins] != sorted({o.gw for o in self.origins})
        ):
            raise ValueError("invalid V3 deadline identity or counts")
        # The opening week of a preview is still pending in every older locked run.
        statuses = {o.gw: "pending" for o in self.origins if o.status == "preview"}
        for o in self.origins:
            if utc_instant(o.created_at) > recorded or utc_instant(o.as_of) > cutoff:
                raise ValueError("origin newer than anchor")
            o.check(clock, self.last_checked_gw)
            for lead in o.leads:
                if (
                    lead.status != "preview"
                    and statuses.setdefault(lead.target_gw, lead.status) != lead.status
                ):
                    raise ValueError("inconsistent target finality")


def validate_monitor(report: Mapping[str, Any], manifest: Mapping[str, Any]) -> None:
    """Check the public contract. Older selected runs may be outside the dashboard subset."""
    m = _Monitor.model_validate(report)
    m.check()
    try:
        runs = {r["run_id"]: r for r in manifest["runs"]}
        stamp = utc_instant(m.export_created_at)
        if (
            m.anchor_run_id not in runs
            or sorted(runs) != manifest["run_ids"]
            or len(runs) != len(manifest["runs"])
            or stamp != utc_instant(manifest["source"]["export_created_at"])
            or stamp > utc_instant(manifest["generated_at"])
            or len(runs) > m.primary_count + m.excluded_older + m.excluded_shadow
        ):
            raise ValueError("deadline anchor or source mismatch")
        for o in m.origins:
            row = runs.get(o.run_id)
            if row is not None and (
                row["season"] != m.season
                or row["gw_from"] != o.gw
                or row["gw_to"] != o.leads[-1].target_gw
                or row["horizon_gameweeks"] != len(o.leads)
                or utc_instant(row["as_of"]) != utc_instant(o.as_of)
                or (
                    "created_at" in row
                    and utc_instant(row["created_at"]) != utc_instant(o.created_at)
                )
            ):
                raise ValueError("deadline run mismatch")
    except (KeyError, TypeError) as exc:
        raise ValueError("missing deadline source identity") from exc


class _Score(NamedTuple):
    raw: float
    adjusted: float
    points: int


def _errors(scores: Sequence[_Score]) -> Data:
    raw = [s.points - s.raw for s in scores]
    adjusted = [s.points - s.adjusted for s in scores]
    return {
        "raw_bias": average(raw),
        "raw_mae": average([abs(v) for v in raw]),
        "adjusted_bias": average(adjusted),
        "adjusted_mae": average([abs(v) for v in adjusted]),
    }


def _coverage(counts: Counter[str]) -> Data:
    return {
        "total": counts.total(),
        "blank": counts["blank"],
        "pending": counts["pending"],
        "missing": counts["missing"],
        "changed": counts["changed"],
        "scored": counts["scored"],
    }


def _matches(game: Fixture, side: ForecastTeamFixtureRow) -> bool:
    return game.gw == side.gw and (game.home_team_id, game.away_team_id) == (
        (side.team_id, side.opponent_team_id)
        if side.was_home
        else (side.opponent_team_id, side.team_id)
    )


def _witness(
    x: DeadlineInputs, side: ForecastTeamFixtureRow, outcome: PlayerOutcome | TeamOutcome
) -> bool:
    game = x.fixtures[side.fixture]
    return (
        game.finished
        and game.kickoff_time is not None
        and outcome.kickoff_time == game.kickoff_time
        and game.kickoff_time < outcome.attached_at <= x.export_created_at
        and outcome.team_id == side.team_id
        and outcome.team_code == side.team_code
        and outcome.team_code is not None
        and outcome.gw == side.gw
        and outcome.opponent_team_id == side.opponent_team_id
        and outcome.was_home == side.was_home
    )


def _team_result(x: DeadlineInputs, side: ForecastTeamFixtureRow) -> TeamOutcome | None:
    actual = x.teams.get((side.team_id, side.fixture))
    if actual is None or not _witness(x, side, actual):
        return None
    game = x.fixtures[side.fixture]
    goals = (game.home_goals, game.away_goals)
    if goals != (
        (actual.goals_for, actual.goals_against)
        if side.was_home
        else (actual.goals_against, actual.goals_for)
    ):
        return None
    return actual


def _lead(x: DeadlineInputs, o: Origin, gw: int) -> tuple[Data, dict[int, _Score]]:
    event = x.events.get(gw)
    games = {f: g for f, g in x.fixtures.items() if g.gw == gw}
    complete = bool(
        o.locked
        and event
        and event.complete
        and event.finished
        and event.data_checked
        and games
        and all(
            g.finished
            and g.kickoff_time is not None
            and event.deadline < g.kickoff_time < x.bootstrap_known_at
            for g in games.values()
        )
    )
    a = o.artifact
    sides: dict[int, list[ForecastTeamFixtureRow]] = defaultdict(list)
    original: dict[int, set[int]] = defaultdict(set)
    current: dict[int, set[int]] = defaultdict(set)
    changed = set()
    for f, g in games.items():
        current[g.home_team_id].add(f)
        current[g.away_team_id].add(f)
    for side in a.team_fixture_rows:
        if side.gw != gw:
            continue
        f = side.fixture
        sides[f].append(side)
        original[side.team_id].add(f)
        if (
            f not in games
            or not _matches(games[f], side)
            or side.team_code is None
            or side.team_code != x.clubs.get(side.team_id)
        ):
            changed.add(f)
    if any(len(pair) != 2 or pair[0].was_home == pair[1].was_home for pair in sides.values()):
        raise ValueError("ambiguous original fixture")
    changed_clubs = {
        club for club in original.keys() | current.keys() if original[club] != current[club]
    }

    engines: Counter[str] = Counter()
    teams: Counter[str] = Counter()
    goals, clean = [], []
    for f, pair in sides.items():
        engine = o.engines.get(f, "unknown")
        if engine != "football_engine_v3":
            engines["unknown" if engine == "unknown" else "other"] += 2
            continue
        engines["v3"] += 2
        if f in changed or any(s.team_id in changed_clubs for s in pair):
            teams["changed"] += 2
            continue
        if not complete:
            teams["pending"] += 2
            continue
        results = [_team_result(x, s) for s in pair]
        if None in results:
            teams["missing"] += 2
            continue
        for side, result in zip(pair, results, strict=True):
            assert result is not None
            score = _discrete_crps(list(side.goals_for_distribution), result.goals_for)
            if score is None:
                teams["missing"] += 1
                continue
            goals.append(score)
            clean.append((side.probability_clean_sheet - int(result.goals_against == 0)) ** 2)
            teams["scored"] += 1

    observed: dict[int, set[int]] = defaultdict(set)
    for (code, fixture), outcome in x.players.items():
        if outcome.gw == gw:
            observed[code].add(fixture)

    players: Counter[str] = Counter()
    scores = {}
    by_team = {(s.team_id, f): s for f, pair in sides.items() for s in pair}
    for row in a.rows:
        if row.gw != gw:
            continue
        ids = row.fixture_ids
        if not ids:
            players["blank"] += 1
        elif (
            row.team_id in changed_clubs
            or set(ids) != original[row.team_id]
            or observed[row.code].difference(ids)
            or x.finalized_fixtures.get((row.code, gw), set()).difference(ids)
            or changed.intersection(ids)
            or row.team_code != x.clubs.get(row.team_id)
        ):
            players["changed"] += 1
        elif not complete:
            players["pending"] += 1
        else:
            points = 0
            for f in ids:
                actual = x.players.get((row.code, f))
                if (
                    actual is None
                    or actual.points is None
                    or not _witness(x, by_team[row.team_id, f], actual)
                ):
                    players["missing"] += 1
                    break
                points += actual.points
            else:
                players["scored"] += 1
                scores[row.code] = _Score(
                    row.expected_points, row.availability_adjusted_expected_points, points
                )
    return {
        "lead": gw - o.gw + 1,
        "target_gw": gw,
        "status": "preview" if not o.locked else "complete" if complete else "pending",
        "players": _coverage(players),
        "teams": _coverage(teams),
        "errors": _errors(list(scores.values())),
        "engines": {"v3": engines["v3"], "unknown": engines["unknown"], "other": engines["other"]},
        "goal_crps": average(goals),
        "clean_sheet_brier": average(clean),
    }, scores


def _horizon(o: Origin, weekly: list[dict[int, _Score]], weeks: int) -> Data:
    scheduled: dict[int, list[str]] = defaultdict(list)
    for row in o.artifact.rows:
        if row.gw < o.gw + weeks and row.fixture_ids:
            scheduled[row.code].append(row.position)
    positions = []
    totals = []
    eligible = 0
    for pos in POSITIONS:
        codes = [code for code, history in scheduled.items() if history == [pos] * weeks]
        eligible += len(codes)
        scores = []
        for code in codes:
            legs = [week[code] for week in weekly[:weeks] if code in week]
            if len(legs) == weeks:
                scores.append(
                    _Score(
                        fsum(s.raw for s in legs),
                        fsum(s.adjusted for s in legs),
                        sum(s.points for s in legs),
                    )
                )
        totals.extend(scores)
        rank = spearman([s.adjusted for s in scores], [s.points for s in scores])
        positions.append(
            {
                "position": pos,
                "eligible": len(codes),
                "scored": len(scores),
                "spearman": None if rank is None else max(-1.0, min(1.0, rank)),
            }
        )
    return {
        "weeks": weeks,
        "eligible": eligible,
        "scored": len(totals),
        "missing": eligible - len(totals),
        "positions": positions,
        "errors": _errors(totals),
    }


def _origin(x: DeadlineInputs, o: Origin) -> Data:
    a = o.artifact
    m = a.manifest
    if not is_primary_v3(m) or m.season != x.season or m.gw_from != o.gw:
        raise ValueError("expected original primary V3 registration")
    # load_deadline_inputs corroborates each original weekly fixture list against both the roster
    # and the club schedule. Never consult the later schedule or outcomes for selection.
    pool = [
        r
        for r in a.rows
        if o.locked and r.gw == o.gw and r.fixture_ids and r.availability_multiplier > 0
    ]
    pick = min(pool, key=lambda r: (-r.availability_adjusted_expected_points, r.code), default=None)
    leads = []
    weekly = []
    for gw in range(o.gw, m.gw_to + 1):
        lead, scores = _lead(x, o, gw)
        leads.append(lead)
        weekly.append(scores)
    captain: Data = {"eligible": len(pool), "code": None, "adjusted_xp": None, "points": None}
    if pick and pick.code in weekly[0]:
        result = weekly[0][pick.code]
        captain.update(code=pick.code, adjusted_xp=result.adjusted, points=result.points)
    return {
        "gw": o.gw,
        "deadline": o.deadline.isoformat(),
        "status": "locked" if o.locked else "preview",
        "eligible_count": o.eligible_count,
        "run_id": o.run_id,
        "as_of": m.as_of.isoformat(),
        "created_at": o.created_at.isoformat(),
        "leads": leads,
        "captain": captain,
        "horizons": [_horizon(o, weekly, n) for n in (3, 5) if n <= len(leads)],
    }


def deadline_monitor(inputs: DeadlineInputs) -> Data:
    """Build a standalone public report from load_deadline_inputs, without any file access."""
    x = inputs
    report = _Monitor.model_validate(
        {
            "schema_version": 1,
            "season": x.season,
            "player_model": x.player_model,
            "anchor_run_id": x.anchor_run_id,
            "as_of": x.as_of.isoformat(),
            "bootstrap_known_at": x.bootstrap_known_at.isoformat(),
            "export_created_at": x.export_created_at.isoformat(),
            "source_sha256": x.source_sha256,
            "last_checked_gw": x.last_checked_gw,
            "primary_count": x.primary_count,
            "excluded_shadow": x.excluded_shadow,
            "excluded_older": x.excluded_older,
            "excluded_late": x.excluded_late,
            "appearance_calibration": None,
            "minutes_60_calibration": None,
            "origins": [_origin(x, o) for o in x.origins],
        }
    )
    report.check()
    return report.model_dump(mode="json")
