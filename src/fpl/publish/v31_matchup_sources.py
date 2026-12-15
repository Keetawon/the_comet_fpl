"""Cutoff-bound official results, direct SDP observations and archived deadline tiers."""

import gzip
import hashlib
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import duckdb
from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt, TypeAdapter

from fpl.artifacts.prospective_points import ForecastArtifactManifest
from fpl.ingest.pl_sdp import SdpSchemaError, parse_team_stats
from fpl.publish.v31_matchup_profiles import MEASURES, Historical, Side, tier_labels
from fpl.publish.v31_player_history import Instant, _capture, _state, _Team
from fpl.transform.competitive_participation import uint
from fpl.validate.v3_evidence_input import is_primary_v3, unique_fields

type Metrics = dict[str, float | None]
type Evidence = list[tuple[str, ...]]


@dataclass(frozen=True)
class MatchupSources:
    team_codes: dict[int, int]
    fixture_teams: dict[int, tuple[int, int]]
    sides: tuple[Side, ...]
    historical: Historical
    source_sha256: str
    last_final_gw: int | None
    revised_kickoffs: int
    kickoffs: dict[int, datetime]

    @property
    def clubs(self) -> tuple[int, ...]:
        return tuple(sorted(self.team_codes.values()))


class _Event(BaseModel):
    id: PositiveInt = Field(le=38)
    deadline_time: Instant | None = None
    is_next: bool | None = None


class _Bootstrap(BaseModel):
    teams: list[_Team]
    events: list[_Event]


class _Game(BaseModel):
    id: PositiveInt
    team_h: PositiveInt
    team_a: PositiveInt
    event: PositiveInt | None = Field(default=None, le=38)
    kickoff_time: Instant | None = None
    finished: bool
    team_h_score: NonNegativeInt | None = None
    team_a_score: NonNegativeInt | None = None


@dataclass
class _Snapshot:
    clubs: dict[int, int]
    events: dict[int, _Event]
    games: dict[int, _Game]
    sides: list[Side]
    kickoffs: dict[int, datetime]


def _snapshot(bootstrap: bytes, fixtures: bytes, stamp: datetime, season: str) -> _Snapshot:
    data = _Bootstrap.model_validate(
        json.loads(bootstrap, object_pairs_hook=unique_fields), strict=True
    )
    clubs = {t.id: t.code for t in data.teams}
    events = {e.id: e for e in data.events}
    if (
        len(clubs) != 20
        or len(data.teams) != 20
        or len(set(clubs.values())) != 20
        or len(events) != len(data.events)
        or sum(e.is_next is True for e in data.events) > 1
    ):
        raise ValueError("ambiguous bootstrap identity")
    rows = TypeAdapter(list[_Game]).validate_python(
        json.loads(fixtures, object_pairs_hook=unique_fields), strict=True
    )
    games = {g.id: g for g in rows}
    if len(games) != len(rows) or len({(g.team_h, g.team_a) for g in rows}) != len(rows):
        raise ValueError("duplicate fixture identity")
    sides: list[Side] = []
    first = events.get(1)
    # The fixtures endpoint can still describe last season after bootstrap rolls over.
    if first is None or first.deadline_time is None:
        return _Snapshot(clubs, events, {}, [], {})
    year = first.deadline_time.year
    if season != f"{year}-{(year + 1) % 100:02d}":
        raise ValueError("opening deadline disagrees with season")
    kickoffs = {}
    for g in rows:
        if g.kickoff_time and g.kickoff_time < first.deadline_time:
            raise ValueError("fixture precedes the season opening deadline")
        if g.team_h == g.team_a or g.team_h not in clubs or g.team_a not in clubs:
            raise ValueError("invalid fixture clubs")
        if (
            not g.finished
            or g.event is None
            or g.kickoff_time is None
            or g.kickoff_time >= stamp
            or g.team_h_score is None
            or g.team_a_score is None
        ):
            continue
        event = events.get(g.event)
        if event and event.deadline_time and g.kickoff_time < event.deadline_time:
            raise ValueError("finished fixture predates its event deadline")
        kickoffs[g.id] = g.kickoff_time
        home, away = clubs[g.team_h], clubs[g.team_a]
        sides.extend(
            (
                Side(g.id, g.event, home, away, True, g.team_h_score, g.team_a_score, {}),
                Side(g.id, g.event, away, home, False, g.team_a_score, g.team_h_score, {}),
            )
        )
    return _Snapshot(clubs, events, games, sides, kickoffs)


# Limit both raw and staged versions before bringing any observations into Python.
# Rank preserves ties so that conflicting captures cannot win by arbitrary identifier.
_STATS = """
WITH versions AS (
    SELECT x.fixture, r.sdp_match_id, r.payload_id, r.fetched_at, r.payload, r.sha256,
           r.byte_count
    FROM raw_pl_sdp_payload r
    JOIN stg_pl_sdp_fixture_crosswalk x
      ON x.season=r.season AND x.sdp_match_id=r.sdp_match_id
    WHERE r.season=? AND r.provider='pl_sdp' AND r.endpoint='match_stats'
      AND r.status_code=200 AND r.fetched_at<=? AND x.resolved_at<=?
      AND x.corroborated_kickoff AND x.corroborated_teams AND x.corroborated_score
      AND x.fixture IN (SELECT unnest(?))
    QUALIFY rank() OVER (PARTITION BY r.sdp_match_id ORDER BY r.fetched_at DESC)=1
)
SELECT v.fixture, v.sdp_match_id, v.payload_id, v.payload::VARCHAR, v.sha256,
       v.byte_count, s.side, s.sdp_team_id, s.known_at=v.fetched_at,
       s.goals, s.shots, s.expected_goals, s.shots_inside_box, s.shots_outside_box,
       s.touches_in_opposition_box, s.penalty_area_entries
FROM versions v LEFT JOIN stg_pl_sdp_team_match_stats s
  ON s.payload_id=v.payload_id AND s.sdp_match_id=v.sdp_match_id AND s.known_at<=?
ORDER BY v.fixture, s.side
"""
_FIELDS = (
    "goals",
    "totalScoringAtt",
    "expectedGoals",
    "attemptsIbox",
    "attemptsObox",
    "touchesInOppBox",
    "penAreaEntries",
)


def _measurements(
    con: duckdb.DuckDBPyConnection, manifest: ForecastArtifactManifest, sides: list[Side]
) -> tuple[Side, ...]:
    if not sides:
        return ()
    cutoff = manifest.as_of
    matches = defaultdict(list)
    for row in con.execute(
        _STATS, [manifest.season, cutoff, cutoff, [s.fixture for s in sides if s.home], cutoff]
    ).fetchall():
        matches[row[0]].append(row)
    observed: dict[tuple[int, bool], Metrics] = {}
    official = {(s.fixture, s.home): s for s in sides}
    seen: set[int] = set()
    for fixture, rows in matches.items():
        _, match, payload, text, digest, size, *_ = rows[0]
        if (
            len(rows) != 2
            or match in seen
            or any(r[1:3] != (match, payload) or not r[8] for r in rows)
            or {r[6] for r in rows} != {"home", "away"}
        ):
            raise ValueError("ambiguous or inconsistent SDP match version")
        seen.add(match)
        raw = text.encode()
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("invalid SDP digest or length")
        body = json.loads(raw, object_pairs_hook=unique_fields)
        if (
            isinstance(body, dict)
            and "matchId" in body
            and uint(body["matchId"], "stats match") != match
        ):
            raise ValueError("stats match id mismatch")
        try:
            parsed = parse_team_stats(body, match_id=match)
        except SdpSchemaError as error:
            raise ValueError("invalid SDP side data") from error
        staged = {r[6]: r for r in rows}
        for side in parsed:
            key = fixture, side.side == "home"
            expected = official[key]
            record = staged[side.side]
            values = tuple(side.stats.get(name) for name in _FIELDS)
            for name, value in zip(_FIELDS, values, strict=True):
                if value is not None and (
                    type(value) not in (int, float)
                    or not math.isfinite(value)
                    or value < 0
                    or (name != "expectedGoals" and not float(value).is_integer())
                ):
                    raise ValueError("invalid SDP measurement")
            if (
                side.team_id != expected.club
                or record[7] != expected.club
                or values[0] != expected.goals
                or values != record[9:]
            ):
                raise ValueError("SDP club, score or staged measurement disagrees")
            _, total, xg, inside, outside, touches, entries = values
            if inside is None or outside is None or inside + outside != total:
                outside = None
            observed[key] = dict(
                zip(MEASURES, (xg, inside, outside, touches, entries), strict=True)
            )
    return tuple(
        replace(s, measures=observed.get((s.fixture, s.home), dict.fromkeys(MEASURES)))
        for s in sides
    )


class _Header(BaseModel):
    season: str
    schema_version: Literal["1"] = "1"
    captured_at: Instant
    fixtures_endpoint: Literal["rolled-over", "stale", "unknown"] = "unknown"


def _archived(directory: Path, stamp: datetime, season: str) -> tuple[_Snapshot, str]:
    checksums: dict[str, str] = {}
    sums = (directory / "SHA256SUMS").read_bytes()
    prefix = f"snapshots/daily/{directory.parent.name}/{directory.name}/"
    for line in sums.decode().splitlines():
        sha, _, path = line.partition("  ")
        name = path.removeprefix(prefix)
        if (
            not re.fullmatch("[a-f0-9]{64}", sha)
            or name in checksums
            or not re.fullmatch(r"[A-Za-z0-9_.-]+\.gz", name)
        ):
            raise ValueError("invalid archived checksum identity")
        checksums[name] = sha

    def payload(name: str) -> bytes:
        raw = (directory / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != checksums.get(name):
            raise ValueError("archived checksum mismatch")
        return gzip.decompress(raw)

    snapshot = _snapshot(
        payload("bootstrap-static.json.gz"), payload("fixtures.json.gz"), stamp, season
    )
    return snapshot, hashlib.sha256(sums).hexdigest()


def _history(
    archive: Path, current: _Snapshot, manifest: ForecastArtifactManifest, evidence: Evidence
) -> tuple[Historical, int]:
    by_week: dict[int, list[Side]] = defaultdict(list)
    for s in current.sides:
        if s.home:
            by_week[s.gw].append(s)
    history: dict[tuple[int, int, bool, str], str] = {}
    revised = 0
    directories = []
    for directory in archive.glob("*/*"):
        if directory.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{6}Z", directory.name):
            stamp = datetime.strptime(directory.name, "%Y-%m-%dT%H%M%SZ").replace(tzinfo=UTC)
            if stamp < manifest.as_of:
                if directory.parent.name != stamp.date().isoformat():
                    raise ValueError("invalid archive timestamp directory")
                directories.append((stamp, directory))
    directories.sort(reverse=True)
    for gw in sorted(by_week):
        event = current.events.get(gw)
        if not event or not event.deadline_time or event.deadline_time > manifest.as_of:
            continue
        deadline = event.deadline_time
        prior = max(
            (e.deadline_time for e in current.events.values() if e.id < gw and e.deadline_time),
            default=None,
        )
        for stamp, directory in directories:
            if stamp >= deadline or (prior and stamp < prior):
                continue
            raw = (directory / "manifest.json").read_bytes()
            header = _Header.model_validate(
                json.loads(raw, object_pairs_hook=unique_fields), strict=True
            )
            if header.season != manifest.season:
                continue
            if header.captured_at != stamp:
                raise ValueError("invalid archived timestamp")
            if header.fixtures_endpoint != "rolled-over":
                evidence.append(
                    (str(gw), directory.name, hashlib.sha256(raw).hexdigest(), "unavailable")
                )
                break
            old, sums = _archived(directory, stamp, manifest.season)
            evidence.append((str(gw), directory.name, hashlib.sha256(raw).hexdigest(), sums))
            if old.clubs != current.clubs:
                raise ValueError("historical club identity changed")
            for game in old.games.values():
                now = current.games.get(game.id)
                if now and (now.team_h, now.team_a) != (game.team_h, game.team_a):
                    raise ValueError("historical fixture identity changed")
            candidate = old.events.get(gw)
            if not candidate or not candidate.deadline_time:
                break
            if candidate.deadline_time != deadline:
                raise ValueError("historical deadline disagrees")
            if any(e.is_next is not None for e in old.events.values()) and not candidate.is_next:
                break
            labels = tier_labels(current.clubs.values(), old.sides)
            for side in by_week[gw]:
                past = old.games.get(side.fixture)
                if not past or past.event != gw or past.kickoff_time is None:
                    continue
                kickoff = current.games[side.fixture].kickoff_time
                if (
                    past.finished
                    or past.kickoff_time < deadline
                    or kickoff is None
                    or kickoff < deadline
                ):
                    raise ValueError("historical fixture predates its deadline")
                revised += int(past.kickoff_time != kickoff)
                for club, home in ((side.club, True), (side.opponent, False)):
                    for unit in ("attack", "defence"):
                        label = labels.get((club, home, unit))
                        if label:
                            history[side.fixture, club, home, unit] = label
            break
    return history, revised


def read_matchup_sources(
    database: Path, manifest: ForecastArtifactManifest, archive: Path
) -> MatchupSources:
    """Read a trusted checkpointed forecast copy and local daily archives, without writes."""
    live = manifest.live_inputs
    if not is_primary_v3(manifest) or not live.bootstrap_capture_id.strip():
        raise ValueError("expected primary V3 and original capture")
    if any(t.utcoffset() != timedelta(0) for t in (manifest.as_of, live.bootstrap_known_at)):
        raise ValueError("expected UTC forecast and capture timestamps")
    database = database.resolve(strict=True)
    state = _state(database)
    with database.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != manifest.database_sha256 or _state(database) != state:
        raise ValueError("database digest mismatch or file changed")
    with duckdb.connect(
        str(database), read_only=True, config={"enable_external_access": "false"}
    ) as con:
        con.execute("SET TimeZone='UTC'")
        payloads = _capture(con, manifest)
        fixtures = payloads["fixtures", ""]
        current = _snapshot(
            payloads["bootstrap-static", ""], fixtures, live.bootstrap_known_at, manifest.season
        )
        sides = _measurements(con, manifest, current.sides)
    if _state(database) != state:
        raise ValueError("database changed during read")
    evidence: Evidence = [
        (
            manifest.season,
            manifest.as_of.isoformat(),
            digest,
            live.bootstrap_capture_id,
            live.bootstrap_known_at.isoformat(),
            live.bootstrap_payload_sha256,
            hashlib.sha256(fixtures).hexdigest(),
        )
    ]
    historical, revised = _history(archive, current, manifest, evidence)
    sha = hashlib.sha256(json.dumps(evidence, separators=(",", ":")).encode()).hexdigest()
    return MatchupSources(
        current.clubs,
        {g.id: (g.team_h, g.team_a) for g in current.games.values()},
        sides,
        historical,
        sha,
        max((s.gw for s in sides), default=None),
        revised,
        current.kickoffs,
    )
