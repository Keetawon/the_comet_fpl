"""Read finalized minutes and starts from archived 2026-27 player history, offline."""

import gzip
import hashlib
import io
import json
import re
import tarfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt, TypeAdapter

from fpl.validate.v3_evidence_input import unique_fields
from fpl.validate.v3_fixture_availability import Instant


@dataclass(frozen=True)
class Match:
    minutes: int
    started: bool
    kickoff: datetime


@dataclass(frozen=True)
class History:
    captured_at: datetime
    digest: str
    clubs: dict[int, tuple[int, ...]]
    matches: dict[tuple[int, int, int], Match]
    sides: dict[int, tuple[int, int]]  # fixture -> permanent home, away codes


class _Manifest(BaseModel):
    schema_version: Literal["1"]
    season: Literal["2026-27"]
    mode: Literal["player-history"]
    history_through_gw: PositiveInt
    captured_at: Instant
    element_payloads: PositiveInt
    player_fixture_rows: NonNegativeInt


class _Identity(BaseModel):
    id: PositiveInt
    code: PositiveInt


class _Event(BaseModel):
    id: PositiveInt
    finished: bool
    data_checked: bool


class _Bootstrap(BaseModel):
    events: list[_Event]
    elements: list[_Identity]
    teams: list[_Identity]


class _Fixture(BaseModel):
    id: PositiveInt
    event: PositiveInt | None
    team_h: PositiveInt
    team_a: PositiveInt
    finished: bool
    kickoff_time: Instant | None


class _Leg(BaseModel):
    element: PositiveInt
    fixture: PositiveInt
    round: PositiveInt
    was_home: bool
    opponent_team: PositiveInt
    kickoff_time: Instant
    minutes: Annotated[int, Field(ge=0, le=90)]
    starts: Annotated[int, Field(ge=0, le=1)]


class _Summary(BaseModel):
    history: list[_Leg]


def _parse(raw: bytes) -> Any:
    return json.loads(raw, object_pairs_hook=unique_fields)


def _codes(identities: list[_Identity]) -> dict[int, int]:
    codes = {v.id: v.code for v in identities}
    if not codes or len(codes) != len(identities) or len(set(codes.values())) != len(codes):
        raise ValueError("missing or ambiguous registry identity")
    return codes


def _payloads(folder: Path, manifest: bytes) -> tuple[dict[str, bytes], str]:
    """Bind the manifest and compressed bytes to the exact files parsed below."""
    sums = (folder / "SHA256SUMS").read_bytes()
    expected = {"bootstrap-static.json.gz", "fixtures.json.gz", "element-summary.tar.gz"}
    verified: dict[str, bytes] = {}
    for line in sums.decode().splitlines():
        digest, _, path = line.partition("  ")
        name = Path(path).name
        if name not in expected or name in verified:
            raise ValueError("unexpected or duplicate history checksum")
        raw = (folder / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"checksum mismatch for {folder / name}")
        verified[name] = raw
    if verified.keys() != expected or {p.name for p in folder.glob("*.gz")} != expected:
        raise ValueError("incomplete history checksum inventory")
    return verified, hashlib.sha256(manifest + sums).hexdigest()


def _matches(
    raw: bytes,
    manifest: _Manifest,
    players: dict[int, int],
    teams: dict[int, int],
    fixtures: dict[int, _Fixture],
) -> dict[tuple[int, int, int], Match]:
    matches: dict[tuple[int, int, int], Match] = {}
    members: set[int] = set()
    rows = 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for member in archive:
            if member.isdir() and member.name in {".", "./"}:
                continue
            name = re.fullmatch(r"(?:\./)?([1-9][0-9]*)\.json", member.name)
            if not name or not member.isfile():
                raise ValueError("unexpected history archive member")
            element = int(name[1])
            if element not in players or element in members:
                raise ValueError("unregistered or repeated history member")
            members.add(element)
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError("unreadable history member")
            summary = _Summary.model_validate(_parse(stream.read()), strict=True)
            rows += len(summary.history)
            seen: set[int] = set()
            for leg in summary.history:
                fx = fixtures.get(leg.fixture)
                if (
                    leg.element != element
                    or leg.fixture in seen
                    or fx is None
                    or leg.round != fx.event
                ):
                    raise ValueError("ambiguous player or fixture in history")
                seen.add(leg.fixture)
                # Summaries are cumulative. Never backfill an earlier week from a later file.
                if leg.round != manifest.history_through_gw:
                    continue
                own, opp = (fx.team_h, fx.team_a) if leg.was_home else (fx.team_a, fx.team_h)
                if leg.opponent_team != opp or leg.kickoff_time != fx.kickoff_time:
                    raise ValueError("fixture side or kickoff mismatch")
                key = (players[element], teams[own], fx.id)
                matches[key] = Match(leg.minutes, bool(leg.starts), leg.kickoff_time)
    if members != players.keys() or rows != manifest.player_fixture_rows:
        raise ValueError("incomplete history members or rows")
    return matches


def _week(folder: Path, gw: int, as_of: datetime) -> History | None:
    raw = (folder / "manifest.json").read_bytes()
    manifest = _Manifest.model_validate(_parse(raw), strict=True)
    if manifest.history_through_gw != gw:
        raise ValueError("history directory and manifest gameweek disagree")
    if manifest.captured_at > as_of:
        return None
    files, digest = _payloads(folder, raw)
    registry = _Bootstrap.model_validate(
        _parse(gzip.decompress(files["bootstrap-static.json.gz"])), strict=True
    )
    events = {event.id: event for event in registry.events}
    if gw not in events or len(events) != len(registry.events):
        raise ValueError("missing or ambiguous history event")
    if not events[gw].finished or not events[gw].data_checked:
        return None
    players = _codes(registry.elements)
    teams = _codes(registry.teams)
    if len(players) != manifest.element_payloads:
        raise ValueError("registry and manifest player counts disagree")
    schedule = TypeAdapter(list[_Fixture]).validate_python(
        _parse(gzip.decompress(files["fixtures.json.gz"])), strict=True
    )
    fixtures = {f.id: f for f in schedule}
    if len(fixtures) != len(schedule):
        raise ValueError("duplicate fixture id")
    by_club: dict[int, list[tuple[datetime, int]]] = {c: [] for c in teams.values()}
    sides: dict[int, tuple[int, int]] = {}
    for fx in schedule:
        if fx.event != gw:
            continue
        if not fx.finished:
            return None
        if fx.kickoff_time is None or fx.kickoff_time >= manifest.captured_at:
            raise ValueError("finished fixture missing a prior kickoff")
        if fx.team_h == fx.team_a or fx.team_h not in teams or fx.team_a not in teams:
            raise ValueError("unknown or identical fixture clubs")
        sides[fx.id] = (teams[fx.team_h], teams[fx.team_a])
        for club in sides[fx.id]:
            games = by_club[club]
            if any(stamp == fx.kickoff_time for stamp, _ in games):
                raise ValueError("simultaneous fixtures for one club")
            games.append((fx.kickoff_time, fx.id))
    clubs = {c: tuple(f for _, f in sorted(games)) for c, games in by_club.items()}
    matches = _matches(files["element-summary.tar.gz"], manifest, players, teams, fixtures)
    return History(manifest.captured_at, digest, clubs, matches, sides)


def load_history(root: Path, *, as_of: datetime, through_gw: int) -> dict[int, History]:
    """Return each available, checked week known by the cutoff. Missing legs stay absent."""
    if as_of.utcoffset() is None:
        raise ValueError("history cutoff must be timezone aware")
    if type(through_gw) is not int or not 0 <= through_gw <= 38:
        raise ValueError("invalid history horizon")
    if not root.is_dir():
        raise ValueError("missing player-history season directory")
    weeks: dict[int, History] = {}
    seen: set[int] = set()
    for gw in range(1, through_gw + 1):
        folder = root / f"gw-{gw}"
        if not folder.exists():
            continue
        history = _week(folder, gw, as_of)
        if history is None:
            continue
        if seen.intersection(history.sides):
            raise ValueError("fixture finalized in multiple gameweeks")
        seen.update(history.sides)
        weeks[gw] = history
    return weeks
