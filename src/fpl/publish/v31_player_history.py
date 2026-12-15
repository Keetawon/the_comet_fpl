"""Original official reports for V3.1 display only, separate from model training history."""

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

import duckdb
from pydantic import BaseModel, BeforeValidator, Field, PositiveInt, TypeAdapter

from fpl.artifacts.prospective_points import ForecastArtifactManifest
from fpl.validate.v3_evidence_input import is_primary_v3, unique_fields, utc_instant

type Recent = dict[str, int | None]
type Payloads = dict[tuple[str, str], bytes]
Instant = Annotated[datetime, BeforeValidator(utc_instant)]


class _Entry(BaseModel):
    endpoint: str
    parameter: str
    sha256: str
    byte_count: int


class _Index(BaseModel):
    schema_version: Literal["1"]
    payloads: list[_Entry]


class _Team(BaseModel):
    id: PositiveInt
    code: PositiveInt


class _Player(BaseModel):
    id: PositiveInt
    code: PositiveInt
    team: PositiveInt
    element_type: int = Field(ge=1, le=5)


class _Bootstrap(BaseModel):
    teams: list[_Team]
    elements: list[_Player]


class _Fixture(BaseModel):
    id: PositiveInt
    team_h: PositiveInt
    team_a: PositiveInt
    event: PositiveInt | None = None
    kickoff_time: Instant | None = None
    finished: bool


class _Observation(BaseModel):
    element: PositiveInt
    fixture: PositiveInt
    opponent_team: PositiveInt
    was_home: bool
    kickoff_time: Instant
    round: PositiveInt
    minutes: int | None = Field(default=None, ge=0, le=90)
    starts: int | None = Field(default=None, ge=0, le=1)


class _Summary(BaseModel):
    history: list[_Observation]


def _state(path: Path) -> tuple[int, ...]:
    if not path.is_file() or Path(str(path) + ".wal").exists():
        raise ValueError("require a checkpointed database")
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _capture(con: duckdb.DuckDBPyConnection, manifest: ForecastArtifactManifest) -> Payloads:
    live = manifest.live_inputs
    headers = con.execute(
        """
        SELECT payload_count, manifest::VARCHAR, manifest_sha256 FROM snapshot_capture
        WHERE capture_id=? AND season=? AND captured_at=? AND captured_at<=?
        """,
        [live.bootstrap_capture_id, manifest.season, live.bootstrap_known_at, manifest.as_of],
    ).fetchall()
    if len(headers) != 1:
        raise ValueError("missing original capture at cutoff")
    count, body, digest = headers[0]
    if hashlib.sha256(body.encode()).hexdigest() != digest:
        raise ValueError("invalid capture manifest digest")
    index = _Index.model_validate(json.loads(body, object_pairs_hook=unique_fields), strict=True)
    expected = {(p.endpoint, p.parameter): p for p in index.payloads}
    if len(expected) != count or len(index.payloads) != count:
        raise ValueError("invalid capture manifest")
    payloads: Payloads = {}
    for endpoint, param, text, sha, size in con.execute(
        """
        SELECT endpoint, parameter, payload::VARCHAR, sha256, byte_count
        FROM snapshot_payload WHERE capture_id=?
        """,
        [live.bootstrap_capture_id],
    ).fetchall():
        key = endpoint, param
        entry = expected.pop(key, None)
        raw = text.encode()
        if (
            entry is None
            or entry.sha256 != sha
            or entry.byte_count != size
            or len(raw) != size
            or hashlib.sha256(raw).hexdigest() != sha
        ):
            raise ValueError("invalid capture payload or parameter")
        if endpoint in ("bootstrap-static", "fixtures") and param:
            raise ValueError("unexpected snapshot parameter")
        payloads[key] = raw
    if expected or ("fixtures", "") not in payloads or ("bootstrap-static", "") not in payloads:
        raise ValueError("incomplete official capture")
    if (
        hashlib.sha256(payloads["bootstrap-static", ""]).hexdigest()
        != live.bootstrap_payload_sha256
    ):
        raise ValueError("bootstrap digest mismatch")
    return payloads


def _micros(value: datetime | None) -> int | None:
    if value is None:
        return None
    return (value - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)


def _verify_stage(
    con: duckdb.DuckDBPyConnection,
    manifest: ForecastArtifactManifest,
    table: str,
    columns: str,
    rows: list[tuple[Any, ...]],
) -> None:
    # Table and projection are constants supplied only by this module.
    live = manifest.live_inputs
    staged = con.execute(
        f"SELECT {columns}, known_at=? FROM {table} WHERE season=? AND capture_id=?",
        [live.bootstrap_known_at, manifest.season, live.bootstrap_capture_id],
    ).fetchall()
    if len(staged) != len(rows) or set(staged) != {(*row, True) for row in rows}:
        raise ValueError("capture and staged identity or coverage disagree")


def _observations(
    payloads: Payloads,
    players: dict[str, _Player],
    fixtures: dict[int, _Fixture],
    con: duckdb.DuckDBPyConnection,
    manifest: ForecastArtifactManifest,
) -> dict[tuple[int, int], _Observation]:
    observed: dict[tuple[int, int], _Observation] = {}
    rows = []
    for (endpoint, param), raw in payloads.items():
        if endpoint != "element-summary":
            continue
        player = players.get(param)
        if player is None:
            raise ValueError("unknown element-summary parameter")
        if player.element_type == 5:
            continue
        summary = _Summary.model_validate(
            json.loads(raw, object_pairs_hook=unique_fields), strict=True
        )
        for obs in summary.history:
            key = player.code, obs.fixture
            match = fixtures.get(obs.fixture)
            if (
                obs.element != player.id
                or key in observed
                or match is None
                or obs.kickoff_time != match.kickoff_time
                or obs.round != match.event
                or obs.opponent_team != (match.team_a if obs.was_home else match.team_h)
            ):
                raise ValueError("duplicate or inconsistent official history")
            observed[key] = obs
            rows.append(
                (
                    obs.element,
                    player.code,
                    obs.fixture,
                    obs.round,
                    _micros(obs.kickoff_time),
                    match.team_h if obs.was_home else match.team_a,
                    obs.opponent_team,
                    obs.was_home,
                    obs.minutes,
                    obs.starts,
                )
            )
    _verify_stage(
        con,
        manifest,
        "stg_live_player_fixture_version",
        "element,code,fixture,gw,epoch_us(kickoff_time),team_id,opponent_team_id,"
        "was_home,minutes,starts",
        rows,
    )
    return observed


def _recent(
    code: int, team: int, games: list[_Fixture], observed: dict[tuple[int, int], _Observation]
) -> Recent | None:
    if not games:
        return None
    # Count club games even when the player was at another club or had no record.
    rows = [
        obs
        for game in games
        if (obs := observed.get((code, game.id))) is not None
        and obs.was_home == (game.team_h == team)
    ]
    minutes = [row.minutes for row in rows if row.minutes is not None]
    starts = [row.starts for row in rows if row.starts is not None]
    return {
        "games": len(games),
        "minutes_games": len(minutes),
        "starts_games": len(starts),
        "minutes": sum(minutes) if minutes else None,
        "starts": sum(starts) if starts else None,
        "sixty": sum(m >= 60 for m in minutes) if minutes else None,
    }


def _read(
    con: duckdb.DuckDBPyConnection, manifest: ForecastArtifactManifest, clubs: Mapping[int, int]
) -> tuple[bytes, dict[int, Recent | None]]:
    payloads = _capture(con, manifest)
    raw = payloads["bootstrap-static", ""]
    data = _Bootstrap.model_validate(json.loads(raw, object_pairs_hook=unique_fields), strict=True)
    teams = {t.id: t.code for t in data.teams}
    players = {str(p.id): p for p in data.elements}
    roster = {p.code: p.team for p in data.elements if p.element_type != 5}
    if (
        len(teams) != len(data.teams)
        or len(set(teams.values())) != len(teams)
        or len(players) != len(data.elements)
        or len({p.code for p in data.elements}) != len(players)
        or any(p.team not in teams for p in data.elements)
        or any(code not in roster or teams[roster[code]] != club for code, club in clubs.items())
    ):
        raise ValueError("ambiguous or inconsistent bootstrap identity")
    _verify_stage(con, manifest, "stg_live_team_version", "team_id,team_code", list(teams.items()))
    _verify_stage(
        con,
        manifest,
        "stg_live_player_version",
        "element,code,team_id,element_type",
        [(p.id, p.code, p.team, p.element_type) for p in players.values() if p.element_type != 5],
    )
    games = TypeAdapter(list[_Fixture]).validate_python(
        json.loads(payloads["fixtures", ""], object_pairs_hook=unique_fields), strict=True
    )
    fixtures = {g.id: g for g in games}
    if len(fixtures) != len(games) or any(
        g.team_h == g.team_a
        or g.team_h not in teams
        or g.team_a not in teams
        or (g.finished and g.kickoff_time is None)
        for g in games
    ):
        raise ValueError("ambiguous fixture identity")
    _verify_stage(
        con,
        manifest,
        "stg_live_fixture_version",
        "fixture,gw,epoch_us(kickoff_time),team_h,team_a,finished",
        [(g.id, g.event, _micros(g.kickoff_time), g.team_h, g.team_a, g.finished) for g in games],
    )
    observations = _observations(payloads, players, fixtures, con, manifest)
    final = sorted(
        (
            g
            for g in games
            if g.finished
            and g.kickoff_time is not None
            and g.kickoff_time < manifest.as_of
            and g.kickoff_time < manifest.live_inputs.bootstrap_known_at
        ),
        key=lambda g: (g.kickoff_time, g.id),
    )
    windows = {team: [g for g in final if team in (g.team_h, g.team_a)][-5:] for team in teams}
    return raw, {
        code: _recent(code, roster[code], windows[roster[code]], observations) for code in clubs
    }


def load_player_history_evidence(
    database: Path, manifest: ForecastArtifactManifest, clubs: Mapping[int, int]
) -> tuple[bytes, dict[int, Recent | None]]:
    """Read the original bootstrap and last five final club games from a trusted immutable copy."""
    if not is_primary_v3(manifest) or not manifest.live_inputs.bootstrap_capture_id.strip():
        raise ValueError("expected primary V3 with original bootstrap identity")
    database = database.resolve(strict=True)
    state = _state(database)
    with database.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != manifest.database_sha256 or _state(database) != state:
        raise ValueError("database digest mismatch or file changed")
    with duckdb.connect(
        str(database), read_only=True, config={"enable_external_access": "false"}
    ) as con:
        con.execute("SET TimeZone='UTC'")
        result = _read(con, manifest, clubs)
    if _state(database) != state:
        raise ValueError("database changed during read")
    return result
