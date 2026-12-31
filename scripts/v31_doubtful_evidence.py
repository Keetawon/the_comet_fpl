"""Link doubtful zeroes to later, cutoff-known injury reports in a retained replay only."""

import hashlib
import json
import re
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import duckdb
from pydantic import BaseModel, PositiveInt, TypeAdapter

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.jobs.v31_replay import ReplayInputs, Row
from fpl.publish.export import _utc_from_epoch_us
from fpl.publish.v31_player_history import _capture, _Fixture, _Index
from fpl.validate.v3_evidence_input import unique_fields
from fpl.validate.v3_fixture_availability import _LONDON, _Element, _Event, _notice, _Team


class _Player(_Element):
    id: PositiveInt


class _EventStatus(_Event):
    finished: bool
    data_checked: bool


class _Roster(BaseModel):
    teams: list[_Team]
    elements: list[_Player]
    events: list[_EventStatus]


def _read(raw: bytes) -> _Roster:
    data = _Roster.model_validate(json.loads(raw, object_pairs_hook=unique_fields), strict=True)
    if (
        len({p.code for p in data.elements}) != len(data.elements)
        or len({p.id for p in data.elements}) != len(data.elements)
        or len({p.id for p in data.teams}) != len(data.teams)
        or len({p.code for p in data.teams}) != len(data.teams)
        or len({e.id for e in data.events}) != len(data.events)
    ):
        raise ValueError("duplicate bootstrap identity")
    return data


def _registry(
    con: duckdb.DuckDBPyConnection, season: str, cid: str, stamp: datetime
) -> tuple[str, _Roster]:
    """Check the exact archived bootstrap against both the capture manifest and payload row."""
    rows = con.execute(
        """
        SELECT c.manifest::VARCHAR,c.manifest_sha256,c.payload_count,
               p.payload::VARCHAR,p.sha256,p.byte_count
        FROM snapshot_capture c JOIN snapshot_payload p USING(capture_id)
        WHERE c.season=? AND c.capture_id=? AND c.captured_at=?
          AND p.endpoint='bootstrap-static' AND p.parameter=''
    """,
        [season, cid, stamp],
    ).fetchall()
    if len(rows) != 1:
        raise ValueError("missing kickoff bootstrap")
    body, msha, count, text, digest, size = rows[0]
    raw = text.encode()
    index = _Index.model_validate(json.loads(body, object_pairs_hook=unique_fields), strict=True)
    entries = [p for p in index.payloads if p.endpoint == "bootstrap-static"]
    if (
        hashlib.sha256(body.encode()).hexdigest() != msha
        or count != len(index.payloads)
        or len(entries) != 1
        or entries[0].parameter
        or entries[0].sha256 != digest
        or entries[0].byte_count != size
        or len(raw) != size
        or hashlib.sha256(raw).hexdigest() != digest
    ):
        raise ValueError("bootstrap digest mismatch")
    return digest, _read(raw)


def _proof(p: _Player, known: datetime, cid: str, digest: str) -> Row:
    if p.news_added and p.news_added > known:
        raise ValueError("future news in bootstrap")
    prefix, sep, _ = (p.news or "").partition(" - ")
    injury = (
        prefix
        if sep
        and re.fullmatch(r"(?:[A-Za-z /'-]+ injury|Knock|Concussion)", prefix, re.I)
        and not re.search(r"suspend|suspension|parent[- ]club|ineligib", p.news or "", re.I)
        else None
    )
    return {
        "capture_id": cid,
        "known_at": known.astimezone(UTC).isoformat(),
        "sha256": digest,
        "status": p.status,
        "chance": p.chance_of_playing_next_round,
        "injury": injury,
        "news_added": p.news_added.isoformat() if p.news_added else None,
    }


def _link(row: Row) -> str:
    latest = row["latest"]
    proof = row["proof"]
    if not proof:
        return "no_missed_fixture"
    if any(v["status"] not in {"i", "d"} for v in proof):
        return "interrupted"
    if any(v["news_added"] != latest["news_added"] for v in proof):
        return "changed_timestamp"
    if any(v["injury"] != latest["injury"] for v in proof):
        return "changed_injury"
    if any(
        v["chance"] != 0 if v["status"] == "i" else v["chance"] not in (25, 50, 75) for v in proof
    ):
        return "unverified_chance"
    doubt = [v["fixture"] for v in proof if v["status"] == "d"]
    if not doubt:
        return "no_doubtful_zero"
    if len(doubt) == len(proof):
        return "no_later_injured_zero"
    if any(v["status"] != "d" for v in proof[: len(doubt)]):
        return "interrupted"
    row["fixtures"] = doubt
    return "linked"


def evidence(
    con: duckdb.DuckDBPyConnection,
    artifact: ProspectivePointsArtifact,
    inputs: ReplayInputs,
    codes: set[int],
) -> dict[str, Any]:
    """Called after prepare(). Validate every team leg from original news time to cutoff."""
    m = artifact.manifest
    live = m.live_inputs
    cutoff = live.bootstrap_known_at
    if (
        m.season != "2026-27"
        or cutoff > m.as_of
        or any(type(c) is not int or c <= 0 for c in codes)
    ):
        raise ValueError("invalid evidence season, code or cutoff")
    raw = _capture(con, m)
    if raw["bootstrap-static", ""] != inputs.bootstrap:
        raise ValueError("different original bootstrap")
    current = _read(inputs.bootstrap)
    teams = {t.id: t.code for t in current.teams}
    players = {p.code: p for p in current.elements}
    if teams != inputs.teams or not codes <= players.keys():
        raise ValueError("invalid current identity")
    final = {e.id for e in current.events if e.finished and e.data_checked}
    fixtures = TypeAdapter(list[_Fixture]).validate_python(
        json.loads(raw["fixtures", ""], object_pairs_hook=unique_fields), strict=True
    )
    if len({g.id for g in fixtures}) != len(fixtures):
        raise ValueError("duplicate fixture identity")
    # The V3 status lookup uses the latest staged record by kickoff, including exact ties.
    # Select by permanent player first. Never search backwards for a matching club/status.
    rows = con.execute(
        """
        SELECT p.code,p.element,epoch_us(p.known_at),p.capture_id,p.status,p.team_id,t.team_code
        FROM stg_live_player_version p LEFT JOIN stg_live_team_version t
          USING (season,team_id,known_at,capture_id)
        WHERE p.season=? AND p.known_at<=? AND p.code IN (SELECT unnest(?))
        ORDER BY p.known_at DESC,p.capture_id DESC
    """,
        [m.season, m.as_of, sorted(codes)],
    ).fetchall()
    by_code: dict[int, list[tuple[Any, ...]]] = {c: [] for c in codes}
    for code, element, known_us, *rest in rows:
        # A bare TIMESTAMPTZ needs pytz, which is not a project dependency.
        by_code[code].append((code, element, _utc_from_epoch_us(known_us), *rest))
    lookup = lru_cache(maxsize=None)(_registry)

    def check(code: int, p: _Player, row: Row) -> str:
        notice = _notice(p, 2026)
        if (
            p.status != "i"
            or p.chance_of_playing_next_round != 0
            or p.news_added is None
            or not row["latest"]["injury"]
            or not notice
            or notice < cutoff.astimezone(_LONDON).date()
        ):
            return "unverified_current"
        club = row["club_code"]
        versions = by_code[code]
        if len({v[3] for v in versions}) != len(versions):
            raise ValueError("duplicate staged player identity")
        records = [
            r
            for r in inputs.runtime.player_engine._by_code.get(code, [])
            if r.season == m.season and r.kickoff_ts >= p.news_added.timestamp()
        ]
        seen = {r.fixture: r for r in records}
        if len(seen) != len(records):
            raise ValueError("duplicate history")
        if any(r.team_code != club for r in records):
            return "changed_club"
        games = sorted(
            (
                g
                for g in fixtures
                if p.team in (g.team_h, g.team_a)
                and g.kickoff_time
                and p.news_added <= g.kickoff_time < m.as_of
            ),
            key=lambda g: (g.kickoff_time, g.id),
        )
        if any(not g.finished or g.event not in final for g in games):
            return "unfinalized"
        if seen.keys() != {g.id for g in games}:
            return "incomplete_history"
        for g in games:
            kickoff = g.kickoff_time
            assert kickoff is not None
            r = seen[g.id]
            home = p.team == g.team_h
            if (
                r.code != code
                or r.kickoff_ts != kickoff.timestamp()
                or r.gw != g.event
                or r.was_home != home
                or teams.get(g.team_a if home else g.team_h) != r.opponent_code
            ):
                raise ValueError("fixture history identity conflict")
            if r.minutes != 0 or r.starts != 0:
                return "played"
            if not r.starts_observed:
                return "missing_starts"
            v = next((entry for entry in versions if entry[2] <= kickoff), None)
            if v is None:
                return "missing_kickoff_status"
            _, element, known, cid, status, tid, tc = v
            digest, registry = lookup(con, m.season, cid, known)
            player = next((q for q in registry.elements if q.code == code), None)
            if (
                not player
                or player.id != element
                or player.team != tid
                or {t.id: t.code for t in registry.teams}.get(tid) != tc
            ):
                raise ValueError("bootstrap identity conflict")
            if tc != club:
                return "changed_club"
            if status != player.status or r.was_unavailable_zero != (
                status in {"i", "s", "u", "n"}
            ):
                raise ValueError("kickoff status differs from retained V3 history")
            proof = _proof(player, known, cid, digest)
            proof.update(
                fixture=g.id,
                gw=g.event,
                kickoff=kickoff.isoformat(),
                minutes=r.minutes,
                starts=r.starts,
                club_code=tc,
            )
            row["proof"].append(proof)
        # A return to training or a new doubt between kickoffs breaks the link.
        # Check every staged version since the first leg, including transfers back.
        if games:
            first = games[0].kickoff_time
            assert first is not None
            timeline = [v for v in reversed(versions) if first <= v[2] <= cutoff]
            injured = row["proof"][0]["status"] == "i"
            row["intervening_versions"] = len(timeline)
            for _, element, _, cid, status, tid, tc in timeline:
                if tid != p.team or element != p.id:
                    return "changed_club"
                if tc != club:
                    raise ValueError("club identity conflict")
                if cid == live.bootstrap_capture_id and status != p.status:
                    raise ValueError("staged current status contradiction")
                if status not in {"i", "d"} or (injured and status == "d"):
                    return "interrupted"
                injured = status == "i"
        return _link(row)

    results: Row = {}
    for code in sorted(codes):
        p = players[code]
        record: Row = {
            "club_code": teams[p.team],
            "fixtures": [],
            "proof": [],
            "latest": _proof(p, cutoff, live.bootstrap_capture_id, live.bootstrap_payload_sha256),
        }
        record["reason"] = check(code, p, record)
        results[str(code)] = record
    return {"players": results, "season": m.season, "as_of": m.as_of.isoformat()}
