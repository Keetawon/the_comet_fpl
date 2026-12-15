"""Read-only Comet V3.1 penalty evidence for an already cutoff-selected V3 history."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import duckdb
import polars as pl

from fpl.transform.competitive_participation import aware, uint

type Row = dict[str, Any]
type SideKey = tuple[str, int, int]


@dataclass(frozen=True)
class Receipt:
    payload_id: str
    fetched_at: datetime
    sha256: str


@dataclass(frozen=True)
class PenaltyProvenance:
    match_id: int | None = None
    resolved_at: datetime | None = None
    stats: Receipt | None = None
    events: Receipt | None = None


@dataclass(frozen=True)
class PenaltyDecision:
    """Only non-None values authorize replacement, subject to matching baseline totals."""

    provenance: PenaltyProvenance
    taker_reason: str
    attempt_reason: str
    verified_penalty_goals: dict[int, int] | None = None
    corrected_attempts: int | None = None
    baseline_goals: int | None = None
    baseline_attempts: int | None = None


@dataclass
class _Sources:
    match_id: int
    resolved_at: datetime
    corroborated: bool
    live: list[tuple[int, datetime | None, bool]] = field(default_factory=list)
    staged: list[Row] = field(default_factory=list)
    raw: dict[str, list[Row]] = field(default_factory=lambda: defaultdict(list))

    def receipt(self, endpoint: str) -> Receipt | None:
        rows = self.raw.get(endpoint, [])
        if len(rows) != 1:
            return None
        r = rows[0]
        return Receipt(r["payload_id"], r["fetched_at"], r["sha256"])

    def payload(self, endpoint: str, kickoff: datetime) -> Any:
        rows = self.raw.get(endpoint, [])
        if len(rows) != 1:
            raise ValueError("missing" if not rows else "ambiguous")
        r = rows[0]
        if r["fetched_at"] < kickoff:
            raise ValueError("pre-kickoff receipt")
        if hashlib.sha256(r["body"].encode()).hexdigest() != r["sha256"]:
            raise ValueError("digest")
        return json.loads(r["body"], object_pairs_hook=_unique)


def _unique(pairs: list[tuple[str, Any]]) -> Row:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def _load(
    con: duckdb.DuckDBPyConnection, season: str, cutoff: datetime, fixtures: list[int]
) -> dict[int, _Sources]:
    """Retain ties for rejection. Never rank only the revisions that pass validation."""
    rows = con.execute(
        """
        SELECT fixture,sdp_match_id,resolved_at,
               corroborated_kickoff AND corroborated_teams AND corroborated_score AS ok
        FROM stg_pl_sdp_fixture_crosswalk
        WHERE season=? AND resolved_at<=? AND fixture IN (SELECT unnest(?))
    """,
        [season, cutoff, fixtures],
    ).pl()
    sources = {
        r["fixture"]: _Sources(r["sdp_match_id"], r["resolved_at"], r["ok"])
        for r in rows.iter_rows(named=True)
    }
    if not sources:
        return sources
    # A discarded live revision can leave an archive row in load_player_history.
    # Rank all known revisions, exposing only identity and past minutes availability.
    latest = con.execute(
        """
        SELECT fixture,code,kickoff_time,
               CASE WHEN kickoff_time<? THEN minutes IS NOT NULL ELSE false END
        FROM mart_fact_player_fixture_live
        WHERE season=? AND known_at<=? AND fixture IN (SELECT unnest(?))
        QUALIFY row_number() OVER (
            PARTITION BY season,fixture,code ORDER BY known_at DESC,capture_id DESC
        )=1
    """,
        [cutoff, season, cutoff, list(sources)],
    ).pl()
    for fixture, code, kickoff, has_minutes in latest.iter_rows():
        sources[fixture].live.append((code, kickoff, has_minutes))
    matches = {s.match_id: s for s in sources.values()}
    staged = con.execute(
        """
        SELECT sdp_match_id,side,payload_id,known_at,sdp_team_id,stats_json::VARCHAR AS stats
        FROM stg_pl_sdp_team_match_stats
        WHERE known_at<=? AND sdp_match_id IN (SELECT unnest(?))
        QUALIFY known_at=max(known_at) OVER (PARTITION BY sdp_match_id,side)
    """,
        [cutoff, list(matches)],
    ).pl()
    for r in staged.iter_rows(named=True):
        matches[r["sdp_match_id"]].staged.append(r)
    raw = con.execute(
        """
        SELECT sdp_match_id,endpoint,payload_id,fetched_at,sha256,payload::VARCHAR AS body
        FROM raw_pl_sdp_payload
        WHERE season=? AND provider='pl_sdp' AND endpoint IN ('match_stats','match_events')
          AND status_code BETWEEN 200 AND 299 AND fetched_at<=?
          AND sdp_match_id IN (SELECT unnest(?))
        QUALIFY fetched_at=max(fetched_at) OVER (PARTITION BY sdp_match_id,endpoint)
    """,
        [season, cutoff, list(matches)],
    ).pl()
    for r in raw.iter_rows(named=True):
        matches[r["sdp_match_id"]].raw[r["endpoint"]].append(r)
    return sources


def _count(value: object) -> int:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if type(value) is not int or value < 0:
        raise ValueError("unmeasured or invalid count")
    return value


def _clubs(rows: list[Row]) -> dict[str, int]:
    clubs: dict[str, int] = {}
    players: set[int] = set()
    for r in rows:
        if type(r["was_home"]) is not bool or r["kickoff_time"] != rows[0]["kickoff_time"]:
            raise ValueError("side")
        side = "home" if r["was_home"] else "away"
        team = r["team_code"]
        code = r["code"]
        if type(team) is not int or type(code) is not int or team <= 0 or code <= 0:
            raise ValueError("identity")
        if code in players or clubs.setdefault(side, team) != team:
            raise ValueError("identity")
        players.add(code)
    if len(set(clubs.values())) != 2:
        raise ValueError("incomplete fixture")
    return clubs


def _stats(source: _Sources, clubs: dict[str, int], rows: list[Row]) -> dict[str, Row]:
    payload = source.payload("match_stats", rows[0]["kickoff_time"])
    receipt = source.receipt("match_stats")
    if not isinstance(payload, list) or len(payload) != 2 or receipt is None:
        raise ValueError("stats")
    staged = {r["side"]: r for r in source.staged}
    if len(source.staged) != 2 or set(staged) != set(clubs):
        raise ValueError("stage")
    result = {}
    for node in payload:
        side = node["side"].lower()
        st = staged[side]
        stats = node["stats"]
        staged_stats = json.loads(st["stats"], object_pairs_hook=_unique)
        if (
            side in result
            or st["payload_id"] != receipt.payload_id
            or st["known_at"] != receipt.fetched_at
            or uint(node["teamId"], "teamId") != clubs[side]
            or st["sdp_team_id"] != clubs[side]
            or staged_stats != stats
            # Python treats booleans as 0/1. Neither is a measured count.
            or any(
                isinstance(staged_stats.get(k), bool)
                for k in ("goals", "attPenGoal", "attPenMiss", "attPenTarget", "attPenPost")
            )
        ):
            raise ValueError("stage mismatch")
        score = sum(
            _count(r["goals_scored"] if r["team_code"] == clubs[side] else r["own_goals"])
            for r in rows
        )
        if score != _count(stats["goals"]):
            raise ValueError("score")
        result[side] = stats
    return result


def _events(
    source: _Sources, clubs: dict[str, int], rows: list[Row], stats: dict[str, Row]
) -> dict[int, dict[int, int]]:
    body = source.payload("match_events", rows[0]["kickoff_time"])
    regular: Counter[int] = Counter()
    own: Counter[int] = Counter()
    takers: dict[int, dict[int, int]] = {}
    players = {r["code"]: r["team_code"] for r in rows}
    for side, team in clubs.items():
        node = body[side + "Team"]
        if uint(node["id"], "id") != team or not isinstance(node["goals"], list):
            raise ValueError("event team")
        penalties: Counter[int] = Counter()
        for event in node["goals"]:
            if event["period"] in ("Shootout", "PenaltyShootout"):
                continue
            if event["period"] not in ("FirstHalf", "SecondHalf"):
                raise ValueError("event period")
            code = uint(event["playerId"], "playerId")
            kind = event["goalType"]
            if kind == "Own" and players[code] != team:
                own[code] += 1
            elif kind in ("Goal", "Penalty") and players[code] == team:
                regular[code] += 1
                if kind == "Penalty":
                    penalties[code] += 1
            else:
                raise ValueError("event identity")
        if penalties.total() != _count(stats[side]["attPenGoal"]):
            raise ValueError("penalty goals")
        takers[team] = dict(sorted(penalties.items()))
    for r in rows:
        if regular[r["code"]] != r["goals_scored"] or own[r["code"]] != r["own_goals"]:
            raise ValueError("player goals")
    return takers


def _attempts(
    stats: Row, rows: list[Row], team: int
) -> tuple[int | None, int | None, int | None, str]:
    """Only an exact official partition can corroborate sparse miss categories."""
    goals = baseline = None
    try:
        claimed = _count(stats["attPenGoal"])
        if claimed > sum(r["goals_scored"] for r in rows if r["team_code"] == team):
            raise ValueError("penalty goals")
        goals = claimed
        reported = sum(_count(stats[k]) for k in ("attPenTarget", "attPenMiss") if k in stats)
        baseline = goals + reported
        missed = sum(_count(r["penalties_missed"]) for r in rows if r["team_code"] == team)
        post = _count(stats["attPenPost"]) if "attPenPost" in stats else None
    except (KeyError, ValueError):
        return goals, baseline, None, "invalid_attempt_inputs"
    if reported == missed and (post is None or post <= missed):
        return goals, baseline, None, "no_change"
    if post and reported + post == missed:
        return goals, baseline, goals + missed, "verified_post"
    return goals, baseline, None, "unreconciled_misses"


def _fixture(source: _Sources | None, rows: list[Row]) -> dict[int, PenaltyDecision]:
    provenance = (
        PenaltyProvenance(
            source.match_id,
            source.resolved_at,
            source.receipt("match_stats"),
            source.receipt("match_events"),
        )
        if source
        else PenaltyProvenance()
    )

    def unresolved(reason: str) -> dict[int, PenaltyDecision]:
        return {
            r["team_code"]: PenaltyDecision(provenance, reason, reason)
            for r in rows
            if type(r["team_code"]) is int and r["team_code"] > 0
        }

    if not source or not source.corroborated:
        return unresolved("missing_or_uncorroborated_crosswalk")
    try:
        clubs = _clubs(rows)
    except ValueError:
        return unresolved("invalid_history")
    # A wholly archived fixture is supported. Live evidence must cover every player
    # before an overlapping archive row can contribute a goal or a miss.
    if source.live and (
        {code for code, _, _ in source.live} != {row["code"] for row in rows}
        or any(
            kickoff != rows[0]["kickoff_time"] or not has_minutes
            for _, kickoff, has_minutes in source.live
        )
    ):
        return unresolved("incomplete_live_history")
    try:
        stats = _stats(source, clubs, rows)
    except (KeyError, ValueError, TypeError, AttributeError):
        return unresolved("invalid_stats")
    try:
        takers = _events(source, clubs, rows, stats)
        reason = "verified_events"
    except (KeyError, ValueError, TypeError):
        takers = {}
        reason = "invalid_events" if source.raw.get("match_events") else "missing_events"

    decisions = {}
    for side, team in clubs.items():
        goals, baseline, corrected, attempt_reason = _attempts(stats[side], rows, team)
        decisions[team] = PenaltyDecision(
            provenance, reason, attempt_reason, takers.get(team), corrected, goals, baseline
        )
    return decisions


def resolve_v3_penalty_evidence(
    con: duckdb.DuckDBPyConnection, *, season: str, as_of: datetime, player_history: pl.DataFrame
) -> dict[SideKey, PenaltyDecision]:
    """The caller supplies complete, cutoff-known player history from load_player_history."""
    cutoff = aware(as_of)
    fixtures: dict[int, list[Row]] = defaultdict(list)
    for row in player_history.filter(pl.col("season") == season).iter_rows(named=True):
        if aware(row["kickoff_time"]) < cutoff:
            fixtures[uint(row["fixture"], "fixture")].append(row)
    if not fixtures:
        return {}
    sources = _load(con, season, cutoff, list(fixtures))
    return {
        (season, fixture, team): decision
        for fixture, rows in sorted(fixtures.items())
        for team, decision in sorted(_fixture(sources.get(fixture), rows).items())
    }
