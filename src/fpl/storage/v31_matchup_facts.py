"""Read-only V3.1 matchup history from finalized live fixtures and their exact SDP receipts."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import duckdb

from fpl.ingest.pl_sdp import parse_team_stats
from fpl.storage.sdp_runtime import SdpStateRow, _nonneg_int, load_sdp_state
from fpl.transform.competitive_participation import aware


@dataclass(frozen=True, slots=True)
class MatchSide:
    season: str
    fixture: int
    kickoff: datetime
    team_code: int
    opponent_code: int
    was_home: bool
    xg: float
    possession: float
    box_touches: int
    shots_on_target: int
    fastbreak_shots: int | None
    payload_sha256: str


def _fastbreak(stats: dict[str, Any]) -> int | None:
    """Keep the optional provider count. Never substitute its alias or impute a zero."""
    count = _nonneg_int(stats, "shotFastbreak")
    shots = _nonneg_int(stats, "totalScoringAtt")
    if count is None or shots is None or count > shots:
        return None
    if "attFastbreak" in stats and _nonneg_int(stats, "attFastbreak") != count:
        return None
    return count


def _side(row: SdpStateRow, fastbreak: int | None) -> MatchSide:
    def measured(key: str) -> float:
        value = row.metrics.get(key)
        if value is None:
            raise ValueError(f"incomplete fixture {row.fixture}: missing {key}")
        return value

    return MatchSide(
        row.season,
        row.fixture,
        row.kickoff,
        row.team_code,
        row.opponent_team_code,
        row.was_home,
        measured("expectedGoals"),
        measured("possessionPercentage"),
        int(measured("touchesInOppBox")),
        int(measured("ontargetScoringAtt")),
        fastbreak,
        row.provenance["payload_sha256"],
    )


def load_matchup_facts(
    con: duckdb.DuckDBPyConnection, *, season: str, cutoff: datetime
) -> tuple[MatchSide, ...]:
    """Require two verified sides for every final fixture, or abstain for this cutoff.

    The shared SDP reader handles core health, revisions and identity. Its expected set
    also includes provisionals, so derive this experiment's final-only roster independently.
    """
    cutoff = aware(cutoff)
    state = load_sdp_state(con, season=season, cutoff=cutoff)
    if state.global_failure:
        raise ValueError(f"incomplete SDP history: {state.global_failure}")
    official = con.execute(
        """
        WITH latest AS (
            SELECT * FROM stg_live_fixture_version WHERE season=? AND known_at<=?
            QUALIFY row_number() OVER (
                PARTITION BY season,fixture ORDER BY known_at DESC,capture_id DESC
            )=1
        )
        SELECT f.fixture,f.kickoff_time,h.team_code,a.team_code,f.team_h_score,f.team_a_score
        FROM latest f
        LEFT JOIN stg_live_team_version h ON h.season=f.season AND h.capture_id=f.capture_id
            AND h.team_id=f.team_h AND h.known_at<=?
        LEFT JOIN stg_live_team_version a ON a.season=f.season AND a.capture_id=f.capture_id
            AND a.team_id=f.team_a AND a.known_at<=?
        WHERE f.finished IS TRUE AND (f.kickoff_time<? OR f.kickoff_time IS NULL)
        """,
        [season, cutoff, cutoff, cutoff, cutoff],
    ).pl()
    rows = [row for row in state.rows if row.season == season]
    sides = {(r.fixture, r.was_home): r for r in rows}
    if len(sides) != len(rows):
        raise ValueError("duplicate SDP fixture side")

    # Fetch only the exact same stats bodies, never a separate latest-by-field revision.
    raw = con.execute(
        """
        SELECT payload_id,sdp_match_id,payload::VARCHAR
        FROM raw_pl_sdp_payload
        WHERE provider='pl_sdp' AND endpoint='match_stats' AND season=? AND fetched_at<=?
          AND payload_id IN (SELECT unnest(?))
        """,
        [season, cutoff, [r.provenance["payload_id"] for r in rows if r.was_home]],
    ).fetchall()
    receipts = {identifier: (match_id, body) for identifier, match_id, body in raw}
    out = []
    for fixture, kickoff, h, a, hg, ag in official.iter_rows():
        home, away = sides.get((fixture, True)), sides.get((fixture, False))
        if (
            home is None
            or away is None
            or h == a
            or None in (kickoff, h, a, hg, ag)
            or min(hg, ag) < 0
            or (home.team_code, home.opponent_team_code) != (h, a)
            or (away.team_code, away.opponent_team_code) != (a, h)
            or home.kickoff != kickoff
            or away.kickoff != kickoff
            or datetime.fromisoformat(home.provenance["fetched_at"]) <= kickoff
            or home.provenance["payload_id"] != away.provenance["payload_id"]
        ):
            raise ValueError(f"incomplete or conflicting fixture {season}/{fixture}")
        receipt = receipts.get(home.provenance["payload_id"])
        if (
            receipt is None
            or receipt[0] != home.provenance["provider_match_id"]
            or hashlib.sha256(receipt[1].encode()).hexdigest() != home.provenance["payload_sha256"]
        ):
            raise ValueError(f"inconsistent stats receipt for {season}/{fixture}")
        for side in parse_team_stats(json.loads(receipt[1]), match_id=receipt[0]):
            row = home if side.side == "home" else away
            out.append(_side(row, _fastbreak(dict(side.stats))))
    return tuple(sorted(out, key=lambda r: (r.kickoff, r.fixture, r.team_code)))
