"""Synthetic versions only. Fixture 98 preserves the two audited away scorers."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import duckdb
import polars as pl
import pytest

from fpl.storage.db import apply_schema
from fpl.storage.v3_penalty_evidence import PenaltyDecision, SideKey, resolve_v3_penalty_evidence

AT = datetime(2026, 11, 10, tzinfo=UTC)
BEFORE = AT - timedelta(hours=2)
LATER = AT + timedelta(microseconds=1)
SEASON = "2026-27"
KEY = (SEASON, 98, 7)
JACKSON, MCGINN = 517052, 122806


def goal(code: int, kind: str = "Goal", period: str = "FirstHalf") -> dict[str, str]:
    return {"playerId": str(code), "goalType": kind, "period": period}


def raw(
    con: duckdb.DuckDBPyConnection, pid: str, endpoint: str, body: object, at: datetime = AT
) -> None:
    data = json.dumps(body)
    con.execute(
        """INSERT INTO raw_pl_sdp_payload VALUES
        (?, 'pl_sdp', ?, '/', '{}', ?,2645292,?,200,?,?,?)""",
        [pid, endpoint, SEASON, at, data, hashlib.sha256(data.encode()).hexdigest(), len(data)],
    )


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    db = duckdb.connect()
    apply_schema(db)
    db.execute(
        """INSERT INTO stg_pl_sdp_fixture_crosswalk VALUES
    (?,98,2645292,'identity_fallback',NULL,true,true,true,?)""",
        [SEASON, BEFORE],
    )
    return db


def case(
    con: duckdb.DuckDBPyConnection,
    *,
    extra: dict[str, Any] | None = None,
    misses: int | None = 0,
    events: bool = True,
    mult: bool = False,
) -> pl.DataFrame:
    # Opponent own goal benefits home. Extra goals test repeated scorers.
    home = {"goals": 2.0, "attPenGoal": 0.0}
    away = {"goals": 3.0, "attPenGoal": 2 if mult else 1, **(extra or {})}
    stats = []
    for side, team, values in (("Home", 1, home), ("Away", 7, away)):
        stats.append({"side": side, "teamId": str(team), "stats": values})
        con.execute(
            """INSERT INTO stg_pl_sdp_team_match_stats
            (sdp_match_id,side,payload_id,known_at,sdp_team_id,stats_json,metric_count,mapped_count)
            VALUES (2645292,?,'s',?,?,?,0,0)""",
            [side.lower(), BEFORE, team, json.dumps(values)],
        )
    raw(con, "s", "match_stats", stats, BEFORE)
    if events:
        raw(
            con,
            "e",
            "match_events",
            {
                "homeTeam": {"id": "1", "goals": [goal(8), goal(9, "Own")]},
                "awayTeam": {
                    "id": "7",
                    "goals": [
                        goal(JACKSON),
                        goal(MCGINN, "Penalty", "SecondHalf"),
                        goal(JACKSON, "Penalty" if mult else "Goal"),
                        goal(8, "Penalty", "PenaltyShootout"),
                    ],
                },
            },
        )
    return pl.DataFrame(
        {
            "season": [SEASON] * 4,
            "fixture": [98] * 4,
            "kickoff_time": [BEFORE - timedelta(days=1)] * 4,
            "was_home": [True, False, False, False],
            "team_code": [1, 7, 7, 7],
            "code": [8, 9, JACKSON, MCGINN],
            "goals_scored": [1, 0, 2, 1],
            "own_goals": [0, 1, 0, 0],
            "penalties_missed": [0, 0, 0, misses],
        }
    )


def resolve(
    con: duckdb.DuckDBPyConnection, history: pl.DataFrame, at: datetime = AT
) -> dict[SideKey, PenaltyDecision]:
    return resolve_v3_penalty_evidence(con, season=SEASON, as_of=at, player_history=history)


def test_witness_and_cutoff(con: duckdb.DuckDBPyConnection) -> None:
    history = case(con)
    result = resolve(con, history)
    assert result[KEY].verified_penalty_goals == {MCGINN: 1}
    receipt = result[KEY].provenance.events
    assert receipt is not None and receipt.payload_id == "e" and receipt.fetched_at == AT
    assert result[SEASON, 98, 1].verified_penalty_goals == {}
    before = resolve(con, history, BEFORE)
    assert before[KEY].verified_penalty_goals is None
    assert before[KEY].taker_reason == "missing_events"
    raw(con, "future", "match_events", {}, LATER)
    assert resolve(con, history) == result
    con.execute("DELETE FROM raw_pl_sdp_payload WHERE fetched_at>?", [BEFORE])
    assert resolve(con, history, BEFORE) == before


def test_two_takers(con: duckdb.DuckDBPyConnection) -> None:
    assert resolve(con, case(con, mult=True))[KEY].verified_penalty_goals == {MCGINN: 1, JACKSON: 1}


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE stg_pl_sdp_fixture_crosswalk SET resolved_at='2027-01-01'",
        "UPDATE stg_pl_sdp_fixture_crosswalk SET corroborated_teams=NULL",
        "UPDATE raw_pl_sdp_payload SET sha256='bad' WHERE payload_id='s'",
        "UPDATE raw_pl_sdp_payload SET season='2025-26'",
        "UPDATE stg_pl_sdp_team_match_stats SET known_at='2027-01-01' WHERE side='away'",
        "UPDATE stg_pl_sdp_team_match_stats SET sdp_team_id=7 WHERE side='home'",
        """UPDATE stg_pl_sdp_team_match_stats SET stats_json='{"goals":2,"attPenGoal":2}'""",
        "UPDATE stg_pl_sdp_team_match_stats SET payload_id='other' WHERE side='away'",
    ],
)
def test_bad_sources(con: duckdb.DuckDBPyConnection, change: str) -> None:
    history = case(con, extra={"attPenPost": 1}, misses=1)
    con.execute(change)
    decision = resolve(con, history)[KEY]
    assert decision.verified_penalty_goals is None
    assert decision.corrected_attempts is None


@pytest.mark.parametrize("problem", ["digest", "tie", "latest", "team", "scorer", "period", "own"])
def test_events_fail_closed(con: duckdb.DuckDBPyConnection, problem: str) -> None:
    history = case(con)
    if problem == "digest":
        con.execute("UPDATE raw_pl_sdp_payload SET sha256='bad' WHERE payload_id='e'")
    else:
        sql = "SELECT payload FROM raw_pl_sdp_payload WHERE payload_id='e'"
        event = json.loads(con.execute(sql).fetchall()[0][0])
        if problem == "team":
            event["homeTeam"]["id"] = "7"
        elif problem == "scorer":
            event["awayTeam"]["goals"][1]["playerId"] = "8"
        elif problem == "own":
            event["homeTeam"]["goals"][1]["playerId"] = "8"
        elif problem == "period":
            event["awayTeam"]["goals"][1]["period"] = "Other"
        else:
            event = {}
        raw(con, "revision", "match_events", event, AT if problem == "tie" else LATER)
    assert resolve(con, history, LATER)[KEY].verified_penalty_goals is None


@pytest.mark.parametrize(
    "column", ["code", "was_home", "goals_scored", "team_code", "own_goals", "dup"]
)
def test_history_conflict(con: duckdb.DuckDBPyConnection, column: str) -> None:
    history = case(con)
    bad = (
        pl.concat([history, history.tail(1)])
        if column == "dup"
        else history.with_columns(pl.lit(None).alias(column))
    )
    result = resolve(con, bad)
    assert all(d.verified_penalty_goals is None for d in result.values())
    assert result or column == "team_code"


@pytest.mark.parametrize(
    ("extra", "misses", "corrected"),
    [
        ({"attPenPost": 1}, 1, 2),
        ({"attPenPost": 2}, 2, 3),
        ({"attPenTarget": 1, "attPenPost": 1}, 2, 3),
        ({"attPenTarget": 1, "attPenPost": 1}, 1, None),
        ({"attPenPost": 1}, 2, None),
        ({"attPenMiss": 1}, 1, None),
        ({"attPenPost": 1, "attPenTarget": None}, 1, None),
        ({"attPenPost": 1, "attPenGoal": None}, 1, None),
        ({"attPenPost": 1}, None, None),
        ({"attPenPost": 1.5}, 1, None),
        ({"penaltyWon": 2}, 2, None),
    ],
)
def test_attempts_independent_of_events(
    con: duckdb.DuckDBPyConnection, extra: dict[str, Any], misses: int | None, corrected: int | None
) -> None:
    decision = resolve(con, case(con, extra=extra, misses=misses, events=False))[KEY]
    assert decision.verified_penalty_goals is None
    assert decision.corrected_attempts == corrected
    if corrected:
        assert decision.baseline_attempts == 1 + extra.get("attPenTarget", 0)
        assert decision.baseline_goals == 1


def test_scope(con: duckdb.DuckDBPyConnection) -> None:
    history = case(con)
    assert resolve(con, history.with_columns(pl.lit(AT).alias("kickoff_time"))) == {}
    other = history.with_columns(pl.lit("2025-26").alias("season"))
    assert resolve(con, pl.concat([history, other])) == resolve(con, history)
    with pytest.raises(ValueError, match="aware"):
        resolve(con, history, AT.replace(tzinfo=None))


def test_stale_stats(con: duckdb.DuckDBPyConnection) -> None:
    history = case(con, extra={"attPenPost": 1}, misses=1)
    raw(con, "replacement", "match_stats", {}, LATER)
    assert resolve(con, history)[KEY].corrected_attempts == 2
    decision = resolve(con, history, LATER)[KEY]
    assert decision.corrected_attempts is None
    assert decision.taker_reason == "invalid_stats"


@pytest.mark.parametrize("goals", [[1, 0, 3, 0], [1, 1, 1, 1]])
def test_conflicting_player_goals(con: duckdb.DuckDBPyConnection, goals: list[int]) -> None:
    history = case(con).with_columns(pl.Series("goals_scored", goals))
    assert resolve(con, history)[KEY].taker_reason == "invalid_events"


def test_post_contradicts_no_official_misses(con: duckdb.DuckDBPyConnection) -> None:
    decision = resolve(con, case(con, extra={"attPenPost": 1}))[KEY]
    assert decision.attempt_reason == "unreconciled_misses"
    assert decision.corrected_attempts is None


def test_no_double_count_for_saved_post(con: duckdb.DuckDBPyConnection) -> None:
    history = case(con, extra={"attPenTarget": 1, "attPenPost": 1}, misses=1)
    assert resolve(con, history)[KEY].attempt_reason == "no_change"


def test_witness_with_unknown_attempts(con: duckdb.DuckDBPyConnection) -> None:
    decision = resolve(con, case(con, extra={"attPenTarget": None}))[KEY]
    assert decision.verified_penalty_goals == {MCGINN: 1}
    assert decision.baseline_goals == 1
    assert decision.baseline_attempts is None
    assert decision.corrected_attempts is None
    assert decision.attempt_reason == "invalid_attempt_inputs"


@pytest.mark.parametrize("staged", [True, 1.0])
def test_staged_count_type(con: duckdb.DuckDBPyConnection, staged: bool | float) -> None:
    history = case(con, extra={"attPenPost": 1}, misses=1)
    con.execute(
        "UPDATE stg_pl_sdp_team_match_stats SET stats_json=? WHERE side='away'",
        [json.dumps({"goals": 3, "attPenGoal": staged, "attPenPost": 1})],
    )
    decision = resolve(con, history)[KEY]
    if isinstance(staged, bool):
        assert decision.taker_reason == "invalid_stats"
        assert decision.verified_penalty_goals is None
        assert decision.corrected_attempts is None
    else:
        assert decision.verified_penalty_goals == {MCGINN: 1}
        assert decision.corrected_attempts == 2


@pytest.mark.parametrize("endpoint", ["match_stats", "match_events"])
def test_receipt_predates_kickoff(con: duckdb.DuckDBPyConnection, endpoint: str) -> None:
    history = case(con, extra={"attPenPost": 1}, misses=1)
    early = history["kickoff_time"][0] - timedelta(microseconds=1)
    con.execute("UPDATE raw_pl_sdp_payload SET fetched_at=? WHERE endpoint=?", [early, endpoint])
    if endpoint == "match_stats":
        con.execute("UPDATE stg_pl_sdp_team_match_stats SET known_at=?", [early])
    decision = resolve(con, history)[KEY]
    assert decision.verified_penalty_goals is None
    assert decision.corrected_attempts == (2 if endpoint == "match_events" else None)


def add_live_teammates(con: duckdb.DuckDBPyConnection, history: pl.DataFrame) -> None:
    # The tests vary code 9's revisions. Every other player has a complete live row.
    con.register("players", history)
    con.execute(
        """INSERT INTO mart_fact_player_fixture_live
            (season,gw,fixture,kickoff_time,code,position,team_id,opponent_team_id,was_home,
             minutes,goals_scored,own_goals,penalties_missed,known_at,capture_id)
        SELECT season,10,fixture,kickoff_time,code,'MID',if(was_home,1,2),if(was_home,2,1),
               was_home,90,goals_scored,own_goals,penalties_missed,?,'original'
        FROM players WHERE code<>9""",
        [BEFORE],
    )


def test_late_null_minutes(con: duckdb.DuckDBPyConnection) -> None:
    history = case(con, extra={"attPenPost": 1}, misses=1)
    add_live_teammates(con, history)
    sql = """INSERT INTO mart_fact_player_fixture_live
            (season,gw,fixture,kickoff_time,code,position,team_id,opponent_team_id,was_home,
             minutes,known_at,capture_id)
        VALUES (?,10,98,?,9,'DEF',2,1,false,?,?,?)"""
    for capture, at, minutes in (("a", BEFORE, None), ("b", AT, 90), ("c", LATER, None)):
        con.execute(sql, [SEASON, history["kickoff_time"][0], minutes, at, capture])
    assert resolve(con, history)[KEY].corrected_attempts == 2
    late = resolve(con, history, LATER)[KEY]
    assert late.taker_reason == late.attempt_reason == "incomplete_live_history"
    assert late.corrected_attempts is None
    assert late.verified_penalty_goals is None


@pytest.mark.parametrize("conflict", ["past", "cutoff", "future", "null", "unknown_player"])
def test_live_history_conflict(con: duckdb.DuckDBPyConnection, conflict: str) -> None:
    history = case(con, extra={"attPenPost": 1}, misses=1)
    kickoff = history["kickoff_time"][0]
    if conflict == "null":
        con.execute("ALTER TABLE mart_fact_player_fixture_live ALTER kickoff_time DROP NOT NULL")
    add_live_teammates(con, history)
    sql = """INSERT INTO mart_fact_player_fixture_live
            (season,gw,fixture,kickoff_time,code,position,team_id,opponent_team_id,was_home,
             minutes,known_at,capture_id)
        VALUES (?,10,98,?,?,'DEF',2,1,false,90,?,?)"""
    con.execute(sql, [SEASON, kickoff, 9, BEFORE, "original"])
    revised = {
        "past": BEFORE,
        "cutoff": LATER,
        "future": LATER + timedelta(hours=1),
        "null": None,
        "unknown_player": kickoff,
    }[conflict]
    code = 100 if conflict == "unknown_player" else 9
    con.execute(sql, [SEASON, revised, code, LATER, "revision"])
    earlier = resolve(con, history)
    assert earlier[KEY].verified_penalty_goals == {MCGINN: 1}
    assert earlier[KEY].corrected_attempts == 2
    late = resolve(con, history, LATER)
    assert set(late) == {KEY, (SEASON, 98, 1)}
    for decision in late.values():
        assert decision.taker_reason == decision.attempt_reason == "incomplete_live_history"
        assert decision.verified_penalty_goals is None
        assert decision.corrected_attempts is None
    con.execute("DELETE FROM mart_fact_player_fixture_live WHERE known_at>?", [AT])
    assert resolve(con, history) == earlier


@pytest.mark.parametrize(("claimed", "own_goal"), [(99, False), (3, True)])
def test_impossible_penalty_goals(
    con: duckdb.DuckDBPyConnection, claimed: int, own_goal: bool
) -> None:
    history = case(con, extra={"attPenGoal": claimed}, events=False)
    if own_goal:
        # The away score stays at three, but one came from the home defender.
        history = history.with_columns(
            pl.Series("goals_scored", [1, 0, 1, 1]),
            pl.Series("own_goals", [1, 1, 0, 0]),
        )
    result = resolve(con, history)
    assert result[SEASON, 98, 1].baseline_goals == 0
    away = result[KEY]
    assert away.attempt_reason == "invalid_attempt_inputs"
    assert away.baseline_goals is None
    assert away.baseline_attempts is None
    assert away.corrected_attempts is None
