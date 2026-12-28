"""Bind immutable V3 registrations, their original FPL snapshots and separate BI outcomes."""

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
from pydantic import BaseModel, NonNegativeInt, PositiveInt, TypeAdapter

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.ingest.player_registry import selectable_player_registry_sha256
from fpl.publish import dashboard_json as dashboard
from fpl.publish.v31_player_decisions import _match
from fpl.publish.v31_player_history import (
    Instant,
    _Bootstrap,
    _capture,
    _Fixture,
    _micros,
    _state,
    _verify_stage,
)
from fpl.storage.ledger import derive_run_id
from fpl.validate.v3_evidence_input import (
    is_primary_v3,
    read_evidence_forecast,
    unique_fields,
    utc_instant,
)
from fpl.validate.v3_forecast_audit import _engines

SEASON = "2026-27"
PLAYER_MODEL = "comet_v3_full_engine"
type Data = dict[str, Any]


@dataclass(frozen=True)
class Origin:
    gw: int
    deadline: datetime
    locked: bool
    eligible_count: int
    run_id: str
    created_at: datetime
    artifact: ProspectivePointsArtifact
    engines: dict[int, str]


@dataclass(frozen=True)
class Event:
    deadline: datetime
    finished: bool
    data_checked: bool
    complete: bool


@dataclass(frozen=True)
class Fixture:
    gw: int | None
    kickoff_time: datetime | None
    home_team_id: int
    away_team_id: int
    finished: bool
    home_goals: int | None
    away_goals: int | None


@dataclass(frozen=True)
class _Side:
    gw: int
    kickoff_time: datetime
    team_id: int
    team_code: int | None
    opponent_team_id: int
    was_home: bool
    attached_at: datetime


@dataclass(frozen=True)
class PlayerOutcome(_Side):
    points: int | None


@dataclass(frozen=True)
class TeamOutcome(_Side):
    goals_for: int
    goals_against: int


@dataclass(frozen=True)
class DeadlineInputs:
    """Every mapping is confined to season. Keys are permanent codes only where indicated."""

    season: str
    player_model: str
    anchor_run_id: str
    as_of: datetime
    bootstrap_known_at: datetime
    export_created_at: datetime
    source_sha256: str
    last_checked_gw: int | None
    primary_count: int
    excluded_shadow: int
    excluded_older: int
    excluded_late: int
    origins: tuple[Origin, ...]
    clubs: dict[int, int]  # team_id -> team_code
    events: dict[int, Event]
    fixtures: dict[int, Fixture]
    players: dict[tuple[int, int], PlayerOutcome]  # code, fixture
    teams: dict[tuple[int, int], TeamOutcome]  # team_id, fixture
    finalized_fixtures: dict[tuple[int, int], set[int]] = field(default_factory=dict)  # code, GW


class _Round(BaseModel):
    id: PositiveInt
    is_next: bool
    deadline_time: Instant
    finished: bool
    data_checked: bool


class _Official(_Bootstrap):
    events: list[_Round]


class _Game(_Fixture):
    team_h_score: NonNegativeInt | None = None
    team_a_score: NonNegativeInt | None = None


@dataclass(frozen=True)
class _Snapshot:
    events: dict[int, _Round]
    fixtures: dict[int, Fixture]


def _snapshot(
    con: duckdb.DuckDBPyConnection, a: ProspectivePointsArtifact, clubs: dict[int, int]
) -> _Snapshot:
    m = a.manifest
    live = m.live_inputs
    payloads = _capture(con, m)
    raw = json.loads(payloads["bootstrap-static", ""], object_pairs_hook=unique_fields)
    b = _Official.model_validate(raw, strict=True)
    events = {e.id: e for e in b.events}
    if (
        len(events) != len(b.events)
        or [e.id for e in b.events if e.is_next] != [m.gw_from]
        or any(gw not in events for gw in range(m.gw_from, m.gw_to + 1))
        or events[m.gw_from].finished
        or events[m.gw_from].data_checked
    ):
        raise ValueError("invalid original FPL next event")
    if any(
        (e.finished or e.data_checked) and e.deadline_time >= live.bootstrap_known_at
        for e in b.events
    ):
        raise ValueError("future FPL event marked finished or checked")
    teams = {t.id: t.code for t in b.teams}
    roster = {p.code: p for p in b.elements if p.element_type != 5}
    if (
        teams != clubs
        or len(teams) != len(b.teams)
        or len({p.id for p in b.elements}) != len(b.elements)
        or len({p.code for p in b.elements}) != len(b.elements)
        or len(roster) != m.roster_size
        or any(p.team not in teams for p in b.elements)
    ):
        raise ValueError("ambiguous or inconsistent FPL roster")
    if (
        live.selectable_player_registry_sha256 is not None
        and selectable_player_registry_sha256(raw, season=SEASON)
        != live.selectable_player_registry_sha256
    ):
        raise ValueError("selectable registry differs from original bootstrap")
    _verify_stage(con, m, "stg_live_team_version", "team_id,team_code", list(teams.items()))
    _verify_stage(
        con,
        m,
        "stg_live_player_version",
        "element,code,team_id,element_type",
        [(p.id, p.code, p.team, p.element_type) for p in roster.values()],
    )
    games = TypeAdapter(list[_Game]).validate_python(
        json.loads(payloads["fixtures", ""], object_pairs_hook=unique_fields), strict=True
    )
    _verify_stage(
        con,
        m,
        "stg_live_fixture_version",
        "fixture,gw,epoch_us(kickoff_time),team_h,team_a,finished,team_h_score,team_a_score",
        [
            (
                g.id,
                g.event,
                _micros(g.kickoff_time),
                g.team_h,
                g.team_a,
                g.finished,
                g.team_h_score,
                g.team_a_score,
            )
            for g in games
        ],
    )
    fixtures: dict[int, Fixture] = {}
    scheduled: dict[tuple[int, int], set[int]] = defaultdict(set)
    sides = {}
    for g in games:
        if (
            g.id in fixtures
            or g.team_h == g.team_a
            or g.team_h not in clubs
            or g.team_a not in clubs
            or (g.event is not None and g.event not in events)
        ):
            raise ValueError("invalid FPL fixture identity")
        fixtures[g.id] = Fixture(
            g.event, g.kickoff_time, g.team_h, g.team_a, g.finished, g.team_h_score, g.team_a_score
        )
        if g.event is not None and m.gw_from <= g.event <= m.gw_to:
            if (
                g.finished
                or g.kickoff_time is None
                or g.kickoff_time <= max(m.as_of, events[g.event].deadline_time)
            ):
                raise ValueError("invalid original horizon fixture")
            for team, opp, home in [(g.team_h, g.team_a, True), (g.team_a, g.team_h, False)]:
                scheduled[team, g.event].add(g.id)
                sides[team, g.id] = (g.event, g.kickoff_time, clubs[team], opp, home)
    if (
        len(sides) != 2 * m.fixture_count
        or live.schedule_capture_ids != ((live.bootstrap_capture_id,) if sides else ())
        or {
            (r.team_id, r.fixture): (
                r.gw,
                r.kickoff_time,
                r.team_code,
                r.opponent_team_id,
                r.was_home,
            )
            for r in a.team_fixture_rows
        }
        != sides
    ):
        raise ValueError("original schedule and forecast disagree")
    positions = ("GK", "DEF", "MID", "FWD")
    for r in a.rows:
        p = roster.get(r.code)
        if (
            not p
            or p.team != r.team_id
            or clubs[p.team] != r.team_code
            or positions[p.element_type - 1] != r.position
        ):
            raise ValueError("forecast player and original FPL registry disagree")
        if set(r.fixture_ids) != scheduled[r.team_id, r.gw]:
            raise ValueError("player-week schedule differs from original club fixtures")
    for leg in a.player_fixture_rows:
        player = roster[leg.code]
        if (
            leg.team_id != player.team
            or leg.position != positions[player.element_type - 1]
            or sides.get((leg.team_id, leg.fixture))
            != (leg.gw, leg.kickoff_time, leg.team_code, leg.opponent_team_id, leg.was_home)
        ):
            raise ValueError("player fixture and original FPL schedule disagree")
    return _Snapshot(events, fixtures)


def _read_snapshots(
    database: Path,
    artifacts: dict[str, ProspectivePointsArtifact],
    anchor: str,
    clubs: dict[int, int],
) -> dict[str, _Snapshot]:
    path = database.resolve(strict=True)
    state = _state(path)
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != artifacts[anchor].manifest.database_sha256 or _state(path) != state:
        raise ValueError("anchor checkpoint digest mismatch")
    with duckdb.connect(
        str(path), read_only=True, config={"enable_external_access": "false"}
    ) as con:
        con.execute("SET TimeZone='UTC'")
        snapshots = {rid: _snapshot(con, a, clubs) for rid, a in artifacts.items()}
    if _state(path) != state:
        raise ValueError("checkpoint changed during read")
    return snapshots


@dataclass(frozen=True)
class _Export:
    path: Path
    source: Data

    def table(self, name: str) -> pl.DataFrame:
        return dashboard._read_source_table(self.path, self.source, name)

    def season(self, name: str) -> pl.DataFrame:
        return self.table(name).filter(pl.col("season") == SEASON)


def _registrations(
    export: _Export, manifest: Mapping[str, Any]
) -> tuple[dict[str, Data], int, int]:
    source = export.source
    _match(
        manifest["source"],
        export_content_sha256=source["content_sha256"],
        export_created_at=source["created_at"],
        database_sha256=source["database_sha256"],
        export_schema=source["schema"],
        export_schema_version=source["schema_version"],
        semantic_contract_version=source["semantic_contract_version"],
    )
    stamp = utc_instant(source["created_at"])
    if stamp > utc_instant(manifest["generated_at"]):
        raise ValueError("dashboard predates BI export")
    table = export.table("dim_forecast_run")
    projected = {r["run_id"]: r for r in dashboard._run_records(table, source)}
    runs = {r["run_id"]: r for r in table.iter_rows(named=True)}
    ids = manifest["run_ids"]
    if (
        len(runs) != table.height
        or ids != sorted(set(ids))
        or not set(ids) <= runs.keys()
        or [r["run_id"] for r in manifest["runs"]] != ids
    ):
        raise ValueError("ambiguous or missing dashboard run")
    for row in manifest["runs"]:
        expected = projected[row["run_id"]]
        recorded = runs[row["run_id"]]
        if utc_instant(row["as_of"]) != recorded["as_of"] or (
            "created_at" in row and utc_instant(row["created_at"]) != recorded["created_at"]
        ):
            raise ValueError("dashboard registration clock mismatch")
        _match(row, **{k: v for k, v in expected.items() if k != "as_of"})
        if row.get("goal_involvement_model") != expected.get("goal_involvement_model"):
            raise ValueError("dashboard goal involvement model mismatch")
    primary = {}
    shadows = older = 0
    for rid, run in runs.items():
        modes = json.loads(run["component_modes"], object_pairs_hook=unique_fields)
        if modes.get("player_components.model") != PLAYER_MODEL:
            older += 1
        elif run["season"] != SEASON:
            raise ValueError("unexpected season for V3")
        elif modes.get("forecast_role") == "shadow_incumbent":
            shadows += 1
        elif modes.get("forecast_role") == "primary":
            if not run["bootstrap_known_at"] <= run["as_of"] <= run["created_at"] <= stamp:
                raise ValueError("invalid V3 registration clock")
            primary[rid] = run
        else:
            raise ValueError("unrecognized V3 role")
    return primary, shadows, older


def _original(path: Path, runs: dict[str, Data]) -> tuple[str, ProspectivePointsArtifact]:
    payload = path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    a = read_evidence_forecast(payload)
    m = a.manifest
    rid = derive_run_id(m, digest)
    if (
        rid not in runs
        or not is_primary_v3(m)
        or m.season != SEASON
        or m.schema_version < 2
        or m.gw_to - m.gw_from >= 5
        or not m.roster_size
    ):
        raise ValueError("expected registered current V3 primary")
    run = runs[rid]
    _match(
        run,
        artifact_sha256=digest,
        bootstrap_known_at=m.live_inputs.bootstrap_known_at,
        **m.model_dump(
            include={
                "as_of",
                "season",
                "gw_from",
                "gw_to",
                "status",
                "commit_sha",
                "database_sha256",
                "row_count",
                "roster_size",
                "base_seed",
                "monte_carlo_draws",
            }
        ),
    )
    _match(
        {
            "modes": json.loads(run["component_modes"], object_pairs_hook=unique_fields),
            "contracts": json.loads(run["contract_identities"], object_pairs_hook=unique_fields),
        },
        modes=m.component_modes,
        contracts=m.model_dump(mode="json")["contracts"],
    )
    return rid, a


def _facts(export: _Export, artifacts: dict[str, ProspectivePointsArtifact]) -> None:
    # Read and release each table separately. Rows for other engines never become Python objects.
    specs = [
        (
            "player_gameweek",
            "rows",
            "code",
            "gw",
            "distribution",
            (
                "position",
                "availability_status",
                "chance_of_playing",
                "now_cost",
                "team_id",
                "team_code",
                "availability_multiplier",
                "expected_points",
                "availability_adjusted_expected_points",
                "expected_bonus",
            ),
        ),
        (
            "player_fixture",
            "player_fixture_rows",
            "code",
            "fixture",
            "distribution",
            ("gw", "team_id", "opponent_team_id", "was_home", "expected_points"),
        ),
        (
            "team_fixture",
            "team_fixture_rows",
            "team_id",
            "fixture",
            "goals_for_distribution",
            (
                "team_code",
                "gw",
                "opponent_team_id",
                "was_home",
                "lambda_for",
                "lambda_against",
                "probability_clean_sheet",
            ),
        ),
    ]
    for name, attr, k1, k2, pmf, fields in specs:
        expected = {
            (rid, getattr(r, k1), getattr(r, k2)): r
            for rid, a in artifacts.items()
            for r in getattr(a, attr)
        }
        rows = export.table("fact_forecast_" + name).filter(pl.col("run_id").is_in(list(artifacts)))
        for row in rows.iter_rows(named=True):
            rid = row["run_id"]
            r = expected.pop((rid, row[k1], row[k2]), None)
            if r is None:
                raise ValueError(f"unmatched BI {name}")
            _match(
                row,
                season=SEASON,
                as_of=artifacts[rid].manifest.as_of,
                **{field: getattr(r, field) for field in fields},
            )
            values = json.loads(row[pmf])
            if (
                not isinstance(values, list)
                or any(type(x) not in (int, float) for x in values)
                or tuple(values) != getattr(r, pmf)
            ):
                raise ValueError(f"BI {name} probability mismatch")
        if expected:
            raise ValueError(f"missing BI {name}")


def _choose(
    runs: dict[str, Data],
    artifacts: dict[str, ProspectivePointsArtifact],
    snapshots: dict[str, _Snapshot],
    anchor: str,
) -> tuple[tuple[Origin, ...], int]:
    current = snapshots[anchor]
    clock = runs[anchor]["bootstrap_known_at"]
    grouped: dict[int, list[str]] = defaultdict(list)
    late = 0
    for rid, row in runs.items():
        gw = row["gw_from"]
        if gw not in current.events:
            raise ValueError("unknown opening event")
        deadline = current.events[gw].deadline_time
        if row["created_at"] > deadline:
            late += 1
            if rid in artifacts:
                raise ValueError("unexpected late artifact")
            continue
        if (
            rid not in snapshots
            or snapshots[rid].events[gw].deadline_time != deadline
            or row["created_at"] > runs[anchor]["created_at"]
            or row["bootstrap_known_at"] > clock
            or row["as_of"] > runs[anchor]["as_of"]
        ):
            raise ValueError("missing, later or inconsistent original")
        grouped[gw].append(rid)
    origins = []
    for gw, ids in sorted(grouped.items()):
        latest = max(runs[r]["created_at"] for r in ids)
        chosen = [r for r in ids if runs[r]["created_at"] == latest]
        if len(chosen) != 1:
            raise ValueError("tied latest V3 registrations")
        rid = chosen[0]
        a = artifacts[rid]
        deadline = snapshots[rid].events[gw].deadline_time
        origins.append(
            Origin(
                gw,
                deadline,
                clock >= deadline,
                len(ids),
                rid,
                latest,
                a,
                {int(f): engine for f, engine in _engines(a).items()},
            )
        )
    if not origins or origins[-1].run_id != anchor:
        raise ValueError("anchor is not the latest eligible origin")
    return tuple(origins), late


def _events(
    export: _Export, current: _Snapshot, clubs: dict[int, int], clock: datetime
) -> dict[int, Event]:
    weeks = {
        r["gw"]: r
        for r in dashboard._unique_rows(export.season("dim_gameweek"), ("gw",), subject="gameweeks")
    }
    by_gw: dict[int, set[int]] = defaultdict(set)
    facts = {}
    for row in dashboard._unique_rows(
        export.season("dim_fixture"), ("fixture",), subject="fixtures"
    ):
        facts[row["fixture"]] = row
        by_gw[row["gw"]].add(row["fixture"])
    events = {}
    for gw, e in current.events.items():
        week = weeks.get(gw)
        if week and week["deadline_time"] is not None and week["deadline_time"] != e.deadline_time:
            raise ValueError("BI deadline contradicts original FPL")
        games = {k: v for k, v in current.fixtures.items() if v.gw == gw}
        complete = bool(
            e.finished
            and e.data_checked
            and e.deadline_time <= clock
            and week
            and week["finished"] is True
            and games
            and week["fixture_count"] == len(games)
            and games.keys() == by_gw[gw]
        )
        for key, g in games.items():
            fixture = facts.get(key)
            if (
                not fixture
                or not g.finished
                or g.kickoff_time is None
                or not e.deadline_time < g.kickoff_time < clock
                or fixture["finished"] is not True
                or fixture["kickoff_time"] != g.kickoff_time
                or fixture["home_team_id"] != g.home_team_id
                or fixture["away_team_id"] != g.away_team_id
                or fixture["home_team_code"] != clubs[g.home_team_id]
                or fixture["away_team_code"] != clubs[g.away_team_id]
            ):
                complete = False
        events[gw] = Event(e.deadline_time, e.finished, e.data_checked, complete)
    return events


def _outcomes(
    export: _Export, current: _Snapshot, origins: tuple[Origin, ...], stamp: datetime
) -> tuple[
    dict[tuple[int, int], PlayerOutcome],
    dict[tuple[int, int], TeamOutcome],
    dict[tuple[int, int], set[int]],
]:
    targets = {gw for o in origins for gw in range(o.gw, o.artifact.manifest.gw_to + 1)}

    def rows(name: str, identity: str) -> list[Data]:
        frame = export.season(name).filter(
            pl.col("fixture").is_in([k for k, v in current.fixtures.items() if v.gw in targets])
        )
        return dashboard._unique_rows(frame, (identity, "fixture"), subject=name)

    def side(row: Data, attached: datetime) -> Data:
        if (
            type(row["gw"]) is not int
            or type(row["team_id"]) is not int
            or type(row["opponent_team_id"]) is not int
            or type(row["was_home"]) is not bool
            or (row["team_code"] is not None and type(row["team_code"]) is not int)
        ):
            raise ValueError("invalid outcome identity")
        if not row["kickoff_time"] < attached <= stamp:
            raise ValueError("invalid outcome time")
        return {
            "gw": row["gw"],
            "kickoff_time": row["kickoff_time"],
            "team_id": row["team_id"],
            "team_code": row["team_code"],
            "opponent_team_id": row["opponent_team_id"],
            "was_home": row["was_home"],
            "attached_at": attached,
        }

    players = {}
    finalized: dict[tuple[int, int], set[int]] = defaultdict(set)
    actual = {(r["code"], r["fixture"]): r for r in rows("fact_player_fixture_actual", "code")}
    for r in rows("fact_finalized_player_fixture_outcome", "code"):
        key = r["code"], r["fixture"]
        if r["attached_at"] > stamp:
            raise ValueError("player outcome postdates export")
        # The finalized ledger can cover fixtures with no player detail.
        gw = current.fixtures[r["fixture"]].gw
        if gw is not None:
            finalized[r["code"], gw].add(r["fixture"])
        if key not in actual:
            continue
        points = r["points_under_rules_2026_27"]
        if points is not None and type(points) is not int:
            raise ValueError("invalid finalized points")
        _match(actual[key], gw=r["gw"], points_under_rules_2026_27=points)
        players[key] = PlayerOutcome(**side(actual[key], r["attached_at"]), points=points)
    teams = {}
    for r in rows("fact_finalized_team_fixture_outcome", "team_id"):
        if any(type(r[k]) is not int or r[k] < 0 for k in ("goals_for", "goals_against")):
            raise ValueError("invalid finalized goals")
        teams[r["team_id"], r["fixture"]] = TeamOutcome(
            **side(r, r["attached_at"]), goals_for=r["goals_for"], goals_against=r["goals_against"]
        )
    return players, teams, dict(finalized)


def load_deadline_inputs(
    *,
    dashboard_manifest: Mapping[str, Any],
    bi: Path,
    forecast: Path,
    database: Path,
    history: Sequence[Path],
) -> DeadlineInputs:
    """Load the retained population, independent of which runs are visible on the dashboard."""
    export = _Export(bi, dashboard._read_source_manifest(bi))
    runs, shadow, older = _registrations(export, dashboard_manifest)
    stamp = utc_instant(export.source["created_at"])
    anchor, original = _original(forecast, runs)
    artifacts = {anchor: original}
    for path in history:
        rid, a = _original(path, runs)
        if rid in artifacts:
            raise ValueError("duplicate original")
        artifacts[rid] = a
    teams = export.season("dim_team_season")
    clubs = dict(teams.select("team_id", "team_code").iter_rows())
    if len(clubs) != teams.height or len(set(clubs.values())) != len(clubs):
        raise ValueError("ambiguous season clubs")
    snapshots = _read_snapshots(database, artifacts, anchor, clubs)
    current = snapshots[anchor]
    clock = original.manifest.live_inputs.bootstrap_known_at
    origins, late = _choose(runs, artifacts, snapshots, anchor)
    _facts(export, artifacts)
    events = _events(export, current, clubs, clock)
    players, outcomes, finalized = _outcomes(export, current, origins, stamp)
    evidence = {
        "version": 1,
        "source": dashboard_manifest["source"],
        "anchor": anchor,
        "records": sorted(
            (rid, runs[rid]["artifact_sha256"], runs[rid]["created_at"].isoformat())
            for rid in artifacts
        ),
    }
    digest = hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return DeadlineInputs(
        SEASON,
        PLAYER_MODEL,
        anchor,
        original.manifest.as_of,
        clock,
        stamp,
        digest,
        max((gw for gw, e in events.items() if e.finished and e.data_checked), default=None),
        len(runs),
        shadow,
        older,
        late,
        origins,
        clubs,
        events,
        current.fixtures,
        players,
        outcomes,
        finalized,
    )
