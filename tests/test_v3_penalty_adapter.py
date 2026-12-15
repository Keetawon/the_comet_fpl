"""Synthetic SDP revisions and intercepted engine inputs. No fitting."""

from datetime import datetime, timedelta
from unittest.mock import patch

import duckdb
import polars as pl
import pytest

from fpl.config import config_dir
from fpl.models.football_engine_v3 import FootballEngineV3, HistoricalMatchSide
from fpl.models.player_engine_v3 import PlayerEngineV3
from fpl.models.v3_production_adapter import (
    V3PreparedRuntime,
    build_v3_runtime,
    load_v3_engine_config,
)
from fpl.storage.db import apply_schema
from tests.test_v3_penalty_evidence import AT, BEFORE, JACKSON, KEY, MCGINN, SEASON, case


@pytest.fixture
def db() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    apply_schema(con)
    for field in ("expected_goals", "shots_on_target", "touches_in_opposition_box", "red_cards"):
        con.execute(f"ALTER TABLE stg_pl_sdp_team_match_stats ADD COLUMN {field} DOUBLE")
    con.execute("""CREATE TABLE sdp_competitive_match_version(
        provider_match_id INTEGER, kickoff_time TIMESTAMPTZ, known_at TIMESTAMPTZ,
        record_json VARCHAR)""")
    con.execute("""CREATE TABLE raw_players(
        season VARCHAR, code INTEGER, penalties_order INTEGER,
        corners_and_indirect_freekicks_order INTEGER, direct_freekicks_order INTEGER)""")
    con.execute(
        """INSERT INTO stg_pl_sdp_fixture_crosswalk VALUES
        (?,98,2645292,'identity_fallback',NULL,true,true,true,?)""",
        [SEASON, BEFORE],
    )
    con.execute(
        """INSERT INTO mart_dim_team VALUES
        (?,1,1,'Home','H',NULL),(?,2,7,'Away','A',NULL)""",
        [SEASON, SEASON],
    )
    con.execute(
        """INSERT INTO mart_fact_team_match
        (season,gw,fixture,kickoff_time,team_id,opponent_team_id,was_home,goals_for,goals_against)
        VALUES (?,10,98,?,1,2,true,2,3),(?,10,98,?,2,1,false,3,2)""",
        [SEASON, BEFORE - timedelta(days=1)] * 2,
    )
    con.execute("""INSERT INTO stg_pl_sdp_team_match_metric VALUES
        (2645292,'away','s','attPenGoal',NULL,1,NULL),
        (2645292,'home','s','attPenGoal',NULL,0,NULL)""")
    return con


def history(db: duckdb.DuckDBPyConnection) -> pl.DataFrame:
    # Put the synthetic post on a third player so both audited npxGs remain exact.
    frame = case(db, extra={"attPenPost": 1})
    zeros = [
        "assists",
        "clean_sheets",
        "goals_conceded",
        "saves",
        "penalties_saved",
        "yellow_cards",
        "red_cards",
        "bps",
        "bonus",
        "expected_assists",
        "creativity",
        "influence",
        "clearances_blocks_interceptions",
        "tackles",
        "recoveries",
        "value",
    ]
    return frame.with_columns(
        pl.Series("penalties_missed", [0, 1, 0, 0]),
        pl.Series("expected_goals", [1.0, 0.9, 1.30, 0.79]),
        pl.Series("threat", [0, 0, 40, 17]),
        pl.Series("opponent_team_id", [2, 1, 1, 1]),
        gw=10,
        position=pl.lit("MID"),
        minutes=90,
        starts=1,
        **dict.fromkeys(zeros, 0),
    )


def run(
    db: duckdb.DuckDBPyConnection, frame: pl.DataFrame, policy: str | None = None, at: datetime = AT
) -> tuple[V3PreparedRuntime, dict[int, HistoricalMatchSide]]:
    config, sha = load_v3_engine_config(config_dir())
    with (
        patch.object(FootballEngineV3, "fit") as football,
        patch.object(PlayerEngineV3, "fit") as players,
    ):
        runtime = build_v3_runtime(
            db,
            repo=config_dir().parent,
            config=config,
            config_sha256=sha,
            as_of=at,
            season=SEASON,
            player_history=frame,
            bootstrap_data={},
            team_map={},
            **({} if policy is None else {"v31_penalty_policy": policy}),
        )
        assert len(players.call_args.args[0]) == sum(map(len, runtime.player_obs_by_code.values()))
        return runtime, {s.team_code: s for s in football.call_args.args[0]}


@pytest.mark.parametrize("policy", ["off", "posts", "takers", "both"])
def test_switches(db: duckdb.DuckDBPyConnection, policy: str) -> None:
    runtime, sides = run(db, history(db), policy)
    takers = policy in ("takers", "both")
    posts = policy in ("posts", "both")
    obs = runtime.player_obs_by_code
    assert obs[JACKSON][0].npxg == pytest.approx(1.3 if takers else 0.515)
    assert obs[MCGINN][0].npxg == pytest.approx(0.005 if takers else 0.79)
    assert obs[9][0].pen_attempts == obs[9][0].penalties_missed == 1
    assert sides[7].pen_attempts == sides[1].opp_pen_attempts == (2 if posts else 1)
    audit = runtime.v31_penalty_audit
    if policy == "off":
        assert audit is None
    else:
        assert audit and audit.version == 1 and audit.policy == policy
        result = audit.sides[KEY]
        assert result.takers_applied == takers and result.posts_applied == posts
        assert result.evidence.provenance.events is not None


def test_default_and_empty(db: duckdb.DuckDBPyConnection) -> None:
    frame = history(db)
    db.execute("DROP TABLE raw_pl_sdp_payload")
    runtime, sides = run(db, frame)
    assert runtime.player_obs_by_code[JACKSON][0].est_pen_goals == 1
    assert sides[7].pen_attempts == 1
    assert runtime.v31_penalty_audit is None
    empty, _ = run(db, frame.clear(), "both")
    assert empty.v31_penalty_audit and empty.v31_penalty_audit.sides == {}


@pytest.mark.parametrize(
    ("field", "value", "takers"),
    [
        ("attPenGoal", None, False),
        ("attPenGoal", 1.1, False),
        ("attPenMiss", None, True),
        ("attPenTarget", 1, True),
    ],
)
def test_baseline(
    db: duckdb.DuckDBPyConnection, field: str, value: float | None, takers: bool
) -> None:
    frame = history(db)
    db.execute(
        """INSERT OR REPLACE INTO stg_pl_sdp_team_match_metric VALUES
        (2645292,'away','s',?,NULL,?,NULL)""",
        [field, value],
    )
    runtime, sides = run(db, frame, "both")
    assert runtime.v31_penalty_audit
    result = runtime.v31_penalty_audit.sides[KEY]
    assert result.takers_applied == takers and not result.posts_applied
    assert result.post_reason == "baseline_mismatch"
    default, default_sides = run(db, frame)
    assert sides == default_sides
    if takers:
        assert runtime.player_obs_by_code[MCGINN][0].est_pen_goals == 1
    else:
        assert runtime.player_obs_by_code == default.player_obs_by_code


def test_cutoffs_and_seasons(db: duckdb.DuckDBPyConnection) -> None:
    frame = history(db)
    runtime, _ = run(db, frame, "both", AT - timedelta(microseconds=1))
    assert runtime.v31_penalty_audit
    assert runtime.v31_penalty_audit.sides[KEY].taker_reason == "missing_events"
    assert runtime.player_obs_by_code[JACKSON][0].est_pen_goals == 1
    other = frame.with_columns(season=pl.lit("2025-26"))
    future = frame.with_columns(kickoff_time=pl.lit(AT), fixture=pl.lit(99, dtype=pl.Int64))
    runtime, _ = run(db, pl.concat([frame, other, future]), "both")
    assert runtime.v31_penalty_audit and set(runtime.v31_penalty_audit.sides) == {
        KEY,
        (SEASON, 98, 1),
    }
    assert [o.est_pen_goals for o in runtime.player_obs_by_code[MCGINN]] == [1, 0]


def test_invalid(db: duckdb.DuckDBPyConnection) -> None:
    frame = history(db)
    with pytest.raises(ValueError, match="policy"):
        run(db, frame, "bad")
    with pytest.raises(ValueError, match="aware"):
        run(db, frame, "both", AT.replace(tzinfo=None))


def test_unsupported_taker_preserves_allocation(db: duckdb.DuckDBPyConnection) -> None:
    frame = history(db).with_columns(
        position=pl.when(pl.col("code") == MCGINN).then(pl.lit("UNK")).otherwise(pl.col("position"))
    )
    runtime, sides = run(db, frame, "both")
    assert runtime.v31_penalty_audit
    result = runtime.v31_penalty_audit.sides[KEY]
    assert not result.takers_applied and result.taker_reason == "ineligible_taker"
    assert MCGINN not in runtime.player_obs_by_code
    assert runtime.player_obs_by_code[JACKSON][0].est_pen_goals == 1
    assert result.posts_applied and sides[7].pen_attempts == 2


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE mart_dim_team SET team_code=2 WHERE team_id=1",
        "UPDATE mart_fact_team_match SET was_home=NOT was_home",
        "UPDATE mart_fact_team_match SET kickoff_time=kickoff_time+INTERVAL 1 SECOND",
        "UPDATE mart_fact_team_match SET goals_against=4 WHERE was_home",
        "DELETE FROM mart_fact_team_match WHERE was_home",
    ],
)
def test_post_requires_reciprocal_match(db: duckdb.DuckDBPyConnection, mutation: str) -> None:
    frame = history(db)
    db.execute(mutation)
    _, default_sides = run(db, frame)
    runtime, sides = run(db, frame, "both")
    assert runtime.v31_penalty_audit
    result = runtime.v31_penalty_audit.sides[KEY]
    assert result.takers_applied
    assert not result.posts_applied and result.post_reason == "team_match_mismatch"
    assert sides == default_sides
