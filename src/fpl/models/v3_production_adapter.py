"""Production Point-in-Time Adapter for Comet V3 Full Engine (FootballEngineV3 + PlayerEngineV3)."""

from __future__ import annotations

import bisect
import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict, TypeGuard

import duckdb
import polars as pl
from pydantic import BaseModel, ConfigDict, Field

from fpl.artifacts.v3_score_evidence import ScoreEvidence
from fpl.football_configuration import INCUMBENT_TEAM_ENGINE
from fpl.models.football_engine_v3 import (
    FootballEngineV3,
    HistoricalMatchSide,
    MatchPredictionV3,
    V3Hyperparameters,
    match_prediction_from_incumbent_pmfs,
)
from fpl.models.player_engine_v3 import (
    AttackDraw,
    GKBpsResidual,
    MinuteEvidence,
    PlayerEngineV3,
    PlayerHistoryObs,
    PlayerPredictionV3,
    PlayerV3Hyperparameters,
    ReturnRole,
    RosterPlayerTarget,
    ScoringObserver,
)
from fpl.storage.v3_penalty_evidence import PenaltyDecision, SideKey, resolve_v3_penalty_evidence

V3_PRODUCTION_CONFIG = "v3_engine_production_v2.json"
_V3_REPLAY_CONFIGS = ("v3_engine_production.json", V3_PRODUCTION_CONFIG)

SEASON_ORDER: tuple[str, ...] = (
    "2021-22",
    "2022-23",
    "2023-24",
    "2024-25",
    "2025-26",
    "2026-27",
    "2027-28",
)


def _season_idx(season: str) -> int:
    try:
        return SEASON_ORDER.index(season)
    except ValueError:
        return len(SEASON_ORDER)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class V3FootballParamsConfig(_StrictModel):
    half_life_days: float = Field(gt=0)
    summer_retention: float = Field(gt=0, le=1)
    prior_matches: float = Field(gt=0)
    promoted_prior_matches: float = Field(gt=0)
    xg_blend_weight: float = Field(ge=0, le=1)
    box_sot_blend_weight: float = Field(ge=0, le=1)
    red_card_match_weight: float = Field(gt=0, le=1)
    pen_box_exponent: float = Field(ge=0, le=2)
    missing_att_coef: float = Field(ge=0, le=2)
    missing_def_coef: float = Field(ge=0, le=2)
    short_rest_penalty: float = Field(ge=0, le=1)
    nb_dispersion_r: float = Field(gt=0)
    dc_rho: float = Field(ge=-0.5, le=0.5)


class V3PlayerParamsConfig(_StrictModel):
    min_half_life_matches: float = Field(gt=0)
    prior_start_weight: float = Field(gt=0)
    long_half_life_days: float = Field(gt=0)
    short_half_life_days: float = Field(gt=0)
    summer_skill_retention: float = Field(gt=0, le=1)
    prior_90s_long: float = Field(gt=0)
    prior_90s_short: float = Field(gt=0)
    primary_pen_share: float = Field(gt=0, le=1)
    open_play_assist_prob: float = Field(ge=0, le=1)
    pen_assist_prob: float = Field(ge=0, le=1)
    dc_cbi_pressure_exp: float = Field(ge=0, le=1)
    dc_tkl_pressure_exp: float = Field(ge=0, le=1)
    dc_nb_r: float = Field(gt=0)
    gk_saves_pressure_exp: float = Field(ge=0, le=1)
    bps_sigma: float = Field(gt=0)
    gk_bps_residual: GKBpsResidual = "legacy_v1"


class V3EngineProductionConfig(_StrictModel):
    name: str
    version: int
    enabled: bool
    adopted_at: datetime
    owner_adoption: str
    scientific_status: str
    historical_competitive_kickoffs_file: str
    historical_competitive_kickoffs_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    football_hyperparameters: V3FootballParamsConfig
    player_hyperparameters: V3PlayerParamsConfig


def load_v3_engine_config(
    config_directory: Path, *, expected_sha256: str | None = None
) -> tuple[V3EngineProductionConfig, str]:
    """Load the production config or resolve a retained artifact's exact config bytes."""
    if expected_sha256 is None:
        body = (config_directory / V3_PRODUCTION_CONFIG).read_bytes()
        return V3EngineProductionConfig.model_validate_json(body), hashlib.sha256(body).hexdigest()

    for filename in _V3_REPLAY_CONFIGS:
        path = config_directory / filename
        if path.is_file():
            body = path.read_bytes()
            if hashlib.sha256(body).hexdigest() == expected_sha256:
                return V3EngineProductionConfig.model_validate_json(body), expected_sha256
    raise ValueError("unknown V3 engine config SHA-256")


@dataclass(frozen=True, slots=True)
class V31PenaltyResult:
    evidence: PenaltyDecision
    takers_applied: bool
    posts_applied: bool
    taker_reason: str
    post_reason: str


@dataclass(frozen=True, slots=True)
class V31PenaltyAudit:
    policy: str
    sides: dict[SideKey, V31PenaltyResult]
    version: int = 1


@dataclass(frozen=True, slots=True)
class V3PreparedRuntime:
    config: V3EngineProductionConfig
    config_sha256: str
    football_engine: FootballEngineV3
    player_engine: PlayerEngineV3
    promoted_codes: frozenset[int]
    comp_kickoffs_by_club: dict[int, list[float]]
    comp_player_rows: dict[int, list[tuple[float, bool, int]]]
    prior_setpieces: dict[int, tuple[int | None, int | None, int | None]]
    live_setpieces: dict[int, tuple[int | None, int | None, int | None]]
    player_obs_by_code: dict[int, list[PlayerHistoryObs]]
    v31_penalty_audit: V31PenaltyAudit | None = None


def _penalty_result(
    policy: str,
    evidence: PenaltyDecision,
    baseline: tuple[float | None, float | None] | None,
) -> V31PenaltyResult:
    goals, attempts = baseline or (None, None)
    goal_match = goals is not None and goals == evidence.baseline_goals
    attempt_match = goal_match and attempts is not None and attempts == evidence.baseline_attempts
    taker_reason = evidence.taker_reason
    post_reason = evidence.attempt_reason
    takers = evidence.verified_penalty_goals is not None
    posts = evidence.corrected_attempts is not None
    if policy == "posts":
        taker_reason = "disabled"
    elif takers and not goal_match:
        taker_reason = "baseline_mismatch"
    if policy == "takers":
        post_reason = "disabled"
    elif posts and not attempt_match:
        post_reason = "baseline_mismatch"
    return V31PenaltyResult(
        evidence,
        policy != "posts" and takers and goal_match,
        policy != "takers" and posts and attempt_match,
        taker_reason,
        post_reason,
    )


def _player_position(raw: object) -> str | None:
    position = str(raw)
    if position == "GKP":
        return "GK"
    return position if position in ("GK", "DEF", "MID", "FWD") else None


def _matches_team_pair(history: list[dict[str, Any]], matches: list[tuple[Any, ...]]) -> bool:
    """The resolver has already checked both clubs, kickoff and scores against SDP."""
    if len(matches) != 2:
        return False
    clubs = {r["was_home"]: r["team_code"] for r in history}
    scores = {
        home: sum(r["goals_scored"] if r["was_home"] == home else r["own_goals"] for r in history)
        for home in (True, False)
    }
    kickoff = history[0]["kickoff_time"].timestamp()
    return {
        (ko, team, opponent, home, gf, ga)
        for _, _, _, ko, team, opponent, home, gf, ga, _ in matches
    } == {
        (kickoff, clubs[home], clubs[not home], home, scores[home], scores[not home])
        for home in (True, False)
    }


def _bisect_latest_before(sorted_ts: list[float], target_ts: float) -> float | None:
    idx = bisect.bisect_right(sorted_ts, target_ts - 600.0) - 1
    if idx < 0:
        return None
    hours = (target_ts - sorted_ts[idx]) / 3600.0
    return hours if hours <= 24.0 * 21.0 else 24.0 * 10.0


def build_v3_runtime(
    con: duckdb.DuckDBPyConnection,
    *,
    repo: Path,
    config: V3EngineProductionConfig,
    config_sha256: str,
    as_of: datetime,
    season: str,
    player_history: pl.DataFrame,
    bootstrap_data: dict[str, Any],
    team_map: Mapping[int, int],
    v31_penalty_policy: str = "off",
) -> V3PreparedRuntime:
    """Fit FootballEngineV3 and PlayerEngineV3 strictly on cutoff-eligible rows (< as_of)."""
    if v31_penalty_policy not in ("off", "takers", "posts", "both"):
        raise ValueError("invalid v31_penalty_policy")
    audit = None
    if v31_penalty_policy != "off":
        if as_of.utcoffset() is None:
            raise ValueError("v31_penalty_policy requires an aware cutoff")
        audit = V31PenaltyAudit(v31_penalty_policy, {})
    cutoff_utc = as_of.astimezone(UTC)
    cutoff_ts = cutoff_utc.timestamp()
    target_szn_idx = _season_idx(season)

    # 1. Verify historical competitive kickoffs + union live sdp_competitive_match_version & EPL
    hist_comp_path = repo / config.historical_competitive_kickoffs_file
    hist_comp_bytes = hist_comp_path.read_bytes()
    if hashlib.sha256(hist_comp_bytes).hexdigest() != config.historical_competitive_kickoffs_sha256:
        raise ValueError("historical_competitive_kickoffs SHA256 mismatch")
    hist_comp_doc = json.loads(hist_comp_bytes)

    comp_ts_set: dict[int, set[float]] = defaultdict(set)
    for rec in hist_comp_doc["records"]:
        ko = float(rec[4])
        if ko < cutoff_ts:
            if rec[2] is not None:
                comp_ts_set[int(rec[2])].add(ko)
            if rec[3] is not None:
                comp_ts_set[int(rec[3])].add(ko)

    # Live competitive matches & player workload strictly known_at <= as_of and kickoff_time < as_of
    comp_player_rows: dict[int, list[tuple[float, bool, int]]] = defaultdict(list)
    live_comp_rows = con.execute(
        """
        SELECT epoch(kickoff_time) AS ko_ts, record_json
        FROM (
            SELECT kickoff_time, known_at, record_json,
                   ROW_NUMBER() OVER (PARTITION BY provider_match_id ORDER BY known_at DESC) AS rn
            FROM sdp_competitive_match_version
            WHERE known_at <= ?
        )
        WHERE rn = 1 AND kickoff_time < ?
        ORDER BY kickoff_time
        """,
        [cutoff_utc, cutoff_utc],
    ).fetchall()
    for ko_f, rj_str in live_comp_rows:
        ko_val = float(ko_f)
        doc_c = json.loads(rj_str)
        for p_row in doc_c.get("rows", []):
            tc_p = p_row.get("team_code")
            if tc_p is not None:
                comp_ts_set[int(tc_p)].add(ko_val)
            c_p = p_row.get("code")
            if c_p is not None and (p_row.get("appeared") or p_row.get("on_bench")):
                comp_player_rows[int(c_p)].append(
                    (
                        ko_val,
                        bool(p_row.get("started", False)),
                        int(p_row.get("nominal_minutes") or 0),
                    )
                )

    # Add completed live EPL kickoffs before as_of so same-week completed EPL games count
    live_epl_kos = con.execute(
        """
        WITH lf AS (
            SELECT season, fixture, kickoff_time, team_h, team_a,
                   team_h_score, finished, finished_provisional
            FROM stg_live_fixture_version
            WHERE known_at <= ?
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY season, fixture ORDER BY known_at DESC, capture_id DESC
            ) = 1
        ),
        lt AS (
            SELECT season, team_id, team_code
            FROM stg_live_team_version
            WHERE known_at <= ?
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY season, team_id ORDER BY known_at DESC, capture_id DESC
            ) = 1
        )
        SELECT epoch(lf.kickoff_time), th.team_code, ta.team_code
        FROM lf
        JOIN lt th ON lf.season = th.season AND lf.team_h = th.team_id
        JOIN lt ta ON lf.season = ta.season AND lf.team_a = ta.team_id
        WHERE lf.kickoff_time < ?
          AND (lf.finished OR lf.finished_provisional)
          AND lf.team_h_score IS NOT NULL
        """,
        [cutoff_utc, cutoff_utc, cutoff_utc],
    ).fetchall()
    for ko_e, hc_e, ac_e in live_epl_kos:
        comp_ts_set[int(hc_e)].add(float(ko_e))
        comp_ts_set[int(ac_e)].add(float(ko_e))

    comp_kickoffs_by_club = {tc: sorted(ts_vals) for tc, ts_vals in comp_ts_set.items()}

    # 2. Load cutoff-known SDP team extras (penalties, red cards, box touches, SOT, xG)
    # Only research runs need unrounded measurements. Never authorize a replacement
    # from the heuristic's coalesced zero, or from cancelling invalid miss counts.
    measures = columns = ""
    if audit is not None:
        measures = """
            , MAX(m.value_numeric) FILTER (WHERE m.provider_field='attPenGoal') AS measured_g
            , CASE WHEN bool_and(m.value_numeric IS NOT NULL AND m.value_numeric >= 0
                                 AND m.value_numeric = floor(m.value_numeric))
                   THEN sum(m.value_numeric) END AS measured_att"""
        columns = ", pen.measured_g, pen.measured_att"
    sdp_stats_rows = con.execute(
        f"""
        WITH cw AS (
            SELECT season, fixture, sdp_match_id
            FROM stg_pl_sdp_fixture_crosswalk
            WHERE resolved_at <= ?
        ),
        st AS (
            SELECT sdp_match_id, side, payload_id, sdp_team_id,
                   expected_goals, shots_on_target, touches_in_opposition_box, red_cards
            FROM stg_pl_sdp_team_match_stats
            WHERE known_at <= ?
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY sdp_match_id, side ORDER BY known_at DESC, payload_id DESC
            ) = 1
        ),
        pen AS (
            SELECT m.sdp_match_id, m.side, m.payload_id,
                   SUM(
                       CASE WHEN m.provider_field = 'attPenGoal'
                            THEN COALESCE(m.value_numeric, 0) ELSE 0 END
                   ) AS pen_g,
                   SUM(
                       CASE WHEN m.provider_field IN ('attPenGoal', 'attPenMiss', 'attPenTarget')
                            THEN COALESCE(m.value_numeric, 0) ELSE 0 END
                   ) AS pen_att{measures}
            FROM stg_pl_sdp_team_match_metric m
            WHERE m.provider_field IN ('attPenGoal', 'attPenMiss', 'attPenTarget')
            GROUP BY 1, 2, 3
        )
        SELECT cw.season, cw.fixture, st.sdp_team_id,
               COALESCE(pen.pen_g, 0), COALESCE(pen.pen_att, 0),
               COALESCE(st.red_cards, 0),
               COALESCE(st.touches_in_opposition_box, 20),
               COALESCE(st.shots_on_target, 4),
               st.expected_goals{columns}
        FROM cw
        JOIN st ON cw.sdp_match_id = st.sdp_match_id
        LEFT JOIN pen
          ON st.sdp_match_id = pen.sdp_match_id
         AND st.side = pen.side
         AND st.payload_id = pen.payload_id
        """,
        [cutoff_utc, cutoff_utc],
    ).fetchall()

    sdp_team_map: dict[tuple[str, int, int], tuple[int, int, int, int, int, float | None]] = {}
    measured: dict[SideKey, tuple[float | None, float | None]] = {}
    for s_v, fix_v, tc_v, pg_v, pa_v, rc_v, bt_v, sot_v, xg_v, *extra in sdp_stats_rows:
        if tc_v is not None:
            key = (str(s_v), int(fix_v), int(tc_v))
            if audit is not None and s_v == season:
                measured[key] = (extra[0], extra[1])
            sdp_team_map[key] = (
                round(float(pg_v)),
                round(float(pa_v)),
                round(float(rc_v)),
                round(float(bt_v)),
                round(float(sot_v)),
                float(xg_v) if xg_v is not None else None,
            )

    # 3. Build Opponent team_code map per (season, team_id)
    team_code_lookup: dict[tuple[str, int], int] = {}
    for s_t, tid_t, tc_t in con.execute(
        """
        SELECT season, team_id, team_code FROM mart_dim_team WHERE team_code IS NOT NULL
        UNION
        SELECT season, team_id, team_code
        FROM stg_live_team_version
        WHERE known_at <= ? AND team_code IS NOT NULL
        """,
        [cutoff_utc],
    ).fetchall():
        team_code_lookup[(str(s_t), int(tid_t))] = int(tc_t)
    for tid_live, tc_live in team_map.items():
        team_code_lookup[(season, int(tid_live))] = int(tc_live)

    # 4. Identify promoted clubs per season
    clubs_by_season: dict[str, set[int]] = defaultdict(set)
    for (s_k, _), tc_k in team_code_lookup.items():
        clubs_by_season[s_k].add(tc_k)
    promoted_by_season: dict[str, frozenset[int]] = {"2021-22": frozenset({94, 57, 45})}
    for idx_s in range(1, len(SEASON_ORDER)):
        cs = SEASON_ORDER[idx_s]
        ps = SEASON_ORDER[idx_s - 1]
        if clubs_by_season.get(cs) and clubs_by_season.get(ps):
            promoted_by_season[cs] = frozenset(clubs_by_season[cs] - clubs_by_season[ps])
        else:
            promoted_by_season[cs] = frozenset()

    # 5. Pre-kickoff live player status lookup for current season (injury 0s vs bench 0s)
    unavail_zero_keys: set[tuple[str, int, int]] = set()
    for fix_u, code_u, _st_u in con.execute(
        """
        WITH lf AS (
            SELECT season, fixture, kickoff_time
            FROM stg_live_fixture_version
            WHERE season = ? AND known_at <= ?
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY season, fixture ORDER BY known_at DESC, capture_id DESC
            ) = 1
        ),
        pv AS (
            SELECT lf.fixture, v.code, v.status
            FROM lf
            JOIN stg_live_player_version v
              ON v.season = lf.season AND v.known_at <= lf.kickoff_time
            WHERE lf.kickoff_time < ?
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY lf.fixture, v.code ORDER BY v.known_at DESC, v.capture_id DESC
            ) = 1
        )
        SELECT fixture, code, status FROM pv WHERE status IN ('i', 's', 'u', 'n')
        """,
        [season, cutoff_utc, cutoff_utc],
    ).fetchall():
        unavail_zero_keys.add((season, int(fix_u), int(code_u)))

    # 6. Attribute penalty goals to scorers in player_history & construct PlayerHistoryObs
    # Group goalscorers per (season, fixture, team_code)
    scorers_by_fix: dict[tuple[str, int, int], list[tuple[int, int, float, float]]] = defaultdict(
        list
    )
    for r in player_history.filter(pl.col("goals_scored") > 0).iter_rows(named=True):
        tc_val = r["team_code"]
        if tc_val is None:
            continue
        scorers_by_fix[(str(r["season"]), int(r["fixture"]), int(tc_val))].append(
            (
                int(r["code"]),
                int(r["goals_scored"]),
                float(r["expected_goals"] or 0.0),
                float(r["threat"] or 0.0),
            )
        )

    pen_goal_alloc: dict[tuple[str, int, int], int] = defaultdict(int)
    for (s_k, fix_k, tc_k), (pg_cnt, *_rest) in sdp_team_map.items():
        if pg_cnt <= 0:
            continue
        cands = scorers_by_fix.get((s_k, fix_k, tc_k))
        if not cands:
            continue
        rem = pg_cnt
        ranked_c = sorted(
            cands,
            key=lambda x: (1 if x[2] >= 0.72 else 0, x[2] - 0.015 * x[3], x[2], x[1]),
            reverse=True,
        )
        idx_c = 0
        while rem > 0 and idx_c < len(ranked_c):
            c_code, g_sc, xg_c, _ = ranked_c[idx_c]
            give = min(rem, g_sc, max(1, round(xg_c / 0.78)))
            pen_goal_alloc[(s_k, fix_k, c_code)] += give
            rem -= give
            idx_c += 1

    # A verified side replaces the entire allocation, including zeros for other
    # scorers. Leave FPL misses on the player path and update team attempts once
    # before either the attacking or opposing side reads them.
    verified: dict[SideKey, dict[int, int]] = {}
    witnesses: dict[int, list[dict[str, Any]]] = defaultdict(list)
    if audit is not None:
        decisions = resolve_v3_penalty_evidence(
            con, season=season, as_of=cutoff_utc, player_history=player_history
        )
        for row in player_history.filter(pl.col("season") == season).iter_rows(named=True):
            if row["kickoff_time"].timestamp() < cutoff_ts:
                witnesses[row["fixture"]].append(row)
        for key, evidence in decisions.items():
            result = _penalty_result(audit.policy, evidence, measured.get(key))
            if result.takers_applied and evidence.verified_penalty_goals is not None:
                eligible = {
                    row["code"]
                    for row in witnesses[key[1]]
                    if row["team_code"] == key[2] and _player_position(row["position"]) is not None
                }
                if evidence.verified_penalty_goals.keys() <= eligible:
                    verified[key] = evidence.verified_penalty_goals
                else:
                    result = replace(result, takers_applied=False, taker_reason="ineligible_taker")
            audit.sides[key] = result

    player_obs_list: list[PlayerHistoryObs] = []
    player_obs_by_code: dict[int, list[PlayerHistoryObs]] = defaultdict(list)
    # Also compute lightweight PIT missing key players per historical (season, fixture, team_code)
    obs_by_team_fix: dict[tuple[str, int], dict[int, list[tuple[int, int, str]]]] = defaultdict(
        lambda: defaultdict(list)
    )

    for r in player_history.iter_rows(named=True):
        s_str = str(r["season"])
        tc_raw = r["team_code"]
        if tc_raw is None:
            continue
        tc_i = int(tc_raw)
        opp_tid = int(r["opponent_team_id"])
        opp_tc = team_code_lookup.get((s_str, opp_tid), 0)
        fix_i = int(r["fixture"])
        code_i = int(r["code"])
        ko_dt: datetime = r["kickoff_time"]
        ko_ts_f = ko_dt.timestamp()
        if ko_ts_f >= cutoff_ts:
            continue

        pos_norm = _player_position(r["position"])
        if pos_norm is None:
            continue

        mins_i = int(r["minutes"] or 0)
        starts_raw = r["starts"]
        starts_i = int(starts_raw) if starts_raw is not None else (1 if mins_i >= 60 else 0)
        est_pg = pen_goal_alloc.get((s_str, fix_i, code_i), 0)
        if audit is not None and (allocation := verified.get((s_str, fix_i, tc_i))) is not None:
            est_pg = allocation.get(code_i, 0)
        pm_i = int(r["penalties_missed"] or 0)
        pen_att_i = est_pg + pm_i
        xg_raw = r["expected_goals"]
        npxg_val = max(0.0, float(xg_raw) - 0.785 * pen_att_i) if xg_raw is not None else None

        obs = PlayerHistoryObs(
            season=s_str,
            season_idx=_season_idx(s_str),
            gw=int(r["gw"]),
            fixture=fix_i,
            kickoff_ts=ko_ts_f,
            code=code_i,
            position=pos_norm,
            team_code=tc_i,
            opponent_code=opp_tc,
            was_home=bool(r["was_home"]),
            minutes=mins_i,
            starts=starts_i,
            starts_observed=starts_raw is not None,
            goals=int(r["goals_scored"] or 0),
            est_pen_goals=est_pg,
            pen_attempts=pen_att_i,
            assists=int(r["assists"] or 0),
            clean_sheets=int(r["clean_sheets"] or 0),
            goals_conceded=int(r["goals_conceded"] or 0),
            saves=int(r["saves"] or 0),
            penalties_saved=int(r["penalties_saved"] or 0),
            penalties_missed=pm_i,
            own_goals=int(r["own_goals"] or 0),
            yellow_cards=int(r["yellow_cards"] or 0),
            red_cards=int(r["red_cards"] or 0),
            bps=int(r["bps"] or 0),
            bonus=int(r["bonus"] or 0),
            npxg=npxg_val,
            xa=float(r["expected_assists"]) if r["expected_assists"] is not None else None,
            threat=float(r["threat"]) if r["threat"] is not None else None,
            creativity=float(r["creativity"]) if r["creativity"] is not None else None,
            influence=float(r["influence"]) if r["influence"] is not None else None,
            cbi=(
                int(r["clearances_blocks_interceptions"])
                if r["clearances_blocks_interceptions"] is not None
                else None
            ),
            tackles=int(r["tackles"]) if r["tackles"] is not None else None,
            recoveries=int(r["recoveries"]) if r["recoveries"] is not None else None,
            value=int(r["value"]) if r["value"] is not None else None,
            was_unavailable_zero=(mins_i == 0 and (s_str, fix_i, code_i) in unavail_zero_keys),
        )
        player_obs_list.append(obs)
        player_obs_by_code[code_i].append(obs)
        obs_by_team_fix[(s_str, tc_i)][fix_i].append((code_i, mins_i, pos_norm))

    # 7. Build completed team match sides (archive + cutoff-known ended live matches)
    team_match_rows = con.execute(
        """
        WITH arch AS (
            SELECT m.season, m.gw, m.fixture, epoch(m.kickoff_time) AS ko_ts,
                   dt.team_code, odt.team_code AS opp_code, m.was_home,
                   m.goals_for, m.goals_against, m.team_xg
            FROM mart_fact_team_match m
            JOIN mart_dim_team dt ON m.season = dt.season AND m.team_id = dt.team_id
            JOIN mart_dim_team odt ON m.season = odt.season AND m.opponent_team_id = odt.team_id
            WHERE m.kickoff_time < ?
        ),
        lt AS (
            SELECT season, team_id, team_code
            FROM stg_live_team_version
            WHERE known_at <= ?
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY season, team_id ORDER BY known_at DESC, capture_id DESC
            ) = 1
        ),
        lf AS (
            SELECT season, gw, fixture, kickoff_time, team_h, team_a, team_h_score, team_a_score,
                   finished, finished_provisional
            FROM stg_live_fixture_version
            WHERE known_at <= ?
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY season, fixture ORDER BY known_at DESC, capture_id DESC
            ) = 1
        ),
        live_ended AS (
            SELECT lf.season, lf.gw, lf.fixture, epoch(lf.kickoff_time) AS ko_ts,
                   th.team_code, ta.team_code AS opp_code, TRUE AS was_home,
                   lf.team_h_score AS goals_for, lf.team_a_score AS goals_against,
                   NULL::DOUBLE AS team_xg
            FROM lf
            JOIN lt th ON lf.season = th.season AND lf.team_h = th.team_id
            JOIN lt ta ON lf.season = ta.season AND lf.team_a = ta.team_id
            WHERE lf.kickoff_time < ?
              AND (lf.finished OR lf.finished_provisional)
              AND lf.team_h_score IS NOT NULL AND lf.team_a_score IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM mart_fact_team_match a
                  WHERE a.season = lf.season AND a.fixture = lf.fixture
              )
            UNION ALL
            SELECT lf.season, lf.gw, lf.fixture, epoch(lf.kickoff_time) AS ko_ts,
                   ta.team_code, th.team_code AS opp_code, FALSE AS was_home,
                   lf.team_a_score AS goals_for, lf.team_h_score AS goals_against,
                   NULL::DOUBLE AS team_xg
            FROM lf
            JOIN lt th ON lf.season = th.season AND lf.team_h = th.team_id
            JOIN lt ta ON lf.season = ta.season AND lf.team_a = ta.team_id
            WHERE lf.kickoff_time < ?
              AND (lf.finished OR lf.finished_provisional)
              AND lf.team_h_score IS NOT NULL AND lf.team_a_score IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM mart_fact_team_match a
                  WHERE a.season = lf.season AND a.fixture = lf.fixture
              )
        )
        SELECT * FROM arch
        UNION ALL
        SELECT * FROM live_ended
        ORDER BY ko_ts, season, fixture, was_home DESC
        """,
        [cutoff_utc, cutoff_utc, cutoff_utc, cutoff_utc, cutoff_utc],
    ).fetchall()

    if audit is not None:
        pairs: dict[int, list[tuple[Any, ...]]] = defaultdict(list)
        for match in team_match_rows:
            if match[0] == season:
                pairs[match[2]].append(match)
        for key, result in audit.sides.items():
            corrected = result.evidence.corrected_attempts
            if not result.posts_applied or corrected is None:
                continue
            if not _matches_team_pair(witnesses[key[1]], pairs[key[1]]):
                audit.sides[key] = replace(
                    result, posts_applied=False, post_reason="team_match_mismatch"
                )
                continue
            old = sdp_team_map[key]
            sdp_team_map[key] = (old[0], corrected, *old[2:])

    # Compute strictly prior rolling missing-starter impact per (season, fixture, team_code)
    hist_missing: dict[tuple[str, int, int], tuple[float, float]] = {}
    team_chron_fixes: dict[tuple[str, int], list[int]] = defaultdict(list)
    for s_m, _gw_m, fix_m, _ko_m, tc_m, *_ in team_match_rows:
        team_chron_fixes[(str(s_m), int(tc_m))].append(int(fix_m))

    for (s_k, tc_k), fix_seq in team_chron_fixes.items():
        fix_map = obs_by_team_fix.get((s_k, tc_k), {})
        # Track each player's recent minutes in prior club matches
        p_mins_hist: dict[int, list[int]] = defaultdict(list)
        p_pos_hist: dict[int, str] = {}
        for fix_id in fix_seq:
            cur_rows = fix_map.get(fix_id, [])
            cur_mins_map = {c: m for c, m, _ in cur_rows}
            for c, _m, pos_c in cur_rows:
                p_pos_hist[c] = pos_c
            m_att = m_def = 0.0
            for c, m_list in p_mins_hist.items():
                if len(m_list) >= 3 and m_list[-1] == 0 and cur_mins_map.get(c, 0) == 0:
                    # Confirmed >=2-match prior absence streak of an established starter
                    w10 = m_list[-10:]
                    avg_sh = sum(w10) / (90.0 * len(w10))
                    if avg_sh >= 0.50:
                        if p_pos_hist.get(c) in ("FWD", "MID"):
                            m_att += 0.20 * avg_sh
                        else:
                            m_def += 0.22 * avg_sh
            hist_missing[(s_k, fix_id, tc_k)] = (min(0.60, m_att), min(0.60, m_def))
            for c in set(p_mins_hist) | set(cur_mins_map):
                p_mins_hist[c].append(cur_mins_map.get(c, 0))

    sides: list[HistoricalMatchSide] = []
    for s_m, gw_m, fix_m, ko_m, tc_m, oc_m, wh_m, gf_m, ga_m, txg_m in team_match_rows:
        s_str = str(s_m)
        fix_i, tc_i, oc_i = int(fix_m), int(tc_m), int(oc_m)
        ko_f = float(ko_m)
        pg_s, pa_s, rc_s, bt_s, sot_s, sdp_xg = sdp_team_map.get(
            (s_str, fix_i, tc_i), (0, 0, 0, 21, 4, None)
        )
        _opg, opa_s, orc_s, _obt, _osot, _ = sdp_team_map.get(
            (s_str, fix_i, oc_i), (0, 0, 0, 21, 4, None)
        )
        ma_s, md_s = hist_missing.get((s_str, fix_i, tc_i), (0.0, 0.0))
        oma_s, omd_s = hist_missing.get((s_str, fix_i, oc_i), (0.0, 0.0))
        xg_final = float(txg_m) if txg_m is not None else sdp_xg
        prom_set = promoted_by_season.get(s_str, frozenset())

        sides.append(
            HistoricalMatchSide(
                season=s_str,
                season_idx=_season_idx(s_str),
                gw=int(gw_m),
                fixture=fix_i,
                kickoff_ts=ko_f,
                team_code=tc_i,
                opponent_code=oc_i,
                was_home=bool(wh_m),
                goals=int(gf_m),
                goals_against=int(ga_m),
                team_xg=xg_final,
                pen_goals=pg_s,
                pen_attempts=pa_s,
                opp_pen_attempts=opa_s,
                red_cards=rc_s,
                opp_red_cards=orc_s,
                box_touches=bt_s,
                sot=sot_s,
                rest_hours=_bisect_latest_before(comp_kickoffs_by_club.get(tc_i, []), ko_f),
                opp_rest_hours=_bisect_latest_before(comp_kickoffs_by_club.get(oc_i, []), ko_f),
                missing_att=ma_s,
                missing_def=md_s,
                opp_missing_att=oma_s,
                opp_missing_def=omd_s,
                is_promoted=(tc_i in prom_set),
                opp_is_promoted=(oc_i in prom_set),
            )
        )

    fb_hp = V3Hyperparameters(**config.football_hyperparameters.model_dump())
    pl_hp = PlayerV3Hyperparameters(**config.player_hyperparameters.model_dump())

    fb_engine = FootballEngineV3(fb_hp)
    target_prom = promoted_by_season.get(season, frozenset())
    fb_engine.fit(
        sides,
        target_season_idx=target_szn_idx,
        cutoff_ts=cutoff_ts,
        promoted_codes_in_target=target_prom,
    )

    pl_engine = PlayerEngineV3(pl_hp)
    pl_engine.fit(
        player_obs_list,
        target_season=season,
        target_season_idx=target_szn_idx,
        cutoff_ts=cutoff_ts,
    )

    # 8. Prior-season & live set-piece orders
    prior_season_label = SEASON_ORDER[target_szn_idx - 1] if target_szn_idx > 0 else ""
    prior_sp: dict[int, tuple[int | None, int | None, int | None]] = {}
    if prior_season_label:
        for code_sp, po_sp, co_sp, fo_sp in con.execute(
            """
            SELECT CAST(code AS BIGINT),
                   TRY_CAST(penalties_order AS INTEGER),
                   TRY_CAST(corners_and_indirect_freekicks_order AS INTEGER),
                   TRY_CAST(direct_freekicks_order AS INTEGER)
            FROM raw_players
            WHERE season = ? AND code IS NOT NULL
            """,
            [prior_season_label],
        ).fetchall():
            prior_sp[int(code_sp)] = (po_sp, co_sp, fo_sp)

    live_sp: dict[int, tuple[int | None, int | None, int | None]] = {}
    for el in bootstrap_data.get("elements", []):
        c_el = int(el["code"])
        po_l = el.get("penalties_order")
        co_l = el.get("corners_and_indirect_freekicks_order")
        fo_l = el.get("direct_freekicks_order")
        live_sp[c_el] = (
            int(po_l) if po_l is not None else None,
            int(co_l) if co_l is not None else None,
            int(fo_l) if fo_l is not None else None,
        )

    return V3PreparedRuntime(
        config=config,
        config_sha256=config_sha256,
        football_engine=fb_engine,
        player_engine=pl_engine,
        promoted_codes=target_prom,
        comp_kickoffs_by_club=comp_kickoffs_by_club,
        comp_player_rows=dict(comp_player_rows),
        prior_setpieces=prior_sp,
        live_setpieces=live_sp,
        player_obs_by_code=dict(player_obs_by_code),
        v31_penalty_audit=audit,
    )


def _check_fixture_availability(
    overrides: Mapping[tuple[int, int], float] | None,
    season: str,
    gw_from: int,
    schedule: pl.DataFrame,
    team_map: Mapping[int, int],
    roster: list[dict[str, Any]],
) -> None:
    """Bind sparse interventions to one roster and a reciprocal same-season schedule."""

    def valid_id(value: object) -> TypeGuard[int]:
        return type(value) is int and value > 0

    def probability(value: Any) -> bool:
        return type(value) in (int, float) and 0 <= value <= 1

    if not valid_id(gw_from) or not isinstance(season, str) or not season.strip():
        raise ValueError("invalid availability schedule season or opening GW")
    if any(not valid_id(t) or not valid_id(c) for t, c in team_map.items()) or len(
        set(team_map.values())
    ) != len(team_map):
        raise ValueError("ambiguous availability team map")
    player_teams: dict[int, int] = {}
    for player in roster:
        code, tid, club = player.get("code"), player.get("team_id"), player.get("team_code")
        if (
            not valid_id(code)
            or code in player_teams
            or not valid_id(tid)
            or not valid_id(club)
            or team_map.get(tid) != club
            or player.get("season", season) != season
            or player.get("position") not in ("GK", "DEF", "MID", "FWD")
            or not probability(player.get("avail_mult"))
        ):
            raise ValueError("invalid availability roster")
        player_teams[code] = tid

    teams = set(player_teams.values())
    sides: dict[tuple[int, bool], tuple[int, int, int, datetime]] = {}
    kickoffs: set[tuple[int, datetime]] = set()
    for row in schedule.iter_rows(named=True):
        fixture, home, kickoff = row.get("fixture"), row.get("was_home"), row.get("kickoff_time")
        team, opponent, gw = row.get("team_id"), row.get("opponent_team_id"), row.get("gw")
        if (
            row.get("season") != season
            or not valid_id(fixture)
            or not valid_id(team)
            or not valid_id(opponent)
            or not valid_id(gw)
            or gw < gw_from
            or type(home) is not bool
            or not isinstance(kickoff, datetime)
            or kickoff.utcoffset() is None
            or team not in teams
            or team == opponent
            or (team, kickoff) in kickoffs
            or (fixture, home) in sides
        ):
            raise ValueError("invalid availability schedule")
        sides[fixture, home] = (team, opponent, gw, kickoff)
        kickoffs.add((team, kickoff))
    for (fixture, home), (team, opponent, gw, kickoff) in sides.items():
        if sides.get((fixture, not home)) != (opponent, team, gw, kickoff):
            raise ValueError("nonreciprocal availability schedule")

    if overrides is None:
        return
    if not isinstance(overrides, Mapping):
        raise ValueError("availability must map (fixture, player code) to probability")
    for key, value in overrides.items():
        if (
            not isinstance(key, tuple)
            or len(key) != 2
            or not all(valid_id(v) for v in key)
            or not probability(value)
        ):
            raise ValueError("invalid fixture availability key or probability")
        leg = sides.get((key[0], True))
        if leg is None or player_teams.get(key[1]) not in leg[:2]:
            raise ValueError("availability player does not belong to this fixture")


class _SimulationOptions(TypedDict, total=False):
    return_roles: dict[int, ReturnRole]
    minute_evidence: dict[int, MinuteEvidence]
    attack_evidence: list[AttackDraw]
    scoring_observer: ScoringObserver
    paired_lineups: bool
    lineup_diagnostics: dict[int, dict[str, float]]
    cameo_timing: bool
    single_forward: bool
    forward_subs: bool
    forward_pool: bool


def predict_horizon_v3(
    runtime: V3PreparedRuntime,
    *,
    season: str,
    gw_from: int,
    schedule: pl.DataFrame,
    team_map: Mapping[int, int],
    roster_players: list[dict[str, Any]],
    use_sdp_football_v3: bool,
    incumbent_team_scored: Mapping[tuple[int, int], tuple[float, ...]],
    base_seed: int,
    draws: int,
    max_points: int,
    include_v3_score_evidence: bool = False,
    sdp_data_health: Mapping[int, str | None] | None = None,
    research_ratios: Mapping[int, tuple[float, float]] | None = None,
    coherent_exposure: bool = False,
    paired_trials: bool = False,
    paired_lineups: bool = False,
    cameo_timing: bool = False,
    single_forward: bool = False,
    forward_subs: bool = False,
    forward_pool: bool = False,
    return_roles: Mapping[tuple[int, int], ReturnRole] | None = None,
    fixture_availability: Mapping[tuple[int, int], float] | None = None,
    minute_evidence: dict[tuple[int, int], MinuteEvidence] | None = None,
    attack_evidence: dict[int, list[AttackDraw]] | None = None,
    scoring_observer: ScoringObserver | None = None,
) -> tuple[
    dict[tuple[int, int], tuple[float, ...]],
    dict[tuple[int, int], PlayerPredictionV3],
    dict[int, dict[str, Any]],
]:
    """Predict all fixtures in ``schedule`` using V3 (or incumbent env + PlayerEngineV3).

    A V3.1 availability scenario replaces only the listed fixture/player probabilities.
    An optional empty sink collects complete per-leg minute counts after all simulations.
    """
    if return_roles is not None and (
        not forward_pool
        or not return_roles
        or not fixture_availability
        or any(
            not isinstance(key, tuple)
            or len(key) != 2
            or any(type(v) is not int or v <= 0 for v in key)
            or fixture_availability.get(key) != 1.0
            for key in return_roles
        )
    ):
        raise ValueError("return roles require explicit full availability and forward pool")
    if forward_pool and not forward_subs:
        raise ValueError("forward pool requires forward subs")
    if forward_subs and not single_forward:
        raise ValueError("forward subs require single forward selection")
    if single_forward and not (paired_lineups and cameo_timing):
        raise ValueError("single forward selection requires paired lineups and cameo timing")
    if cameo_timing and not paired_lineups:
        raise ValueError("cameo timing requires paired lineups")
    if paired_lineups and not (paired_trials and coherent_exposure):
        raise ValueError("paired lineups require paired trials and coherent exposure")
    if scoring_observer is not None and attack_evidence is None:
        raise ValueError("scoring observer requires attack evidence")
    if attack_evidence is not None and (
        not isinstance(attack_evidence, dict)
        or attack_evidence
        or not paired_lineups
        or minute_evidence is None
        or id(attack_evidence) == id(minute_evidence)
    ):
        raise ValueError(
            "attack evidence needs paired lineups, minute evidence and a fresh dictionary"
        )
    availability_run = (
        fixture_availability is not None or minute_evidence is not None or paired_lineups
    )
    if (
        research_ratios is not None
        or coherent_exposure
        or paired_trials
        or minute_evidence is not None
    ) and not use_sdp_football_v3:
        raise ValueError("research comparisons require primary V3")
    if availability_run:
        if research_ratios is not None or (coherent_exposure and not paired_lineups):
            raise ValueError("isolate fixture availability from exposure and pressure")
        if minute_evidence is not None and (
            not isinstance(minute_evidence, dict) or minute_evidence
        ):
            raise ValueError("minute evidence requires an empty dictionary")
        _check_fixture_availability(
            fixture_availability, season, gw_from, schedule, team_map, roster_players
        )
        if not use_sdp_football_v3 and fixture_availability is not None:
            # The incumbent arm accepts only the same zero-to-one clearances as production.
            original = {p["code"]: p["avail_mult"] for p in roster_players}
            if not fixture_availability or any(
                original[c] != 0 or v != 1 for (_, c), v in fixture_availability.items()
            ):
                raise ValueError("research comparisons require primary V3")
    if research_ratios is not None and coherent_exposure:
        raise ValueError("isolate the player exposure and pressure comparisons")
    if research_ratios is not None and set(research_ratios) != set(schedule["fixture"]):
        raise ValueError("research pressure coverage differs from schedule")
    if include_v3_score_evidence and not use_sdp_football_v3:
        raise ValueError("V3 score evidence requires the primary V3 football engine")
    # Group roster players by team_code
    by_club_roster: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for p in roster_players:
        if p["team_code"] is not None:
            by_club_roster[int(p["team_code"])].append(p)

    def _availability(player: dict[str, Any], fixture: int | None) -> float:
        if fixture_availability is None or fixture is None:
            return float(player["avail_mult"])
        return float(fixture_availability.get((fixture, player["code"]), player["avail_mult"]))

    # Use the same availability for starter impact and the simulated team sheets.
    def _missing_impact(tc: int, fixture: int | None) -> tuple[float, float]:
        m_att = m_def = 0.0
        for p in by_club_roster.get(tc, []):
            if _availability(p, fixture) < 0.25:
                recent = [
                    x
                    for x in runtime.player_obs_by_code.get(int(p["code"]), [])
                    if x.season == season and x.team_code == tc
                ][-10:]
                if len(recent) >= 3:
                    sh = sum(x.minutes for x in recent) / (90.0 * len(recent))
                    if sh >= 0.45:
                        if p["position"] in ("FWD", "MID"):
                            m_att += 0.22 * sh
                        else:
                            m_def += 0.25 * sh
        return min(0.65, m_att), min(0.65, m_def)

    # Preserve the single per-club calculation for the normal forecast.
    club_missing_base = {tc: _missing_impact(tc, None) for tc in by_club_roster}
    changed_fixtures = {fixture for fixture, _ in fixture_availability or {}}

    # Extract unique fixtures from schedule (each fixture has home and away row)
    fixture_sides: dict[int, dict[str, Any]] = {}
    for r in schedule.iter_rows(named=True):
        fix = int(r["fixture"])
        entry = fixture_sides.setdefault(
            fix,
            {
                "gw": int(r["gw"]),
                "kickoff_time": r["kickoff_time"],
                "home_tid": None,
                "away_tid": None,
            },
        )
        if bool(r["was_home"]):
            entry["home_tid"] = int(r["team_id"])
        else:
            entry["away_tid"] = int(r["team_id"])

    if sdp_data_health is not None and set(sdp_data_health) != set(fixture_sides):
        raise ValueError("SDP data health must cover exactly the scheduled fixtures")
    team_scored_out: dict[tuple[int, int], tuple[float, ...]] = dict(incumbent_team_scored)
    player_preds_out: dict[tuple[int, int], PlayerPredictionV3] = {}
    v3_fixture_diagnostics: dict[int, dict[str, Any]] = {}
    pending_attacks: dict[int, list[AttackDraw]] = {}
    pending_minutes: dict[tuple[int, int], MinuteEvidence] = {}

    # Track horizon kickoffs chronologically so multi-GW rest hours reflect earlier horizon GWs
    dynamic_comp: dict[int, list[float]] = {
        tc: list(vals) for tc, vals in runtime.comp_kickoffs_by_club.items()
    }

    ordered_fixtures = sorted(fixture_sides.items(), key=lambda kv: (kv[1]["kickoff_time"], kv[0]))
    for fix, meta in ordered_fixtures:
        gw = int(meta["gw"])
        ko_dt: datetime = meta["kickoff_time"]
        ko_ts = ko_dt.astimezone(UTC).timestamp()
        h_tid = int(meta["home_tid"])
        a_tid = int(meta["away_tid"])
        h_code = team_map[h_tid]
        a_code = team_map[a_tid]

        h_rest = _bisect_latest_before(dynamic_comp.get(h_code, []), ko_ts)
        a_rest = _bisect_latest_before(dynamic_comp.get(a_code, []), ko_ts)

        horizon_decay = 0.78 ** max(0, gw - gw_from)
        if fix in changed_fixtures:
            hma_0, hmd_0 = _missing_impact(h_code, fix)
            ama_0, amd_0 = _missing_impact(a_code, fix)
        else:
            hma_0, hmd_0 = club_missing_base.get(h_code, (0.0, 0.0))
            ama_0, amd_0 = club_missing_base.get(a_code, (0.0, 0.0))

        failure = sdp_data_health[fix] if sdp_data_health is not None else None
        if use_sdp_football_v3 and failure is None:
            mp: MatchPredictionV3 = runtime.football_engine.predict_fixture(
                season=season,
                gw=gw,
                fixture=fix,
                home_code=h_code,
                away_code=a_code,
                home_promoted=(h_code in runtime.promoted_codes),
                away_promoted=(a_code in runtime.promoted_codes),
                home_rest_hours=h_rest,
                away_rest_hours=a_rest,
                home_missing_att=hma_0 * horizon_decay,
                home_missing_def=hmd_0 * horizon_decay,
                away_missing_att=ama_0 * horizon_decay,
                away_missing_def=amd_0 * horizon_decay,
                pressure_ratios=research_ratios[fix] if research_ratios is not None else None,
            )
            team_scored_out[(fix, h_code)] = mp.home_pmf
            team_scored_out[(fix, a_code)] = mp.away_pmf
        else:
            h_inc = incumbent_team_scored[(fix, h_code)]
            a_inc = incumbent_team_scored[(fix, a_code)]
            mp = match_prediction_from_incumbent_pmfs(
                season=season,
                gw=gw,
                fixture=fix,
                home_code=h_code,
                away_code=a_code,
                home_pmf=h_inc,
                away_pmf=a_inc,
            )

        if use_sdp_football_v3:
            v3_fixture_diagnostics[fix] = {
                "engine": INCUMBENT_TEAM_ENGINE if failure is not None else "football_engine_v3",
                "reason": failure if failure is not None else "SDP_DATA_HEALTHY",
                "lambda_home": round(mp.lambda_home, 5),
                "lambda_away": round(mp.lambda_away, 5),
                "cs_home": round(mp.cs_home, 5),
                "cs_away": round(mp.cs_away, 5),
                "pen_share_home": round(mp.pen_share_home, 5),
                "pen_share_away": round(mp.pen_share_away, 5),
            }
            # V3-only score evidence requires complete coverage. Never pass off an
            # independent incumbent score grid as a V3 joint prediction.
            if include_v3_score_evidence and sdp_data_health and any(sdp_data_health.values()):
                v3_fixture_diagnostics[fix]["score_evidence_unavailable"] = (
                    "incumbent_fallback_in_horizon"
                )
            elif include_v3_score_evidence:
                evidence = ScoreEvidence.from_prediction(
                    mp, season=season, gw=gw, fixture=fix, home_code=h_code, away_code=a_code
                )
                v3_fixture_diagnostics[fix]["score_evidence"] = evidence.model_dump(mode="json")

        def _make_club_targets(
            club_code: int, rest_h: float | None, cur_gw: int, cur_ko_ts: float, fixture: int
        ) -> list[RosterPlayerTarget]:
            out_t: list[RosterPlayerTarget] = []
            for p_rec in by_club_roster.get(club_code, []):
                code_i = int(p_rec["code"])
                po_l, co_l, fo_l = runtime.live_setpieces.get(code_i, (None, None, None))
                po_p, co_p, fo_p = runtime.prior_setpieces.get(code_i, (None, None, None))
                mw_st = False
                mw_m = 0
                if cur_gw == gw_from:
                    for c_ko, c_started, c_mins in runtime.comp_player_rows.get(code_i, []):
                        if 0.0 < (cur_ko_ts - c_ko) <= 6.5 * 86400.0:
                            if c_started:
                                mw_st = True
                            mw_m = max(mw_m, c_mins)
                out_t.append(
                    RosterPlayerTarget(
                        code=code_i,
                        web_name=str(p_rec["web_name"] or code_i),
                        position=str(p_rec["position"]),
                        team_code=club_code,
                        cost_tenths=int(p_rec["now_cost"] or 50),
                        avail_prob=_availability(p_rec, fixture),
                        live_pen_order=po_l,
                        live_corner_order=co_l,
                        live_fk_order=fo_l,
                        prior_pen_order=po_p,
                        prior_corner_order=co_p,
                        prior_fk_order=fo_p,
                        midweek_started=mw_st,
                        midweek_minutes=mw_m,
                        club_rest_hours=rest_h,
                        has_live_status=True,
                    )
                )
            return out_t

        h_targets = _make_club_targets(h_code, h_rest, gw, ko_ts, fix)
        a_targets = _make_club_targets(a_code, a_rest, gw, ko_ts, fix)
        seed_fix = int(
            hashlib.sha256(f"v3:{base_seed}:{season}:{fix}".encode()).hexdigest()[:12], 16
        )
        counts: dict[int, MinuteEvidence] = {}
        lineup_stats: dict[int, dict[str, float]] = {}
        options: _SimulationOptions = {}
        if attack_evidence is not None:
            pending_attacks[fix] = []
            options["attack_evidence"] = pending_attacks[fix]
        if scoring_observer is not None:
            options["scoring_observer"] = scoring_observer
        if minute_evidence is not None:
            options["minute_evidence"] = counts
        if paired_lineups:
            options["paired_lineups"] = True
            options["lineup_diagnostics"] = lineup_stats
        if cameo_timing:
            options["cameo_timing"] = True
        if single_forward:
            options["single_forward"] = True
        if forward_subs:
            options["forward_subs"] = True
        if forward_pool:
            options["forward_pool"] = True
        if return_roles:
            restored = {code: fs for (fixture, code), fs in return_roles.items() if fixture == fix}
            if restored:
                options["return_roles"] = restored
        sim_preds = runtime.player_engine.simulate_fixture(
            match_pred=mp,
            home_roster=h_targets,
            away_roster=a_targets,
            seed=seed_fix,
            draws=draws,
            max_points=max_points,
            coherent_exposure=coherent_exposure,
            paired_trials=paired_trials,
            **options,
        )
        if paired_lineups:
            if lineup_stats.keys() != {h_code, a_code}:
                raise ValueError(f"lineup diagnostics missing a club in fixture {fix}")
            v3_fixture_diagnostics[fix]["lineups"] = {
                str(team): stats for team, stats in lineup_stats.items()
            }
        if minute_evidence is not None:
            expected = {t.code for t in h_targets + a_targets}
            if counts.keys() != expected or sim_preds.keys() != expected:
                raise ValueError(f"minute evidence coverage differs from fixture {fix} roster")
            pending_minutes.update({(fix, code): count for code, count in counts.items()})
        if attack_evidence is not None and len(pending_attacks[fix]) != draws:
            raise ValueError(f"attack evidence incomplete for fixture {fix}")
        for code_p, pred_p in sim_preds.items():
            player_preds_out[(fix, code_p)] = pred_p

        # Record scheduled kickoff for subsequent horizon gameweeks' rest calculation
        bisect.insort(dynamic_comp.setdefault(h_code, []), ko_ts)
        bisect.insort(dynamic_comp.setdefault(a_code, []), ko_ts)

    if minute_evidence is not None:
        minute_evidence.update(pending_minutes)
    if attack_evidence is not None:
        attack_evidence.update(pending_attacks)
    return team_scored_out, player_preds_out, v3_fixture_diagnostics
