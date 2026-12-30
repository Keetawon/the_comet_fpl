#!/usr/bin/env python3
"""The Comet player scorecard V3: F-S grades with xP as the core and tested filters on top.

A personal decision aid. It reads the published forecast and never changes xP, a
probability, the ledger or an optimizer input.

Score (0-100) = weighted average of percentiles *within a position*, then caps:
  - xP carries 55-62% of the weight; threat, npxG+xA, creativity, team xGC, minutes and
    form share the rest (see WEIGHTS).
  - Caps hold a player down when a filter that mattered in testing fails (see CAPS).
  - Warnings are shown but do not move the score.
  - Playing out of position is shown, never rewarded: only the threat it produces counts.

Usage (from the repository root):
  .venv\\Scripts\\python.exe scripts/comet_scorecard_v3.py
  .venv\\Scripts\\python.exe scripts/comet_scorecard_v3.py --squad "Haaland,Gomez:BHA,..."

Excel is written with xlsxwriter. If this interpreter does not have it, the system
`python` renders the workbook from the JSON.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

WORKSPACE = Path(__file__).resolve().parents[1]
DATA_DIR = WORKSPACE / "dashboard" / "public" / "data"
SDP_PATH = WORKSPACE / "dashboard" / "public" / "sdp" / "sdp_stats.json"
PENALTY_GLOB = "data/artifacts/outputs/*/penalties.json"
EXPORT_DIR = WORKSPACE / "exports"
FPL_BASE = "https://fantasy.premierleague.com/api"
USER_AGENT = "Mozilla/5.0"
SEASON = "2026-27"

POSITIONS = ("GK", "DEF", "MID", "FWD")
POS_BY_TYPE = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
# FPL points for (goal, assist); weights npxG against xA.
GOAL_ASSIST_POINTS = {"GK": (6, 3), "DEF": (6, 3), "MID": (5, 3), "FWD": (4, 3)}

COMPONENTS = (
    "xp",
    "opp",
    "goal_opp",
    "goal_fin",
    "assist_opp",
    "assist_fin",
    "team_att",
    "team_def",
    "dc",
    "shot_stop",
    "minutes",
    "form",
)
COMPONENT_LABELS = {
    "xp": "xP",
    "opp": "Opp Match",
    "goal_opp": "Goal Opp",
    "goal_fin": "Goal Fin",
    "assist_opp": "Assist Opp",
    "assist_fin": "Assist Skill",
    "team_att": "Team Att",
    "team_def": "Team Def",
    "dc": "DC",
    "shot_stop": "Shot-Stop",
    "minutes": "Minutes",
    "form": "Form",
}
WEIGHTS: dict[str, dict[str, int]] = {
    "GK": {"xp": 50, "team_def": 22, "shot_stop": 8, "minutes": 10, "form": 10},
    "DEF": {
        "xp": 50,
        "team_def": 18,
        "goal_opp": 11,
        "assist_opp": 5,
        "dc": 4,
        "minutes": 5,
        "form": 7,
    },
    "MID": {
        "xp": 50,
        "goal_opp": 14,
        "goal_fin": 6,
        "assist_opp": 8,
        "assist_fin": 4,
        "team_att": 6,
        "minutes": 4,
        "form": 8,
    },
    "FWD": {
        "xp": 50,
        "goal_opp": 14,
        "goal_fin": 6,
        "assist_opp": 8,
        "assist_fin": 4,
        "team_att": 6,
        "minutes": 4,
        "form": 8,
    },
}
WEIGHTS_SINGLE_GW: dict[str, dict[str, int]] = {
    "GK": {"xp": 55, "opp": 10, "team_def": 17, "shot_stop": 6, "minutes": 6, "form": 6},
    "DEF": {
        "xp": 55,
        "opp": 10,
        "team_def": 13,
        "goal_opp": 8,
        "assist_opp": 4,
        "dc": 3,
        "minutes": 3,
        "form": 4,
    },
    "MID": {
        "xp": 55,
        "opp": 10,
        "goal_opp": 10,
        "goal_fin": 5,
        "assist_opp": 6,
        "assist_fin": 3,
        "team_att": 4,
        "minutes": 2,
        "form": 5,
    },
    "FWD": {
        "xp": 55,
        "opp": 10,
        "goal_opp": 10,
        "goal_fin": 5,
        "assist_opp": 6,
        "assist_fin": 3,
        "team_att": 4,
        "minutes": 2,
        "form": 5,
    },
}
CAREER_SEASONS = ("2022-23", "2023-24", "2024-25", "2025-26")
CAREER_DB_CANDIDATES = (
    WORKSPACE / "data" / "fpl.duckdb",
    Path(r"D:\Personal\fpl-operations\data\sdp-primary-v2.duckdb"),
)
FIN_GOAL_GATE_XG = 1.5
FIN_ASSIST_GATE_XA = 1.0
GRADE_FLOORS = (("S", 88), ("A", 78), ("B", 65), ("C", 50), ("D", 35), ("E", 20), ("F", 0))
MAX_SCORE = {"B": 77.9, "C": 64.9, "F": 10.0}
CAPS = {
    "min_starts_last6": 5,  # below: max C
    "max_team_xgc": 1.8,  # GK/DEF at or above: max C
    "min_minutes_per_game": 70,  # MID/FWD below: max B
    "min_team_xg": 1.15,  # MID/FWD weak-attack cliff: max B
    "doubt_chance": 50,  # chance of playing at or below: max C (judgement, not tested)
}
WARN = {
    "team_xgc": 1.6,
    "team_xgc_rise": 0.25,
    "team_xg_low": 1.25,
    "form": {"DEF": 3.0, "MID": 4.0, "FWD": 4.0},
    "threat": {"MID": 20.0, "FWD": 26.0},
}
PENALTY_XG = 0.79
LAST_BOOKING_GW = 19  # a 5th yellow up to here is a one-match ban
MIN_LAST6_MINUTES = 180
MIN_SEASON_MINUTES = 360
# Average points over the NEXT five gameweeks by grade: 2023-24 to 2025-26, xP stand-in.
EVIDENCE = {
    "S": (18.5, 17.3, 23.9, 23.7),
    "A": (17.2, 15.4, 19.2, 19.5),
    "B": (16.5, 14.2, 16.9, 18.9),
    "C": (14.7, 12.1, 14.6, 16.3),
    "D": (12.1, 10.5, 11.6, 14.6),
    "E": (10.5, 8.1, 10.1, 13.4),
    "F": (8.3, 6.2, 7.9, 10.4),
}

Row = dict[str, Any]


# --------------------------------------------------------------------------- pure scoring


def percentiles(values: list[float]) -> list[float]:
    """Mid-rank percentile (0-100) of each value; ties share the same percentile."""
    n = len(values)
    order = sorted(values)
    first: dict[float, int] = {}
    count: dict[float, int] = defaultdict(int)
    for i, v in enumerate(order):
        first.setdefault(v, i)
        count[v] += 1
    return [100.0 * (first[v] + count[v] / 2.0) / n for v in values]


def one_dp(x: float) -> str:
    """One decimal, halves rounded up as Excel does (1.25 -> 1.3)."""
    return f"{x + 1e-9:.1f}"


def grade_for(score: float) -> str:
    return next(g for g, floor in GRADE_FLOORS if score >= floor)


def weighted_score(
    pcts: dict[str, float], pos: str, weights_map: dict[str, dict[str, int]] = WEIGHTS
) -> float:
    w = weights_map[pos]
    return sum(pcts[k] * v for k, v in w.items()) / sum(w.values())


def caps_for(p: Row) -> list[tuple[str, str]]:
    """(max grade, reason) for every filter the player fails."""
    out: list[tuple[str, str]] = []
    if p["is_out"]:
        out.append(("F", p["news"] or "Not available"))
    elif p["chance"] is not None and p["chance"] <= CAPS["doubt_chance"]:
        out.append(("C", f"{p['chance']}% chance of playing"))
    if p["starts6"] < CAPS["min_starts_last6"]:
        out.append(("C", f"Started {p['starts6']} of last 6"))
    if p["pos"] in ("GK", "DEF") and p["team_xgc6"] >= CAPS["max_team_xgc"]:
        out.append(("C", f"Leaky defence (xGC {p['team_xgc6']:.2f})"))
    if p["pos"] in ("MID", "FWD") and p["mpg6"] < CAPS["min_minutes_per_game"]:
        out.append(("B", f"{p['mpg6']:.0f} min per game"))
    if p["pos"] in ("MID", "FWD") and p["team_xg_blend"] < CAPS["min_team_xg"]:
        out.append(("B", f"Weak team attack (xG {p['team_xg_blend']:.2f})"))
    return out


def warnings_for(p: Row, next_gw: int) -> list[str]:
    out: list[str] = []
    pos = p["pos"]
    if pos in ("GK", "DEF"):
        if WARN["team_xgc"] <= p["team_xgc6"] < CAPS["max_team_xgc"]:
            out.append(f"Shaky defence (xGC {p['team_xgc6']:.2f})")
        if p["team_xgc_trend"] is not None and p["team_xgc_trend"] >= WARN["team_xgc_rise"]:
            out.append(f"Defence getting worse ({p['team_xgc_trend']:+.2f})")
    if pos in ("MID", "FWD") and CAPS["min_team_xg"] <= p["team_xg_blend"] < WARN["team_xg_low"]:
        out.append(f"Weak team attack (xG {p['team_xg_blend']:.2f})")
    if pos in WARN["form"] and p["form4"] < WARN["form"][pos]:
        out.append(f"Low form ({one_dp(p['form4'])})")
    if pos in WARN["threat"] and p["threat90"] < WARN["threat"][pos]:
        out.append(f"Low threat ({p['threat90']:.0f})")
    if p["yellows"] == 4 and next_gw <= LAST_BOOKING_GW:
        out.append("4 yellows")
    if p["chance"] is not None and CAPS["doubt_chance"] < p["chance"] < 100 and not p["is_out"]:
        out.append(f"{p['chance']}% chance of playing")
    return out


def score_position(
    rows: list[Row], next_gw: int, weights_map: dict[str, dict[str, int]] = WEIGHTS
) -> list[Row]:
    """Attach percentiles, caps, warnings, score and grade; best first."""
    if not rows:
        return []
    pos = rows[0]["pos"]
    base_signals = {
        "xp": [r["xp_total"] for r in rows],
        "opp": [r.get("opp_matchup_raw", 0.0) for r in rows],
        "threat": [r["threat90"] for r in rows],
        "npxg": [r["npxg90"] for r in rows],
        "xa": [r["xa90"] for r in rows],
        "creativity": [r["creativity90"] for r in rows],
        "goal_fin_raw": [r["goal_fin_raw"] for r in rows],
        "assist_fin_raw": [r["assist_fin_raw"] for r in rows],
        "team_att": [r["team_att_blend"] for r in rows],
        "team_def": [-r["team_def_blend"] for r in rows],
        "dc_blend": [r["dc90_blend"] for r in rows],
        "dc_hit": [r["dc_hit_pct"] for r in rows],
        "save_shrunk": [r["save_pct_shrunk"] for r in rows],
        "gk_prevent": [r["gk_prevent_raw"] for r in rows],
        "minutes": [r["mpg6"] + 5 * r["starts6"] for r in rows],
        "form": [r["form4"] for r in rows],
    }
    # Rounding keeps float noise from splitting players who are really tied.
    bp = {k: percentiles([round(x, 4) for x in v]) for k, v in base_signals.items()}
    pct: dict[str, list[float]] = {
        "xp": bp["xp"],
        "opp": bp["opp"],
        "goal_opp": [0.65 * bp["npxg"][i] + 0.35 * bp["threat"][i] for i in range(len(rows))],
        "goal_fin": [
            min(bp["goal_fin_raw"][i], 50.0)
            if rows[i]["xg_season"] < FIN_GOAL_GATE_XG
            else bp["goal_fin_raw"][i]
            for i in range(len(rows))
        ],
        "assist_opp": [0.60 * bp["xa"][i] + 0.40 * bp["creativity"][i] for i in range(len(rows))],
        "assist_fin": [
            min(bp["assist_fin_raw"][i], 50.0)
            if rows[i]["xa_season"] < FIN_ASSIST_GATE_XA
            else bp["assist_fin_raw"][i]
            for i in range(len(rows))
        ],
        "team_att": bp["team_att"],
        "team_def": bp["team_def"],
        "dc": [0.50 * bp["dc_blend"][i] + 0.50 * bp["dc_hit"][i] for i in range(len(rows))],
        "shot_stop": [
            0.50 * bp["save_shrunk"][i] + 0.50 * bp["gk_prevent"][i] for i in range(len(rows))
        ],
        "minutes": bp["minutes"],
        "form": bp["form"],
    }
    for i, r in enumerate(rows):
        r["pct"] = {k: round(pct[k][i], 4) for k in COMPONENTS}
        r["goal_fin_pct"] = round(pct["goal_fin"][i], 1)
        r["assist_fin_pct"] = round(pct["assist_fin"][i], 1)
        r["shot_stop_pct"] = round(pct["shot_stop"][i], 1)
        r["opp_pct"] = round(pct["opp"][i], 1)
        r["raw_score"] = round(weighted_score(r["pct"], pos, weights_map), 1)
        caps = caps_for(r)
        r["score"] = min([r["raw_score"], *(MAX_SCORE[g] for g, _ in caps)])
        r["grade"] = grade_for(r["score"])
        r["cap_reasons"] = [reason for _, reason in caps]
        r["warnings"] = warnings_for(r, next_gw)
    rows.sort(key=lambda r: (-r["score"], -r["raw_score"], -r["xp_total"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def flag_model_disagreement(
    rows: list[Row], next_gw: int, weights_map: dict[str, dict[str, int]] = WEIGHTS
) -> None:
    """Warn where the shadow model's xP would move the grade by two or more letters."""
    if any(r["shadow_xp"] is None for r in rows):
        return
    order = [g for g, _ in GRADE_FLOORS]
    alt = score_position([{**r, "xp_total": r["shadow_xp"]} for r in rows], next_gw, weights_map)
    shadow_grade = {r["code"]: r["grade"] for r in alt}
    for r in rows:
        other = shadow_grade[r["code"]]
        if abs(order.index(other) - order.index(r["grade"])) >= 2:
            r["warnings"].append(f"Models disagree (shadow grade {other})")


# --------------------------------------------------------------------------- features


def per90(rows: list[Row], key: str) -> float:
    mins = sum(r["minutes"] for r in rows)
    return 90.0 * sum(r[key] for r in rows) / mins if mins else 0.0


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def normalise_history(
    raw: list[dict[str, Any]],
    code: int,
    fixtures: dict[int, dict[str, Any]],
    pen_goals: dict[tuple[int, int], int],
) -> list[Row]:
    """Completed fixture rows, oldest first, with penalties taken out of xG."""
    out: list[Row] = []
    for h in raw:
        fx = fixtures.get(h["fixture"])
        if not fx or not (fx["finished"] or fx["finished_provisional"]):
            continue
        xg = float(h["expected_goals"])
        pens = pen_goals.get((h["fixture"], code), 0) + int(h["penalties_missed"])
        out.append(
            {
                "gw": h["round"],
                "fixture": h["fixture"],
                "team": fx["team_h"] if h["was_home"] else fx["team_a"],
                "minutes": h["minutes"],
                "starts": h["starts"],
                "points": h["total_points"],
                "xg": xg,
                "npxg": max(0.0, xg - PENALTY_XG * pens),
                "pens": pens,
                "goals": h["goals_scored"],
                "assists": h["assists"],
                "saves": h["saves"],
                "goals_conceded": h["goals_conceded"],
                "xgc": float(h["expected_goals_conceded"]),
                "xa": float(h["expected_assists"]),
                "threat": float(h["threat"]),
                "creativity": float(h["creativity"]),
                "dc": h["defensive_contribution"],
                # Threat and creativity can still be blank until FPL finalises the match.
                "ict_final": bool(fx["finished"]),
            }
        )
    out.sort(key=lambda r: (r["gw"], r["fixture"]))
    return out


def team_xgc_table(
    histories: dict[int, list[Row]], fixtures: dict[int, dict[str, Any]]
) -> dict[int, Row]:
    """Team defence (50/50 GC + xGC) and attack (50/50 goals + xG; plus pure Team xG)."""
    xg: dict[tuple[int, int], float] = defaultdict(float)
    for rows in histories.values():
        for r in rows:
            xg[(r["fixture"], r["team"])] += r["xg"]
    conceded_xg: dict[int, list[tuple[int, int, float]]] = defaultdict(list)
    conceded_g: dict[int, list[tuple[int, int, float]]] = defaultdict(list)
    attack: dict[int, list[tuple[int, int, float]]] = defaultdict(list)
    attack_xg: dict[int, list[tuple[int, int, float]]] = defaultdict(list)
    for f in fixtures.values():
        if not (f["finished"] or f["finished_provisional"]):
            continue
        h_score, a_score = f.get("team_h_score"), f.get("team_a_score")
        for team, opp, goals_for, goals_ag in (
            (f["team_h"], f["team_a"], h_score, a_score),
            (f["team_a"], f["team_h"], a_score, h_score),
        ):
            opp_xg = xg[(f["id"], opp)]
            own_xg = xg[(f["id"], team)]
            conceded_xg[team].append((f["event"], f["id"], opp_xg))
            ga = float(goals_ag) if goals_ag is not None else opp_xg
            conceded_g[team].append((f["event"], f["id"], ga))
            gf = float(goals_for) if goals_for is not None else own_xg
            attack[team].append((f["event"], f["id"], 0.5 * gf + 0.5 * own_xg))
            attack_xg[team].append((f["event"], f["id"], own_xg))
    out: dict[int, Row] = {}
    for team, seq in conceded_xg.items():
        v = [x for _, _, x in sorted(seq)]
        gc_v = [x for _, _, x in sorted(conceded_g[team])]
        early = v[:-5]
        att_v = [x for _, _, x in sorted(attack[team])]
        xg_v = [x for _, _, x in sorted(attack_xg[team])]
        xgc6, xgc_s = mean(v[-6:]), mean(v)
        gc6, gc_s = mean(gc_v[-6:]), mean(gc_v)
        att6, att_s = mean(att_v[-6:]), mean(att_v)
        xg6, xg_s = mean(xg_v[-6:]), mean(xg_v)
        att_early = att_v[:-5]
        out[team] = {
            "last6": xgc6,
            "season": xgc_s,
            "trend": mean(v[-5:]) - mean(early) if len(early) >= 4 else None,
            "gc6": gc6,
            "gc_season": gc_s,
            "def_blend": 0.5 * (0.65 * gc6 + 0.35 * gc_s) + 0.5 * (0.65 * xgc6 + 0.35 * xgc_s),
            "att6": att6,
            "att_season": att_s,
            "att_blend": 0.65 * att6 + 0.35 * att_s,
            "att_trend": mean(att_v[-5:]) - mean(att_early) if len(att_early) >= 4 else None,
            "xg6": xg6,
            "xg_season": xg_s,
            "xg_blend": 0.65 * xg6 + 0.35 * xg_s,
        }
    return out


def player_features(
    rows: list[Row], pos: str, career: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
) -> Row | None:
    """Last-6 and season measures, or None when there is too little football to judge.

    Players returning from injury with >= MIN_SEASON_MINUTES this season who started or
    played >= 45 minutes in the latest match are kept rather than dropped; their per-90
    rates use their last 6 appeared matches while starts6/mpg6 stay on the last 6 GWs.
    """
    l6 = rows[-6:]
    l6_mins = sum(r["minutes"] for r in l6)
    season_mins = sum(r["minutes"] for r in rows)
    returning = (
        l6_mins < MIN_LAST6_MINUTES
        and season_mins >= MIN_SEASON_MINUTES
        and bool(rows)
        and (rows[-1]["starts"] >= 1 or rows[-1]["minutes"] >= 45)
    )
    if (
        len(rows) < 5
        or season_mins < MIN_SEASON_MINUTES
        or (l6_mins < MIN_LAST6_MINUTES and not returning)
    ):
        return None
    rate_window = [r for r in rows if r["minutes"] > 0][-6:] if returning else l6
    goal, assist = GOAL_ASSIST_POINTS[pos]
    ict = [r for r in rate_window if r["ict_final"]]
    if sum(r["minutes"] for r in ict) < 90:
        ict = [r for r in rows if r["ict_final"] and r["minutes"] > 0][-6:]
    hg, hxg, ha, hxa = career
    g_s = float(sum(r["goals"] for r in rows))
    xg_s = float(sum(r["xg"] for r in rows))
    a_s = float(sum(r["assists"] for r in rows))
    xa_s = float(sum(r["xa"] for r in rows))
    goal_fin_raw = 0.50 * (((hg + g_s) - (hxg + xg_s)) / (hxg + xg_s + 12.0)) + 0.50 * (
        (g_s - xg_s) / (xg_s + 6.0)
    )
    assist_fin_raw = 0.50 * (((ha + a_s) - (hxa + xa_s)) / (hxa + xa_s + 10.0)) + 0.50 * (
        (a_s - xa_s) / (xa_s + 4.0)
    )
    dc90 = per90(rate_window, "dc")
    dc90_season = per90(rows, "dc")
    st60 = [r for r in rows if r["minutes"] >= 60]
    dc_hit_pct = 100.0 * sum(1 for r in st60 if r["dc"] >= 10) / len(st60) if st60 else 0.0
    saves_s = float(sum(r["saves"] for r in rows))
    gc_s = float(sum(r["goals_conceded"] for r in rows))
    xgc_s = float(sum(r["xgc"] for r in rows))
    save_pct = 100.0 * saves_s / (saves_s + gc_s) if (saves_s + gc_s) > 0 else 0.0
    save_pct_shrunk = (saves_s + 21.0) / (saves_s + gc_s + 30.0)
    gk_prevent_raw = (xgc_s - gc_s) / (xgc_s + 10.0)
    return {
        "starts6": sum(r["starts"] for r in l6),
        "mpg6": l6_mins / len(l6),
        "form4": mean([r["points"] for r in rows[-4:]]),
        "threat90": per90(ict, "threat"),
        "creativity90": per90(ict, "creativity"),
        "xg90": per90(rate_window, "xg"),
        "npxg90": per90(rate_window, "npxg"),
        "xa90": per90(rate_window, "xa"),
        "xgi90": per90(rate_window, "xg") + per90(rate_window, "xa"),
        "dc90": dc90,
        "dc90_blend": 0.5 * dc90 + 0.5 * dc90_season,
        "dc_hit_pct": round(dc_hit_pct, 1),
        "saves_season": int(saves_s),
        "save_pct": round(save_pct, 1),
        "save_pct_shrunk": save_pct_shrunk,
        "gk_prevent_raw": gk_prevent_raw,
        "pens6": sum(r["pens"] for r in rate_window),
        "npxgi_pts6": goal * per90(rate_window, "npxg") + assist * per90(rate_window, "xa"),
        "npxgi_pts_season": goal * per90(rows, "npxg") + assist * per90(rows, "xa"),
        "goals_season": int(g_s),
        "xg_season": round(xg_s, 2),
        "assists_season": int(a_s),
        "xa_season": round(xa_s, 2),
        "goals_all": int(hg + g_s),
        "xg_all": round(hxg + xg_s, 1),
        "goal_fin_raw": goal_fin_raw,
        "assist_fin_raw": assist_fin_raw,
        "returning_note": (
            f"Returning ({l6_mins} min in last 6; per-90 from last {len(rate_window)} played)"
            if returning
            else ""
        ),
    }


# --------------------------------------------------------------------------- inputs


async def _fetch_all(paths: list[str], concurrency: int) -> dict[str, Any]:
    import httpx

    sem = asyncio.Semaphore(concurrency)
    out: dict[str, Any] = {}
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=20.0) as client:

        async def one(path: str) -> None:
            async with sem:
                for attempt in range(4):
                    try:
                        r = await client.get(f"{FPL_BASE}/{path}/")
                        r.raise_for_status()
                        out[path] = r.json()
                        return
                    except (httpx.HTTPError, ValueError):
                        await asyncio.sleep(1.0 * (attempt + 1))

        await asyncio.gather(*(one(p) for p in paths))
    missing = [p for p in paths if p not in out]
    if missing:
        # A missing player would silently distort team xGC and every percentile.
        raise SystemExit(
            f"FPL API failed for {len(missing)} of {len(paths)} pages, e.g. {missing[:3]}"
        )
    return out


def fetch_all(paths: list[str], concurrency: int) -> dict[str, Any]:
    return asyncio.run(_fetch_all(paths, concurrency))


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_forecast(
    single_gw: int | None = None,
) -> tuple[dict[str, Any], dict[int, Row], dict[int, float]]:
    """Latest run, its per-player gameweek xP, and total xP from its shadow run if published."""
    run = read_json(DATA_DIR / "summary.json")["latest_run"]
    players = read_json(DATA_DIR / "players.json")["players"]
    main: dict[int, Row] = {}
    shadow: dict[int, float] = {}
    shadow_ids = {
        p["run_id"] for p in players if p["as_of"] == run["as_of"] and p["run_id"] != run["run_id"]
    }
    if single_gw is not None and not (run["gw_from"] <= single_gw <= run["gw_to"]):
        raise SystemExit(
            f"--gw {single_gw} is outside published horizon GW{run['gw_from']}-GW{run['gw_to']}"
        )
    gws = [single_gw] if single_gw is not None else list(range(run["gw_from"], run["gw_to"] + 1))
    for p in players:
        if p["run_id"] == run["run_id"]:
            by_gw = dict.fromkeys(gws, 0.0)
            opponents: list[str] = []
            matchups: list[tuple[str, bool]] = []
            for f in sorted(p["fixtures"], key=lambda f: f["kickoff_time"]):
                if single_gw is not None and f["gw"] != single_gw:
                    continue
                by_gw[f["gw"]] += f["expected_points"] or 0.0
                opponents.append(f"{f['opponent_short_name']}({'H' if f['was_home'] else 'A'})")
                matchups.append((f["opponent_short_name"], bool(f["was_home"])))
            main[p["code"]] = {
                "by_gw": by_gw,
                "next": " ".join(opponents) or "BLANK",
                "matchups": matchups,
            }
        elif len(shadow_ids) == 1 and p["run_id"] in shadow_ids:
            shadow[p["code"]] = sum(
                f["expected_points"] or 0.0
                for f in p["fixtures"]
                if single_gw is None or f["gw"] == single_gw
            )
    return run, main, shadow


def load_penalties(path: Path | None) -> tuple[dict[tuple[int, int], int], set[int], str]:
    """Scored penalties by (fixture, player code), the fixtures checked, and the file used."""
    paths = [path] if path else sorted(WORKSPACE.glob(PENALTY_GLOB))
    audits = [(d["as_of"], p, d) for p in paths if "fixtures" in (d := read_json(p))]
    if not audits:
        return {}, set(), "none found: npxG equals xG"
    _, used, audit = max(audits, key=lambda a: a[0])
    goals: dict[tuple[int, int], int] = {}
    for f in audit["fixtures"]:
        for side in f["sides"]:
            for code, n in (side["verified_penalty_goals"] or {}).items():
                goals[(f["fixture"], int(code))] = n
    return goals, {f["fixture"] for f in audit["fixtures"]}, str(used.relative_to(WORKSPACE))


def load_match_data() -> tuple[dict[int, list[str]], set[tuple[int, int]]]:
    """Opta position for each start this season, oldest first, and the (fixture, team code)
    sides whose goals all came from open play, so none can have been a penalty."""
    sdp = read_json(SDP_PATH)
    roles: dict[int, list[tuple[int, int, str]]] = defaultdict(list)
    for r in sdp["player_matches"]:
        if r["season"] == SEASON and r["provider_position"] and (r["fpl"] or {}).get("starts"):
            roles[r["code"]].append((r["gw"], r["fixture"], r["provider_position"]))
    open_play_only: set[tuple[int, int]] = set()
    for r in sdp["team_matches"]:
        stats = r["sdp"] or {}
        goals, open_play = stats.get("goals"), stats.get("open_play_goals")
        if r["season"] == SEASON and goals is not None and goals == open_play:
            open_play_only.add((r["fixture"], r["team_code"]))
    return {c: [p for _, _, p in sorted(v)] for c, v in roles.items()}, open_play_only


def load_career_finishing(
    db_path: Path | None,
) -> tuple[dict[int, tuple[float, float, float, float]], str]:
    """Prior-season (2022-26) goals, xG, assists and xA per permanent player code."""
    candidates = [db_path] if db_path else list(CAREER_DB_CANDIDATES)
    target = next((p for p in candidates if p and p.exists()), None)
    if target is None:
        return {}, "none found: current-season finishing only"
    import duckdb

    placeholders = ", ".join("?" for _ in CAREER_SEASONS)
    con = duckdb.connect(str(target), read_only=True)
    try:
        rows = con.execute(
            f"""
            SELECT code,
                   COALESCE(SUM(goals_scored), 0),
                   COALESCE(SUM(expected_goals), 0),
                   COALESCE(SUM(assists), 0),
                   COALESCE(SUM(expected_assists), 0)
            FROM mart_fact_player_fixture
            WHERE season IN ({placeholders})
            GROUP BY code
            """,
            list(CAREER_SEASONS),
        ).fetchall()
    finally:
        con.close()
    out = {
        int(c): (float(g), float(xg), float(a), float(xa))
        for c, g, xg, a, xa in rows
        if c is not None
    }
    try:
        label = str(target.relative_to(WORKSPACE))
    except ValueError:
        label = str(target)
    return out, f"{label} ({CAREER_SEASONS[0]}..{CAREER_SEASONS[-1]}, {len(out)} players)"


def parse_squad(text: str, elements: list[dict[str, Any]], teams: dict[int, str]) -> list[int]:
    """Player codes from 'Name' or 'Name:CLUB' entries; unknown or ambiguous names stop the run."""
    codes: list[int] = []
    for item in filter(None, (s.strip() for s in text.split(","))):
        name, _, club = item.partition(":")
        hits = [
            e
            for e in elements
            if e["web_name"].casefold() == name.casefold()
            and (not club or teams[e["team"]].casefold() == club.casefold())
        ]
        if len(hits) != 1:
            options = ", ".join(f"{e['web_name']}:{teams[e['team']]}" for e in hits) or "no match"
            raise SystemExit(f"Squad name {item!r} is not unique: {options}")
        codes.append(hits[0]["code"])
    return codes


# --------------------------------------------------------------------------- report


def role_note(pos: str, roles: list[str], threat: float, mid_threat: float) -> str:
    last = roles[-6:]
    if pos == "DEF":
        n = sum(r in ("Midfielder", "Forward") for r in last)
        if n >= 4:
            kind = "with midfield-level threat" if threat >= mid_threat else "but low threat"
            return f"OOP {n}/{len(last)}, {kind}"
    if pos == "MID":
        n = sum(r == "Forward" for r in last)
        if n >= 3:
            return f"Up front {n}/{len(last)}"
    return ""


def build_report(args: argparse.Namespace) -> dict[str, Any]:
    single_gw: int | None = args.gw
    weights_map = WEIGHTS_SINGLE_GW if single_gw is not None else WEIGHTS
    print("[1/3] Forecast, penalty record, career clinicality and on-pitch roles")
    run, forecast, shadow = load_forecast(single_gw)
    pen_goals, pen_checked, pen_source = load_penalties(args.penalties)
    career_fin, career_source = load_career_finishing(args.career_db)
    roles, open_play_only = load_match_data()

    print("[2/3] Live FPL data")
    top = fetch_all(["bootstrap-static", "fixtures"], 2)
    boot = top["bootstrap-static"]
    fixtures = {f["id"]: f for f in top["fixtures"]}
    teams = {t["id"]: t["short_name"] for t in boot["teams"]}
    team_codes = {t["id"]: t["code"] for t in boot["teams"]}
    elements = [e for e in boot["elements"] if e["element_type"] in POS_BY_TYPE]
    next_gw = next((e["id"] for e in boot["events"] if e["is_next"]), None)
    if next_gw != run["gw_from"]:
        print(f"      WARNING: forecast starts at GW{run['gw_from']} but the next GW is {next_gw}")
    squad = parse_squad(args.squad, elements, teams) if args.squad else []
    played = [e for e in elements if e["minutes"] > 0]
    pages = fetch_all([f"element-summary/{e['id']}" for e in played], args.concurrency)
    histories = {
        e["code"]: normalise_history(
            pages[f"element-summary/{e['id']}"]["history"], e["code"], fixtures, pen_goals
        )
        for e in played
    }
    team_xgc = team_xgc_table(histories, fixtures)
    team_by_short = {short: tid for tid, short in teams.items()}
    unchecked = {
        f["id"]
        for f in fixtures.values()
        if (f["finished"] or f["finished_provisional"]) and f["id"] not in pen_checked
    }

    print("[3/3] Grading")
    by_pos: dict[str, list[Row]] = {p: [] for p in POSITIONS}
    for e in played:
        code, pos = e["code"], POS_BY_TYPE[e["element_type"]]
        feats = player_features(histories[code], pos, career_fin.get(code, (0.0, 0.0, 0.0, 0.0)))
        if feats is None or code not in forecast:
            continue
        fc, tx = forecast[code], team_xgc[e["team"]]
        # Opponent matchup score for single-GW Free Hit mode (higher = easier matchup).
        opp_raw = 0.0
        if single_gw is not None:
            m_list = fc.get("matchups", [])
            if not m_list:
                opp_raw = -9.9
            elif pos in ("MID", "FWD"):
                opp_raw = sum(
                    team_xgc[team_by_short[opp_s]]["def_blend"] * (1.10 if home else 0.90)
                    for opp_s, home in m_list
                    if opp_s in team_by_short and team_by_short[opp_s] in team_xgc
                )
            else:
                opp_raw = sum(
                    (2.5 - team_xgc[team_by_short[opp_s]]["att_blend"] * (0.90 if home else 1.10))
                    for opp_s, home in m_list
                    if opp_s in team_by_short and team_by_short[opp_s] in team_xgc
                )
        maybe_pens = [
            f"GW{r['gw']}"
            for r in histories[code][-6:]
            if r["fixture"] in unchecked
            and r["goals"]
            and r["npxg"] >= PENALTY_XG
            and (r["fixture"], team_codes[r["team"]]) not in open_play_only
        ]
        by_pos[pos].append(
            {
                "code": code,
                "name": e["web_name"],
                "club": teams[e["team"]],
                "pos": pos,
                "price": e["now_cost"] / 10,
                "owned_pct": float(e["selected_by_percent"]),
                "xp_total": sum(fc["by_gw"].values()),
                "xp_by_gw": {str(k): round(v, 2) for k, v in fc["by_gw"].items()},
                "shadow_xp": round(shadow[code], 2) if code in shadow else None,
                "next": fc["next"],
                "opp_matchup_raw": opp_raw,
                "team_xgc6": tx["last6"],
                "team_xgc_season": tx["season"],
                "team_xgc_trend": tx["trend"],
                "team_def_blend": tx["def_blend"],
                "team_att6": tx["att6"],
                "team_att_season": tx["att_season"],
                "team_att_blend": tx["att_blend"],
                "team_att_trend": tx["att_trend"],
                "team_xg_blend": tx["xg_blend"],
                "yellows": e["yellow_cards"],
                "chance": e["chance_of_playing_next_round"],
                "is_out": e["status"] in ("i", "s", "u", "n")
                or e["chance_of_playing_next_round"] == 0,
                "news": e["news"],
                "in_squad": code in squad,
                "penalty_note": f"Possible penalty in {', '.join(maybe_pens)}"
                if maybe_pens
                else "",
                **feats,
            }
        )
    mid_threat = statistics.median(
        r["threat90"] for r in by_pos["MID"] if r["starts6"] >= 4 and not r["is_out"]
    )
    gw_ref = single_gw if single_gw is not None else run["gw_from"]
    for pos in POSITIONS:
        by_pos[pos] = score_position(by_pos[pos], gw_ref, weights_map)
        flag_model_disagreement(by_pos[pos], gw_ref, weights_map)
        for r in by_pos[pos]:
            r["role"] = role_note(pos, roles.get(r["code"], []), r["threat90"], mid_threat)
            for k, v in r.items():
                if isinstance(v, float):
                    r[k] = round(v, 4)
    graded = {r["code"] for rows in by_pos.values() for r in rows}
    ungraded = [
        {"name": e["web_name"], "club": teams[e["team"]], "pos": POS_BY_TYPE[e["element_type"]]}
        for e in elements
        if e["code"] in squad and e["code"] not in graded
    ]
    done = [f for f in fixtures.values() if f["finished"] or f["finished_provisional"]]
    return {
        "meta": {
            "version": "v4",
            "mode": f"single_gw_{single_gw}" if single_gw is not None else "horizon_5gw",
            "single_gw": single_gw,
            "run_id": run["run_id"],
            "forecast_as_of": run["as_of"],
            "gw_from": single_gw if single_gw is not None else run["gw_from"],
            "gw_to": single_gw if single_gw is not None else run["gw_to"],
            "results_through_gw": max(f["event"] for f in done),
            "graded_players": len(graded),
            "midfield_median_threat": round(mid_threat, 1),
            "penalty_source": pen_source,
            "penalty_unchecked_fixtures": len(unchecked),
            "career_finishing_source": career_source,
            "weights": weights_map,
        },
        "by_pos": by_pos,
        "squad_ungraded": ungraded,
    }


def notes(r: Row) -> str:
    parts = [f"FAILS: {', '.join(r['cap_reasons'])}"] if r["cap_reasons"] else []
    parts += r["warnings"]
    parts += [x for x in (r.get("returning_note", ""), r["role"], r["penalty_note"]) if x]
    return "; ".join(parts)


def squad_rows(report: dict[str, Any]) -> list[Row]:
    rows = [r for pos in POSITIONS for r in report["by_pos"][pos] if r["in_squad"]]
    return sorted(rows, key=lambda r: -r["score"])


def filtered_out(report: dict[str, Any]) -> list[Row]:
    """Players xP rates in the top 15% of their position who still end at C or below."""
    rows = [
        r
        for pos in POSITIONS
        for r in report["by_pos"][pos]
        if r["pct"]["xp"] >= 85 and r["score"] < 65 and r["cap_reasons"]
    ]
    return sorted(rows, key=lambda r: -r["raw_score"])


def write_markdown(report: dict[str, Any], path: Path) -> None:
    m = report["meta"]

    def table(rows: list[Row]) -> list[str]:
        out = [
            "| # | Grade | Score | Player | Club | £m | xP | Threat | npxG | xA | Form | Starts "
            "| Notes |",
            "|---:|:-:|---:|---|---|---:|---:|---:|---:|---:|---:|:-:|---|",
        ]
        out += [
            f"| {r['rank']} | **{r['grade']}** | {r['score']:.1f} | {r['name']} | {r['club']} "
            f"| {r['price']:.1f} | {r['xp_total']:.1f} | {r['threat90']:.0f} | {r['npxg90']:.2f} "
            f"| {r['xa90']:.2f} | {one_dp(r['form4'])} | {r['starts6']}/6 | {notes(r)} |"
            for r in rows
        ]
        return out

    lines = [
        f"# The Comet scorecard V3: GW{m['gw_from']}-{m['gw_to']}",
        "",
        f"Forecast `{m['run_id'][:12]}`, results through GW{m['results_through_gw']}, "
        f"{m['graded_players']} players graded within their position.",
        "",
    ]
    squad = squad_rows(report)
    if squad:
        lines += ["## My squad", "", *table(squad), ""]
        for u in report["squad_ungraded"]:
            lines += [f"{u['name']} ({u['club']}): not graded, too few minutes.", ""]
    for pos in POSITIONS[::-1]:
        lines += [f"## {pos}", "", *table(report["by_pos"][pos][:15]), ""]
    lines += ["## High xP, held back by a filter", "", *table(filtered_out(report)), ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def render_excel(report: dict[str, Any], path: Path) -> None:
    import xlsxwriter
    from xlsxwriter.utility import xl_col_to_name

    m = report["meta"]
    weights_used = m.get("weights", WEIGHTS)
    gw_span = (
        f"GW{m['gw_from']}" if m["gw_from"] == m["gw_to"] else f"GW{m['gw_from']}-{m['gw_to']}"
    )
    gws = [str(g) for g in range(m["gw_from"], m["gw_to"] + 1)]
    wb = xlsxwriter.Workbook(str(path))
    base = {"font_name": "Arial", "font_size": 9, "valign": "vcenter"}

    def fmt(**kw: Any) -> Any:
        return wb.add_format({**base, **kw})

    title = fmt(bold=True, font_size=14)
    muted = fmt(font_color="#64748B")
    head = fmt(bold=True, font_color="#FFFFFF", bg_color="#1E293B", align="center", text_wrap=True)
    head_left = fmt(bold=True, font_color="#FFFFFF", bg_color="#1E293B", indent=1)
    text, center, bold = fmt(), fmt(align="center"), fmt(bold=True)
    grade_fmt = fmt(bold=True, align="center")
    squad_name = fmt(bold=True, bg_color="#DBEAFE")
    n0, n1, n2 = (fmt(num_format=f) for f in ("0", "0.0", "0.00"))
    trend = fmt(num_format="+0.00;-0.00;0.00")
    score_fmt = fmt(num_format="0.0", bold=True)
    note = fmt(indent=1)
    edit = fmt(font_color="#0000FF", bg_color="#FFFF99", align="center")
    wrap = fmt(text_wrap=True, valign="top")
    colours = {
        "S": ("#5B21B6", "#FFFFFF"),
        "A": ("#15803D", "#FFFFFF"),
        "B": ("#BBF7D0", "#14532D"),
        "C": ("#FEF08A", "#713F12"),
        "D": ("#FED7AA", "#7C2D12"),
        "E": ("#FECACA", "#7F1D1D"),
        "F": ("#B91C1C", "#FFFFFF"),
    }
    grade_colours = {
        g: wb.add_format({"bg_color": bg, "font_color": fg}) for g, (bg, fg) in colours.items()
    }

    def colour_grades(ws: Any, first: int, last: int, col: int) -> None:
        for g, f in grade_colours.items():
            ws.conditional_format(
                first,
                col,
                last,
                col,
                {"type": "cell", "criteria": "==", "value": f'"{g}"', "format": f},
            )

    summary = wb.add_worksheet("Summary")
    sheets = {pos: wb.add_worksheet(pos) for pos in ("MID", "FWD", "DEF", "GK")}
    settings = wb.add_worksheet("Settings")

    # ---- Settings: yellow cells drive every score and grade in the position sheets.
    w_end = xl_col_to_name(len(COMPONENTS))
    w_tot = xl_col_to_name(len(COMPONENTS) + 1)
    settings.set_column(0, 0, 34, text)
    settings.set_column(1, len(COMPONENTS) + 1, 11, text)
    settings.write(0, 0, "Settings", title)
    settings.write(
        1,
        0,
        "Edit the yellow cells: every score and grade updates. Then re-sort the sheets.",
        muted,
    )
    settings.write_row(3, 0, ["Weights (%)", *COMPONENT_LABELS.values(), "Total"], head)
    weight_row = {}
    for i, pos in enumerate(POSITIONS):
        row = 4 + i
        weight_row[pos] = row + 1
        settings.write(row, 0, pos, bold)
        for j, c in enumerate(COMPONENTS):
            settings.write_number(row, 1 + j, weights_used[pos].get(c, 0), edit)
        settings.write_formula(
            row,
            len(COMPONENTS) + 1,
            f"=SUM(B{row + 1}:{w_end}{row + 1})",
            center,
            sum(weights_used[pos].values()),
        )
    settings.write_row(10, 0, ["Filter", "Limit", "Max score"], head)
    cap_rows = [
        ("Fewest starts in last 6", CAPS["min_starts_last6"], MAX_SCORE["C"]),
        ("Team xGC limit, last 6 (GK, DEF)", CAPS["max_team_xgc"], MAX_SCORE["C"]),
        ("Fewest minutes per game (MID, FWD)", CAPS["min_minutes_per_game"], MAX_SCORE["B"]),
        ("Team xG floor, blend (MID, FWD)", CAPS["min_team_xg"], MAX_SCORE["B"]),
        ("Chance of playing, at or below (%)", CAPS["doubt_chance"], MAX_SCORE["C"]),
        ("Out: injured, suspended, unavailable", None, MAX_SCORE["F"]),
    ]
    for i, (label, limit, ceiling) in enumerate(cap_rows):
        settings.write(11 + i, 0, label, text)
        if limit is not None:
            settings.write_number(11 + i, 1, limit, edit)
        settings.write_number(11 + i, 2, ceiling, edit)
    settings.write_row(19, 0, ["Grade starts at score", "Grade"], head)
    for i, (g, floor) in enumerate(reversed(GRADE_FLOORS)):  # ascending, for MATCH
        settings.write_number(20 + i, 0, floor, edit)
        settings.write(20 + i, 1, g, grade_fmt)
    colour_grades(settings, 20, 26, 1)
    settings.write(29, 0, "Average points over the next 5 GWs, by grade", bold)
    settings.write_row(30, 0, ["Grade", *POSITIONS], head)
    for i, (g, vals) in enumerate(EVIDENCE.items()):
        settings.write(31 + i, 0, g, grade_fmt)
        settings.write_row(31 + i, 1, vals, n1)
    colour_grades(settings, 31, 37, 0)
    about = [
        "Source: 2023-24 to 2026-27 walk-forward validation under 2026-27 FPL rules. "
        "All four positions share a unified 50% xP + 50% Scouting architecture in 5-GW mode "
        "(and 55% xP + 10% Opp Matchup + 35% Scouting in --gw single-GW Free Hit mode).",
        "MID/FWD (20:12): xP 50%, Goal Opp 14% (65% npxG/90 + 35% Threat/90), Goal Fin 6% "
        "(50:50 shrunk Career+Season vs Season, gated <=50 if xG < 1.5), Assist Opp 8% "
        "(60% xA/90 + 40% Creativity/90), Assist Skill 4% (50:50 shrunk A-xA, gated <=50 if "
        "xA < 1.0), Team Att 6%, Minutes 4%, Form 8%; weak-attack cliff cap Team xG < 1.15 -> B.",
        "DEF: xP 50%, Team Def 18% (50/50 GC + xGC; 65% L6 + 35% season), Goal Opp 11%, "
        "Assist Opp 5%, DC 4% (50% DC/90 + 50% DC>=10 hit rate), Minutes 5%, Form 7%. "
        "GK: xP 50%, Team Def 22%, Shot-Stop 8% (50% Save% shrunk + 50% xGC-GC prevented), "
        "Minutes 10%, Form 10%.",
        f"Career clinicality source: {m.get('career_finishing_source', 'n/a')}. "
        "npxG removes 0.79 xG per penalty, scored or missed. Penalty record: "
        f"{m['penalty_source']}. Matches it does not cover yet: {m['penalty_unchecked_fixtures']}.",
        "'Models disagree' means the shadow model's xP would move the grade two or more letters. "
        "This workbook ranks players. It never changes the model's xP.",
    ]
    for i, line in enumerate(about):
        settings.merge_range(39 + i, 0, 39 + i, len(COMPONENTS) + 1, line, wrap)
        settings.set_row(39 + i, 42)
    settings.fit_to_pages(1, 1)

    # ---- Position sheets
    refs: dict[int, tuple[str, int]] = {}
    layout: dict[str, dict[str, int]] = {}
    for pos, ws in sheets.items():
        rows = report["by_pos"][pos]
        cols: list[tuple[str, str, float, Any]] = [
            ("rank", "#", 4, center),
            ("grade", "Grade", 6.5, grade_fmt),
            ("score", "Score", 7, score_fmt),
            ("name", "Player", 17, bold),
            ("club", "Club", 6, center),
            ("price", "£m", 6, n1),
            ("owned_pct", "Owned %", 8, n1),
            ("xp_total", f"xP {gw_span}", 9, fmt(num_format="0.0", bold=True)),
            *((f"gw{g}", f"GW{g}", 6.5, n1) for g in gws),
            ("shadow_xp", "Shadow xP", 8, n1),
            ("threat90", "Threat /90", 8, n0),
            ("npxg90", "npxG /90", 8, n2),
            ("xa90", "xA /90", 7, n2),
            ("xgi90", "xGI /90", 8, n2),
            ("creativity90", "Creativity /90", 9, n0),
            ("goals_season", "26/27 G", 7, n0),
            ("xg_season", "26/27 xG", 8, n2),
            ("goal_fin_pct", "Goal Fin %", 8, n0),
            ("assists_season", "26/27 A", 7, n0),
            ("xa_season", "26/27 xA", 8, n2),
            ("assist_fin_pct", "Ast Skill %", 8, n0),
            ("dc90", "DC /90", 7, n1),
            ("dc_hit_pct", "DC Hit %", 8, n0),
            ("save_pct", "Save %", 7, n1),
            ("shot_stop_pct", "Shot-Stop %", 9, n0),
            ("form4", "Form (last 4)", 8, n1),
            ("starts6", "Starts (last 6)", 8, n0),
            ("mpg6", "Min per game", 8, n0),
            ("team_def_blend", "Team Def", 8, n2),
            ("team_xgc6", "Team xGC", 8, n2),
            ("team_xgc_trend", "xGC trend", 8, trend),
            ("team_att_blend", "Team Att", 8, n2),
            ("team_xg_blend", "Team xG", 8, n2),
            ("team_att_trend", "Att trend", 8, trend),
            ("chance", "Chance %", 8, n0),
            ("out", "Out", 5, center),
            ("notes", "Limits and warnings", 66, note),
            ("next", "Fixtures", 40, text),
            *((f"p_{c}", f"{COMPONENT_LABELS[c]} pct", 9.5, n0) for c in COMPONENTS),
        ]
        ix = {key: i for i, (key, *_) in enumerate(cols)}
        layout[pos] = ix
        ws.write(0, 0, f"{pos}: {gw_span}", title)
        ws.write(
            1, 0, "Players in your squad are shaded blue. Weights and limits: Settings.", muted
        )
        ws.set_row(3, 28)
        for i, (_, label, width, f) in enumerate(cols):
            ws.set_column(i, i, width, f)
            ws.write(3, i, label, head)
        letter = {k: xl_col_to_name(i) for k, i in ix.items()}
        w = weight_row[pos]
        p0, p1 = letter[f"p_{COMPONENTS[0]}"], letter[f"p_{COMPONENTS[-1]}"]
        for i, r in enumerate(rows):
            y = 4 + i
            n = y + 1
            refs[r["code"]] = (pos, n)
            values: Row = {
                **r,
                **{f"gw{g}": r["xp_by_gw"][g] for g in gws},
                **{f"p_{c}": r["pct"][c] for c in COMPONENTS},
                "out": "Yes" if r["is_out"] else "",
                "notes": notes(r),
            }
            for key, _, _, f in cols:
                if key in ("grade", "score"):
                    continue
                v = values[key]
                if v is not None:
                    ws.write(y, ix[key], v, squad_name if key == "name" and r["in_squad"] else f)
            limits = [
                f"IF({letter['starts6']}{n}<Settings!$B$12,Settings!$C$12,100)",
                f'IF({letter["out"]}{n}="Yes",Settings!$C$17,100)',
                f'IF({letter["chance"]}{n}="",100,'
                f"IF({letter['chance']}{n}<=Settings!$B$16,Settings!$C$16,100))",
                *(
                    [f"IF({letter['team_xgc6']}{n}>=Settings!$B$13,Settings!$C$13,100)"]
                    if pos in ("GK", "DEF")
                    else [
                        f"IF({letter['mpg6']}{n}<Settings!$B$14,Settings!$C$14,100)",
                        f"IF({letter['team_xg_blend']}{n}<Settings!$B$15,Settings!$C$15,100)",
                    ]
                ),
            ]
            ws.write_formula(
                y,
                ix["score"],
                f"=MIN(ROUND(SUMPRODUCT(Settings!$B${w}:${w_end}${w},{p0}{n}:{p1}{n})/Settings!${w_tot}${w},1),"
                f"{','.join(limits)})",
                score_fmt,
                r["score"],
            )
            ws.write_formula(
                y,
                ix["grade"],
                f"=INDEX(Settings!$B$21:$B$27,MATCH({letter['score']}{n},Settings!$A$21:$A$27,1))",
                grade_fmt,
                r["grade"],
            )
        last = 3 + len(rows)
        colour_grades(ws, 4, last, ix["grade"])
        ws.autofilter(3, 0, last, len(cols) - 1)
        ws.freeze_panes(4, ix["name"] + 1)
        ws.set_landscape()
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(3)

    # ---- Summary: grades and scores link to the position sheets.
    summary.set_column(0, 0, 6, text)
    summary.set_column(1, 1, 7, text)
    summary.set_column(2, 2, 17, text)
    summary.set_column(3, 4, 6, text)
    summary.set_column(5, 9, 8, text)
    summary.set_column(10, 10, 70, text)
    summary.write(0, 0, f"The Comet scorecard V4: {gw_span}", title)
    summary.write(
        1,
        0,
        f"Forecast {m['run_id'][:12]}, results through GW{m['results_through_gw']}, "
        f"{m['graded_players']} players. Grades compare players within a position.",
        muted,
    )
    y = 3

    def block(label: str, rows: list[Row]) -> None:
        nonlocal y
        summary.write(y, 0, label, bold)
        y += 1
        names = ["Grade", "Score", "Player", "Pos", "Club", "£m", "xP", "Threat", "npxG", "Form"]
        summary.write_row(y, 0, names, head)
        summary.write(y, 10, "Limits and warnings", head_left)
        start = y + 1
        for r in rows:
            y += 1
            pos, n = refs[r["code"]]
            for col, key, f in ((0, "grade", grade_fmt), (1, "score", score_fmt)):
                ref = f"={pos}!{xl_col_to_name(layout[pos][key])}{n}"
                summary.write_formula(y, col, ref, f, r[key])
            summary.write(y, 2, r["name"], squad_name if r["in_squad"] else bold)
            summary.write(y, 3, r["pos"], center)
            summary.write(y, 4, r["club"], center)
            for col, key, f in (
                (5, "price", n1),
                (6, "xp_total", n1),
                (7, "threat90", n0),
                (8, "npxg90", n2),
                (9, "form4", n1),
            ):
                summary.write_number(y, col, r[key], f)
            summary.write(y, 10, notes(r), note)
        colour_grades(summary, start, y, 0)
        y += 2

    squad = squad_rows(report)
    if squad:
        block("My squad", squad)
        for u in report["squad_ungraded"]:
            summary.write(
                y - 1, 0, f"{u['name']} ({u['club']}): not graded, too few minutes", muted
            )
            y += 1
    for pos in ("MID", "FWD", "DEF", "GK"):
        block(f"Top {pos}", report["by_pos"][pos][:8])
    held = filtered_out(report)
    if held:
        block("High xP, held back by a filter", held)
    summary.freeze_panes(3, 0)
    summary.set_landscape()
    summary.fit_to_pages(1, 0)
    wb.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="The Comet player scorecard V3 (F-S grades)")
    parser.add_argument("--squad", default="", help='Your players: "Haaland,Gomez:BHA,..."')
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--penalties", type=Path, default=None, help="Penalty record to use")
    parser.add_argument(
        "--career-db",
        type=Path,
        default=None,
        help="DuckDB with 2022-26 mart_fact_player_fixture for career finishing",
    )
    parser.add_argument(
        "--gw",
        type=int,
        default=None,
        help="Single-GW Free Hit mode (uses that GW's xP + 10%% Opponent Matchup weight)",
    )
    parser.add_argument("--out-dir", type=Path, default=EXPORT_DIR)
    parser.add_argument("--render-excel-from-json", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.render_excel_from_json:
        src = args.render_excel_from_json
        render_excel(read_json(src), src.with_suffix(".xlsx"))
        return

    t0 = time.time()
    report = build_report(args)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"comet_scorecard_v3_gw{args.gw}" if args.gw is not None else "comet_scorecard_v3_latest"
    out = args.out_dir.resolve() / f"{stem}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    write_markdown(report, out.with_suffix(".md"))
    try:
        import xlsxwriter  # noqa: F401
    except ImportError:
        other = shutil.which("python")
        if not other or Path(other).resolve() == Path(sys.executable).resolve():
            raise SystemExit("Excel skipped: install xlsxwriter in the system Python") from None
        subprocess.run([other, __file__, "--render-excel-from-json", str(out)], check=True)
    else:
        render_excel(report, out.with_suffix(".xlsx"))
    for suffix in (".xlsx", ".md", ".json"):
        print(f"      {out.with_suffix(suffix)}")
    print(f"Done in {time.time() - t0:.0f}s: {report['meta']['graded_players']} players graded")


if __name__ == "__main__":
    main()
