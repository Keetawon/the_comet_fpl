"""Immediate post-match FULL-TIME FPL scores, BPS provisional/official bonus & top performers.

Renders:
- Standalone kickoff (1 match): 1080x1350 Hybrid Match MVP Podium (Top 3) + Home/Away Top Performers.
- Simultaneous kickoffs (2..10 matches): Multi-photo 1080x1350 album starting with a FULL-TIME ROUNDUP
  cover (every scoreline + each match's front-facing MVP) followed by per-match breakdown cards.

All scores, minutes, goals, assists, clean sheets, saves, defensive contribution (DC), BPS and bonus
come strictly from verified official FPL captures (fixtures + event-{gw}-live). Never invent stats.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import datetime
from math import dist
from pathlib import Path
from sqlite3 import Connection
from typing import TYPE_CHECKING

from PIL import Image, ImageColor, ImageDraw, ImageOps

from . import assets, captions
from .config import BKK
from .facebook import MAX_PHOTOS, FacebookPublisher, MockPublisher
from .recap import (
    CLUBS,
    DAYS_TH,
    LANCZOS,
    NEAREST,
    POS_MAP,
    _action_card_bg,
    _arcade_title,
    _crown,
    _footer,
    _header,
    _lerp_rgb,
    _metallic_bar,
    _paste_hero_with_aura,
    _resolve_player_sprite,
    _sparkle,
    _throne_aura,
    football_night_bkk,
)
from .render import BLACK, MONTHS, SKY, WHITE, Card, LayoutError, _comet
from .series import minutes
from .sources import instant

if TYPE_CHECKING:
    from .delivery import Delivery
    from .sources import Json


def _club_tones(home_code: int, away_code: int) -> tuple[str, str]:
    """Keep home club primary colour; switch away to alternate if hues clash."""
    left = CLUBS.get(str(home_code), ["#185df4"])[0]
    away_list = CLUBS.get(str(away_code), ["#18c98b", "#ffbd34"])
    right = away_list[0]
    alternate = away_list[1] if len(away_list) > 1 else "#ff9e2c"

    def diff(c1: str, c2: str) -> float:
        return dist(ImageColor.getrgb(c1)[:3], ImageColor.getrgb(c2)[:3])

    if diff(left, right) < 105 and diff(left, alternate) > diff(left, right):
        right = alternate
    return left, right


def provisional_bonus_from_bps(bps_by_element: dict[int, int]) -> dict[int, int]:
    """Compute official Premier League FPL bonus (+3 / +2 / +1) from fixture BPS with exact tie rules."""
    if not bps_by_element:
        return {}
    distinct = sorted(set(bps_by_element.values()), reverse=True)
    awarded: dict[int, int] = {}
    first = [eid for eid, val in bps_by_element.items() if val == distinct[0]]
    for eid in first:
        awarded[eid] = 3
    if len(first) == 1 and len(distinct) >= 2:
        second = [eid for eid, val in bps_by_element.items() if val == distinct[1]]
        for eid in second:
            awarded[eid] = 2
        if len(second) == 1 and len(distinct) >= 3:
            for eid, val in bps_by_element.items():
                if val == distinct[2]:
                    awarded[eid] = 1
    elif len(first) == 2 and len(distinct) >= 2:
        for eid, val in bps_by_element.items():
            if val == distinct[1]:
                awarded[eid] = 1
    return awarded


def _has_bps(fixture: Json) -> bool:
    return any(
        s.get("identifier") == "bps" and (s.get("h") or s.get("a"))
        for s in (fixture.get("stats") or [])
    )


def _player_tags(player: Json, *, include_bonus: bool = True) -> list[str]:
    st = player.get("stats") or {}
    pos = str(player["pos"])
    mins = int(st.get("minutes") or 0)
    tags: list[str] = []
    if g := int(st.get("goals_scored") or 0):
        tags.append(f"{g} ประตู")
    if a := int(st.get("assists") or 0):
        tags.append(f"{a} แอสซิสต์")
    if ps := int(st.get("penalties_saved") or 0):
        tags.append(f"เซฟโทษ {ps}")
    cs_earned = int(st.get("clean_sheets") or 0) > 0 or (
        pos in ("GK", "DEF")
        and player.get("conceded") == 0
        and (mins >= 60 or (mins == 0 and int(player["pts"]) >= 5))
    )
    if pos in ("GK", "DEF") and cs_earned:
        tags.append("คลีนชีต")
    if pos == "GK" and (sv := int(st.get("saves") or 0)) >= 3:
        tags.append(f"{sv} เซฟ")
    dc = int(st.get("defensive_contribution") or 0)
    if (pos == "DEF" and dc >= 10) or (pos in ("MID", "FWD") and dc >= 12):
        tags.append(f"เกมรับ +2 ({dc})")
    if og := int(st.get("own_goals") or 0):
        tags.append(f"ทำเข้าประตู {og}")
    if int(st.get("red_cards") or 0) > 0:
        tags.append("ใบแดง")
    elif int(st.get("yellow_cards") or 0) > 0 and not tags:
        tags.append("ใบเหลือง")
    if include_bonus and (b := int(st.get("bonus") or 0)) > 0:
        tags.append(f"+{b} โบนัส")
    if not tags:
        if mins > 0:
            tags.append(f"ลงเล่น {mins} นาที")
        else:
            tags.append(f"BPS {int(player.get('bps') or 0)}")
    return tags


def _fit_text(
    c: Card,
    candidates: list[str],
    x: int,
    y: int,
    w: int,
    h: int,
    size: int,
    color: str = WHITE,
    *,
    weight: str = "Bold",
    align: str = "center",
    outline: int = 0,
) -> None:
    for idx, label in enumerate(candidates):
        if not label:
            continue
        try:
            c.text(label, x, y, w, h, size, color, weight=weight, align=align, outline=outline)
            return
        except LayoutError:
            if idx == len(candidates) - 1:
                raise


def build_fulltime_match(official: Json, fixture_id: int) -> Json:
    """Extract per-match scoreline, official/provisional bonus & ranked performers for one fixture."""
    fixtures_all = official.get("fixtures") or []
    fixture = next((f for f in fixtures_all if int(f.get("id", -1)) == fixture_id), None)
    if fixture is None:
        raise ValueError(f"Unknown fixture {fixture_id}")
    if not (fixture.get("finished") or fixture.get("finished_provisional")):
        raise ValueError(f"Fixture {fixture_id} is not finished")
    hs, as_ = fixture.get("team_h_score"), fixture.get("team_a_score")
    if type(hs) is not int or type(as_) is not int or not fixture.get("kickoff_time"):
        raise ValueError(f"Fixture {fixture_id} lacks verified full-time score")

    gw = int(fixture["event"])
    teams_by_id = {int(t["id"]): t for t in official["teams"]}
    home_team = teams_by_id[int(fixture["team_h"])]
    away_team = teams_by_id[int(fixture["team_a"])]

    # Guard against DGW cumulative event_points misattribution if event_live is absent.
    gw_finished = [
        f
        for f in fixtures_all
        if f.get("event") == gw and (f.get("finished") or f.get("finished_provisional"))
    ]
    club_played_counts = {
        tid: sum(1 for f in gw_finished if tid in (f.get("team_h"), f.get("team_a")))
        for tid in (int(fixture["team_h"]), int(fixture["team_a"]))
    }

    live_fx: dict[int, tuple[int, dict[str, int], dict[str, int]]] = {}
    live_doc = (official.get("event_live") or {}).get(gw)
    if isinstance(live_doc, dict) and isinstance(live_doc.get("elements"), list):
        for el in live_doc["elements"]:
            eid = el.get("id")
            if type(eid) is not int:
                continue
            for exp in el.get("explain") or []:
                if exp.get("fixture") != fixture_id:
                    continue
                pts_sum = 0
                val_map: dict[str, int] = {}
                pts_map: dict[str, int] = {}
                for item in exp.get("stats") or []:
                    ident = item.get("identifier")
                    p_val = int(item.get("points") or 0)
                    pts_sum += p_val
                    if isinstance(ident, str):
                        val_map[ident] = int(item.get("value") or 0)
                        pts_map[ident] = pts_map.get(ident, 0) + p_val
                live_fx[eid] = (pts_sum, val_map, pts_map)

    if any(cnt > 1 for cnt in club_played_counts.values()) and not live_fx:
        raise ValueError("Double Gameweek requires per-fixture event_live capture")

    fx_el_stats: dict[int, dict[str, int]] = {}
    bps_by_element: dict[int, int] = {}
    official_bonus_by_el: dict[int, int] = {}
    for s in fixture.get("stats") or []:
        ident = s.get("identifier")
        if not isinstance(ident, str):
            continue
        for side in ("h", "a"):
            for entry in s.get(side) or []:
                eid = int(entry["element"])
                val = int(entry["value"])
                fx_el_stats.setdefault(eid, {})[ident] = val
                if ident == "bps":
                    bps_by_element[eid] = val
                elif ident == "bonus" and val > 0:
                    official_bonus_by_el[eid] = val

    explain_has_bonus = any("bonus" in pm and pm["bonus"] > 0 for _, _, pm in live_fx.values())
    bonus_is_official = bool(official_bonus_by_el or explain_has_bonus)
    prov_bonus_map = {} if bonus_is_official else provisional_bonus_from_bps(bps_by_element)

    match_team_ids = {int(fixture["team_h"]), int(fixture["team_a"])}
    participating: list[Json] = []
    for p in official.get("players") or []:
        et = p.get("element_type")
        tid = p.get("team")
        if et not in POS_MAP or tid not in match_team_ids:
            continue
        eid = int(p["id"])
        is_home = int(tid) == int(fixture["team_h"])
        club = home_team if is_home else away_team
        conceded = as_ if is_home else hs

        st = dict(fx_el_stats.get(eid, {}))
        if live_fx:
            if eid not in live_fx and eid not in fx_el_stats:
                continue
            base_pts, live_vals, live_pts_by_ident = live_fx.get(eid, (0, {}, {}))
            for lk, lv in live_vals.items():
                st.setdefault(lk, lv)
            if bonus_is_official:
                if "bonus" not in live_pts_by_ident and eid in official_bonus_by_el:
                    total_pts = base_pts + official_bonus_by_el[eid]
                else:
                    total_pts = base_pts
                st["bonus"] = int(st.get("bonus") or official_bonus_by_el.get(eid, 0))
            else:
                pb = prov_bonus_map.get(eid, 0)
                total_pts = base_pts + pb
                if pb > 0:
                    st["bonus"] = pb
        else:
            # Offline / SGW fallback when event_live is omitted
            ev_pts = int(p.get("event_points") or 0)
            if eid not in fx_el_stats and ev_pts == 0:
                continue
            if bonus_is_official:
                total_pts = ev_pts
            else:
                pb = prov_bonus_map.get(eid, 0)
                total_pts = ev_pts + pb
                if pb > 0:
                    st["bonus"] = pb

        mins = int(st.get("minutes") or 0)
        bps_val = int(st.get("bps") or 0)
        has_activity = (
            mins > 0
            or eid in bps_by_element
            or total_pts != 0
            or any(k != "minutes" and v != 0 for k, v in st.items())
        )
        if not has_activity:
            continue

        row: Json = {
            "id": eid,
            "code": int(p["code"]),
            "name": str(p["web_name"]),
            "pos": POS_MAP[et],
            "team_code": int(club["code"]),
            "club": str(club["short_name"]),
            "club_name": str(club["name"]),
            "is_home": is_home,
            "pts": total_pts,
            "bonus": int(st.get("bonus") or 0),
            "bps": bps_val,
            "ownership": float(p.get("selected_by_percent") or 0.0),
            "cost": int(p.get("now_cost") or 0),
            "conceded": conceded,
            "stats": st,
        }
        row["tags"] = _player_tags(row, include_bonus=True)
        row["tags_no_bonus"] = _player_tags(row, include_bonus=False)
        participating.append(row)

    if not participating:
        raise ValueError(f"Fixture {fixture_id} has no participating player stats yet")

    participating.sort(
        key=lambda r: (
            int(r["pts"]),
            int(r["bonus"]),
            int(r["bps"]),
            int((r["stats"] or {}).get("goals_scored") or 0),
            int((r["stats"] or {}).get("assists") or 0),
            float(r["ownership"]),
            -int(r["code"]),
        ),
        reverse=True,
    )

    podium = []
    for idx, pl in enumerate(participating[:3], start=1):
        podium.append({**pl, "rank": idx, "is_mvp": idx == 1})
    podium_ids = {int(p["id"]) for p in podium}
    home_others = [p for p in participating if p["is_home"] and int(p["id"]) not in podium_ids][:3]
    away_others = [p for p in participating if not p["is_home"] and int(p["id"]) not in podium_ids][
        :3
    ]

    events_raw = official.get("events") or []
    ev_meta = next((e for e in events_raw if e.get("id") == gw), {})
    finalized = bool(
        (ev_meta.get("finished") and ev_meta.get("data_checked"))
        or (fixture.get("finished") and bonus_is_official)
    )

    return {
        "season": str(official["season"]),
        "gw": gw,
        "fixture": fixture_id,
        "kickoff_time": str(fixture["kickoff_time"]),
        "night_bkk": football_night_bkk(str(fixture["kickoff_time"])).isoformat(),
        "captured_at": str(official["captured_at"]),
        "finalized": finalized,
        "bonus_is_official": bonus_is_official,
        "home": {
            "team_code": int(home_team["code"]),
            "short_name": str(home_team["short_name"]),
            "name": str(home_team["name"]),
            "score": hs,
        },
        "away": {
            "team_code": int(away_team["code"]),
            "short_name": str(away_team["short_name"]),
            "name": str(away_team["name"]),
            "score": as_,
        },
        "mvp": podium[0],
        "podium": podium,
        "home_others": home_others,
        "away_others": away_others,
        "players": participating,
    }


def build_fulltime_slot(official: Json, fixture_ids: list[int]) -> Json:
    """Build an ordered slot summary across 1..10 finished fixtures."""
    if not fixture_ids:
        raise ValueError("At least one fixture id is required")
    matches = [build_fulltime_match(official, fid) for fid in fixture_ids]
    matches.sort(key=lambda m: (instant(m["kickoff_time"]), int(m["fixture"])))
    if len({(m["season"], int(m["gw"])) for m in matches}) != 1:
        raise ValueError("Full-time slot requires one season and gameweek")
    return {
        "season": matches[0]["season"],
        "gw": int(matches[0]["gw"]),
        "kickoff_time": matches[0]["kickoff_time"],
        "night_bkk": matches[0]["night_bkk"],
        "captured_at": matches[0]["captured_at"],
        "finalized": all(bool(m["finalized"]) for m in matches),
        "bonus_is_official": all(bool(m["bonus_is_official"]) for m in matches),
        "matches": matches,
    }


def _fulltime_backdrop(c: Card, left_hex: str, right_hex: str) -> None:
    """Cyber-emerald floodlit broadcast stadium with twin club-coloured beams & embers."""
    with Image.open(assets.ROOT / "stadiums/night.png") as src:
        gray = ImageOps.grayscale(
            ImageOps.fit(src, (1080, c.h), method=NEAREST, centering=(0.5, 0.34))
        )
    base = ImageOps.colorize(gray, "#030916", "#d8fff3", mid="#0f4e48", midpoint=108).convert(
        "RGBA"
    )
    c.im.paste(base, (0, 0))

    # Subtle twin club spotlight wash in upper stadium bowl + deep vignette for card legibility
    overlay = Image.new("RGBA", (1080, c.h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    l_rgb = ImageColor.getrgb(left_hex)[:3]
    r_rgb = ImageColor.getrgb(right_hex)[:3]
    for step_i in range(18, 0, -2):
        rad = step_i * 26
        alp = round(22 * (1.0 - step_i / 19.0))
        od.ellipse((-120 - rad, 70 - rad // 2, 340 + rad, 430 + rad // 2), (*l_rgb, alp))
        od.ellipse((740 - rad, 70 - rad // 2, 1200 + rad, 430 + rad // 2), (*r_rgb, alp))

    for y in range(0, 175, 4):
        od.rectangle((0, y, 1080, y + 4), (2, 7, 18, round(155 * (1 - y / 175))))
    for y in range(300, c.h, 6):
        t = (y - 300) / max(1, c.h - 300)
        od.rectangle((0, y, 1080, y + 6), (3, 9, 22, round(110 + 95 * t)))
    c.im.alpha_composite(overlay)

    for sx, sy, rad, warm in (
        (68, 124, 6, False),
        (1012, 118, 7, True),
        (46, 540, 5, True),
        (1036, 560, 6, False),
    ):
        _sparkle(c.im, sx, sy, rad, warm=warm)


def _draw_match_header_and_scoreboard(c: Card, summary: Json) -> None:
    home, away = summary["home"], summary["away"]
    h_tone, a_tone = _club_tones(int(home["team_code"]), int(away["team_code"]))

    c.image(_comet(), 83, 38)
    c.text("THE COMET FPL", 139, 39, 372, 46, 36, outline=3, align="left")
    c.text("PREMIER LEAGUE", 867, 39, 335, 44, 32, outline=3, align="right")
    c.text(f"GW {summary['gw']}", 1037, 39, 144, 46, 36, "#f6cf65", outline=3, align="right")
    c.image(_arcade_title("FULL-TIME", 5, c.gold, 78, 820), 540, 106)

    # Split Club-Coloured Broadcast Scoreboard (x: 36..1044, y: 158..258)
    sb_left, sb_top, sb_w, sb_h = 36, 158, 1008, 100
    c.panel(sb_left, sb_top + 6, sb_w, sb_h, BLACK, step=10)
    c.panel(sb_left, sb_top, sb_w, sb_h, "#071024", edge="#4168a8", step=10)

    wing_w = 376
    # Home wing
    c.panel(sb_left + 8, sb_top + 8, wing_w, sb_h - 16, h_tone, edge=WHITE, step=8)
    c.panel(
        sb_left + 12,
        sb_top + 12,
        wing_w - 8,
        sb_h - 24,
        _rgb_hex(_lerp_rgb(ImageColor.getrgb(h_tone)[:3], (4, 9, 24), 0.35)),
        step=6,
    )
    _fit_text(
        c,
        [str(home["name"]).upper(), str(home["short_name"]).upper()],
        sb_left + 8 + wing_w // 2,
        sb_top + sb_h // 2,
        wing_w - 28,
        54,
        42,
        WHITE,
        outline=3,
    )

    # Away wing
    ax0 = sb_left + sb_w - 8 - wing_w
    c.panel(ax0, sb_top + 8, wing_w, sb_h - 16, a_tone, edge=WHITE, step=8)
    c.panel(
        ax0 + 4,
        sb_top + 12,
        wing_w - 8,
        sb_h - 24,
        _rgb_hex(_lerp_rgb(ImageColor.getrgb(a_tone)[:3], (4, 9, 24), 0.35)),
        step=6,
    )
    _fit_text(
        c,
        [str(away["name"]).upper(), str(away["short_name"]).upper()],
        ax0 + wing_w // 2,
        sb_top + sb_h // 2,
        wing_w - 28,
        54,
        42,
        WHITE,
        outline=3,
    )

    # Center 3D Metallic Gold Score Box (x: 422..658, w: 236)
    sc_w, sc_h = 232, sb_h + 8
    sc_x, sc_y = 540 - sc_w // 2, sb_top - 4
    _metallic_bar(c.im, sc_x, sc_y, sc_w, sc_h, kind="gold", step=9)
    c.panel(sc_x + 5, sc_y + 5, sc_w - 10, sc_h - 10, "#0b0f1f", edge="#704508", step=7)
    c.text(
        f"{home['score']}  -  {away['score']}",
        540,
        sc_y + sc_h // 2,
        sc_w - 24,
        74,
        62,
        "#fff7d1",
        outline=3,
    )

    # Bonus status ribbon pill right under scoreboard (y: 286)
    ko_bkk = instant(summary["kickoff_time"]).astimezone(BKK)
    status_note = (
        "คะแนนทางการจาก FPL"
        if summary["finalized"]
        else ("รวมโบนัสจาก FPL" if summary["bonus_is_official"] else "รวมโบนัสเบื้องต้นจาก BPS")
    )
    pill_text = f"สรุปคะแนนตัวท็อปหลังจบเกม  •  {ko_bkk.day} {MONTHS[ko_bkk.month - 1]} {ko_bkk:%H:%M} น.  •  {status_note}"
    pw, ph = 940, 44
    _metallic_bar(c.im, 540 - pw // 2, 268, pw, ph, kind="jade", step=6)
    c.panel(540 - pw // 2 + 3, 271, pw - 6, ph - 6, "#071a1c", step=5)
    _fit_text(
        c,
        [pill_text, f"สรุปคะแนนตัวท็อป  •  {status_note}", status_note],
        540,
        290,
        pw - 28,
        38,
        24,
        "#8affd8",
    )


def _rgb_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _draw_podium_card(
    c: Card,
    season: str,
    player: Json,
    cx: int,
    cy: int,
    w: int,
    h: int,
) -> None:
    rank = int(player.get("rank") or 1)
    mvp = rank == 1
    haul = int(player["pts"]) >= 10
    left, top = cx - w // 2, cy - h // 2
    tones = CLUBS.get(str(player["team_code"]), ["#185df4", "#3bc4ff"])
    primary = tones[0]
    secondary = tones[1] if len(tones) > 1 else "#ffffff"

    if mvp:
        _throne_aura(c.im, cx, cy, w, h)

    c.panel(left, top + 6, w, h, BLACK, step=9)
    if mvp:
        _metallic_bar(c.im, left, top, w, h, kind="gold", step=9)
        c.panel(left + 5, top + 5, w - 10, h - 10, "#120c03", edge="#693e05", step=7)
    else:
        edge_col = "#4ce6b0" if haul else "#4a6fb0"
        c.panel(left, top, w, h, "#081126", edge=edge_col, step=9)

    top_bar_h = 44
    info_h = 104
    stage_top = top + 6 + top_bar_h
    stage_h = h - 12 - top_bar_h - info_h
    stage_w = w - 14

    # 1. Top Meta & Points Bar
    c.draw.rectangle(
        (left + 7, top + 6, left + w - 8, stage_top - 2),
        "#1b1103" if mvp else "#060d20",
    )
    rank_label = f"#{rank} • {player['club']} • {player['pos']}"
    _fit_text(
        c,
        [rank_label, f"#{rank} {player['club']}"],
        left + 16,
        top + 6 + top_bar_h // 2,
        w - 140,
        34,
        24,
        "#fae08c" if mvp else SKY,
        align="left",
    )
    pts_w = 114
    pts_x = left + w - 11 - pts_w
    pts_y = top + 9
    if mvp or haul:
        _metallic_bar(c.im, pts_x, pts_y, pts_w, 36, kind="gold", step=5)
        c.text(
            f"{player['pts']} PTS",
            pts_x + pts_w // 2,
            pts_y + 18,
            pts_w - 10,
            30,
            25,
            "#190e02",
        )
    else:
        _metallic_bar(c.im, pts_x, pts_y, pts_w, 36, kind="jade", step=5)
        c.text(
            f"{player['pts']} PTS",
            pts_x + pts_w // 2,
            pts_y + 18,
            pts_w - 10,
            30,
            25,
            "#041f15",
        )

    # 2. Action Portrait Stage (using front-facing portrait priority!)
    bg = _action_card_bg(stage_w, stage_h, primary, secondary, mvp=mvp, seed=int(player["code"]))
    c.im.paste(bg, (left + 7, stage_top))

    sprite, kind = _resolve_player_sprite(
        c.registry, season, player, stage_w - 12, stage_h - 6, demo=c.demo
    )
    art_cx = cx
    art_cy = stage_top + stage_h - sprite.height // 2 - (0 if kind == "portrait" else 8)
    _paste_hero_with_aura(c, sprite, art_cx, art_cy, mvp=mvp, rim_hex=primary)

    if mvp:
        c.image(_crown(3), left + 30, stage_top + 18)

    # Floating Bonus Star Pill at bottom-right of portrait stage
    bonus = int(player.get("bonus") or 0)
    if bonus > 0:
        bw, bh = 128, 38
        bx, by = left + w - 12 - bw, stage_top + stage_h - bh - 6
        _metallic_bar(c.im, bx, by, bw, bh, kind="gold", step=5)
        c.text(f"+{bonus} โบนัส", bx + bw // 2, by + bh // 2, bw - 10, 34, 23, "#180d02")

    # 3. Bottom Info Plate (Name + Stat Tags + BPS & Ownership)
    plate_top = stage_top + stage_h
    c.draw.rectangle(
        (left + 7, plate_top, left + w - 8, top + h - 7),
        "#150d03" if mvp else "#050b1c",
    )
    c.draw.rectangle(
        (left + 7, plate_top, left + w - 8, plate_top + 3),
        "#f6d36b" if mvp else primary,
    )

    _fit_text(
        c,
        [str(player["name"]).upper(), str(player["name"])],
        cx,
        plate_top + 22,
        w - 22,
        36,
        28 if mvp else 26,
        "#fff7db" if mvp else WHITE,
    )

    raw_tags = list(player.get("tags_no_bonus") or player.get("tags") or [])
    tag_candidates = [
        " • ".join(raw_tags[:3]),
        " • ".join(raw_tags[:2]),
        raw_tags[0] if raw_tags else f"BPS {player['bps']}",
        f"BPS {player['bps']}",
    ]
    _fit_text(
        c,
        tag_candidates,
        cx,
        plate_top + 55,
        w - 18,
        34,
        23,
        "#7ef7cf" if not mvp else "#fae28c",
        weight="Regular",
    )

    meta_line = f"BPS {player['bps']} • คนถือ {player['ownership']:.1f}%"
    _fit_text(
        c,
        [meta_line, f"BPS {player['bps']} • {player['ownership']:.0f}%", f"BPS {player['bps']}"],
        cx,
        plate_top + 86,
        w - 18,
        32,
        22,
        SKY,
        weight="Regular",
    )


def _draw_side_performer_row(
    c: Card,
    season: str,
    player: Json,
    cx: int,
    cy: int,
    w: int,
    h: int,
    club_tone: str,
) -> None:
    left, top = cx - w // 2, cy - h // 2
    tones = CLUBS.get(str(player["team_code"]), [club_tone, "#ffffff"])
    primary = tones[0]
    secondary = tones[1] if len(tones) > 1 else "#ffffff"

    c.panel(left, top + 4, w, h, BLACK, step=7)
    c.panel(left, top, w, h, "#071024", edge="#36558c", step=7)
    c.draw.rectangle((left + 5, top + 8, left + 9, top + h - 9), club_tone)

    # Mini front-facing portrait slot on left
    art_w, art_h = 92, h - 12
    art_x, art_y = left + 12, top + 6
    bg = _action_card_bg(art_w, art_h, primary, secondary, mvp=False, seed=int(player["code"]))
    c.im.paste(bg, (art_x, art_y))
    sprite, kind = _resolve_player_sprite(
        c.registry, season, player, art_w - 6, art_h - 4, demo=c.demo
    )
    _paste_hero_with_aura(
        c,
        sprite,
        art_x + art_w // 2,
        art_y + art_h - sprite.height // 2 - (0 if kind == "portrait" else 4),
        mvp=False,
        rim_hex=primary,
    )
    c.draw.rectangle((art_x + art_w, top + 8, art_x + art_w + 2, top + h - 9), club_tone)

    # Right compact points plate
    pts_w = 88
    pts_x = left + w - 10 - pts_w
    pts_cy = cy
    pts_val = int(player["pts"])
    if pts_val >= 10:
        _metallic_bar(c.im, pts_x, pts_cy - 36, pts_w, 72, kind="gold", step=6)
        num_col, lbl_col = "#170c01", "#3b2103"
    elif pts_val >= 5:
        _metallic_bar(c.im, pts_x, pts_cy - 36, pts_w, 72, kind="jade", step=6)
        num_col, lbl_col = "#031c13", "#063b28"
    else:
        c.panel(pts_x, pts_cy - 36, pts_w, 72, "#0e1b38", edge="#476aa6", step=6)
        num_col, lbl_col = WHITE, SKY
    c.text(str(pts_val), pts_x + pts_w // 2, pts_cy - 11, pts_w - 10, 42, 35, num_col)
    c.text("PTS", pts_x + pts_w // 2, pts_cy + 20, pts_w - 10, 28, 22, lbl_col)

    # Middle player name, position & stat line
    mid_left = art_x + art_w + 12
    mid_right = pts_x - 10
    mid_w = mid_right - mid_left

    _fit_text(
        c,
        [f"{player['name']} • {player['pos']}", str(player["name"])],
        mid_left,
        top + 29,
        mid_w,
        36,
        25,
        WHITE,
        align="left",
    )

    tags = list(player.get("tags") or [])
    stat_candidates = [
        " • ".join(tags[:2]),
        tags[0] if tags else f"BPS {player['bps']}",
        f"BPS {player['bps']}",
    ]
    _fit_text(
        c,
        stat_candidates,
        mid_left,
        top + 64,
        mid_w,
        34,
        23,
        "#7ef7cf" if pts_val >= 5 else "#fae28c",
        weight="Regular",
        align="left",
    )
    _fit_text(
        c,
        [f"BPS {player['bps']} • {player['ownership']:.1f}%", f"BPS {player['bps']}"],
        mid_left,
        top + 96,
        mid_w,
        30,
        22,
        SKY,
        weight="Regular",
        align="left",
    )


def render_fulltime_match(
    summary: Json,
    *,
    registry: Path | None = None,
    demo: bool = False,
    size: tuple[int, int] = (1080, 1350),
) -> bytes:
    """Render a 1080x1350 post-match FULL-TIME FPL Hybrid MVP Podium + Home/Away performers card."""
    w, h = size
    card = Card(round(1080 * h / w), "classic", registry, demo)
    home, away = summary["home"], summary["away"]
    h_tone, a_tone = _club_tones(int(home["team_code"]), int(away["team_code"]))
    _fulltime_backdrop(card, h_tone, a_tone)
    _draw_match_header_and_scoreboard(card, summary)

    # Upper Zone: Match MVP Podium (y: 322..784)
    podium = summary["podium"]
    if len(podium) == 3:
        # Display #2 Left, #1 Center (elevated Golden Throne), #3 Right
        _draw_podium_card(card, summary["season"], podium[1], 198, 566, 318, 424)
        _draw_podium_card(card, summary["season"], podium[2], 882, 566, 318, 424)
        _draw_podium_card(card, summary["season"], podium[0], 540, 550, 340, 452)
    else:
        gap = 20
        cw = 340
        total_w = len(podium) * cw + max(0, len(podium) - 1) * gap
        start_x = 540 - total_w // 2 + cw // 2
        for idx, pl in enumerate(podium):
            _draw_podium_card(card, summary["season"], pl, start_x + idx * (cw + gap), 556, cw, 436)

    # Lower Zone: Home vs Away Top Remaining Performers (y: 800..1254)
    col_w = 492
    for side_idx, (club, tone, rows) in enumerate(
        (
            (home, h_tone, summary["home_others"]),
            (away, a_tone, summary["away_others"]),
        )
    ):
        col_cx = 284 if side_idx == 0 else 796
        hdr_left = col_cx - col_w // 2
        card.panel(hdr_left, 800, col_w, 38, "#08142c", edge=tone, step=6)
        card.draw.rectangle((hdr_left + 6, 806, hdr_left + 14, 832), tone)
        _fit_text(
            card,
            [
                f"แข้งแต้มเด่นฝั่ง {str(club['name']).upper()}",
                f"แข้งแต้มเด่นฝั่ง {str(club['short_name']).upper()}",
            ],
            col_cx + 4,
            819,
            col_w - 36,
            34,
            24,
            "#f5f9ff",
        )
        row_h, row_gap = 126, 12
        for r_idx, pl in enumerate(rows[:3]):
            ry = 850 + row_h // 2 + r_idx * (row_h + row_gap)
            _draw_side_performer_row(card, summary["season"], pl, col_cx, ry, col_w, row_h, tone)

    _footer(card, summary["captured_at"], bool(summary["finalized"]))
    result = card.im.convert("RGB")
    if result.size != (w, h):
        result = result.resize((w, h), LANCZOS)
    buf = io.BytesIO()
    result.save(buf, "PNG", compress_level=3)
    return buf.getvalue()


def _draw_roundup_wide_row(
    c: Card,
    season: str,
    match: Json,
    cx: int,
    cy: int,
    w: int,
    h: int,
) -> None:
    """Full-width horizontal row (for 2..5 simultaneous matches): Scoreboard left + MVP right."""
    left, top = cx - w // 2, cy - h // 2
    home, away, mvp = match["home"], match["away"], match["mvp"]
    h_tone, a_tone = _club_tones(int(home["team_code"]), int(away["team_code"]))
    mvp_tones = CLUBS.get(str(mvp["team_code"]), ["#185df4", "#ffffff"])

    c.panel(left, top + 5, w, h, BLACK, step=9)
    c.panel(left, top, w, h, "#071024", edge="#466bb0", step=9)

    # Left half: Match Scoreboard (w = 508)
    sb_w = 508
    sb_left = left + 10
    sb_cx = sb_left + sb_w // 2
    c.panel(sb_left, top + 10, sb_w, h - 20, "#050b1a", edge="#2c4678", step=7)

    badge_y = cy - 16
    team_box_w, team_box_h = 152, 62
    # Home club badge pill
    hx0 = sb_left + 14
    c.panel(hx0, badge_y - team_box_h // 2, team_box_w, team_box_h, h_tone, edge=WHITE, step=6)
    c.text(
        str(home["short_name"]).upper(),
        hx0 + team_box_w // 2,
        badge_y,
        team_box_w - 16,
        42,
        35,
        WHITE,
        outline=2,
    )

    # Center score plate
    sc_w, sc_h = 136, 70
    _metallic_bar(c.im, sb_cx - sc_w // 2, badge_y - sc_h // 2, sc_w, sc_h, kind="gold", step=7)
    c.panel(sb_cx - sc_w // 2 + 4, badge_y - sc_h // 2 + 4, sc_w - 8, sc_h - 8, "#0b0f1f", step=5)
    c.text(
        f"{home['score']} - {away['score']}",
        sb_cx,
        badge_y,
        sc_w - 16,
        50,
        42,
        "#fff7d1",
        outline=2,
    )

    # Away club badge pill
    ax0 = sb_left + sb_w - 14 - team_box_w
    c.panel(ax0, badge_y - team_box_h // 2, team_box_w, team_box_h, a_tone, edge=WHITE, step=6)
    c.text(
        str(away["short_name"]).upper(),
        ax0 + team_box_w // 2,
        badge_y,
        team_box_w - 16,
        42,
        35,
        WHITE,
        outline=2,
    )

    # Full club names across wide 234px left/right lanes below the badges
    half_lane_w = sb_w // 2 - 18
    name_y = top + h - 31
    _fit_text(
        c,
        [str(home["name"]).upper(), str(home["short_name"]).upper()],
        sb_left + sb_w // 4,
        name_y,
        half_lane_w,
        30,
        23,
        "#dceaff",
    )
    _fit_text(
        c,
        [str(away["name"]).upper(), str(away["short_name"]).upper()],
        sb_left + (sb_w * 3) // 4,
        name_y,
        half_lane_w,
        30,
        23,
        "#dceaff",
    )

    # Right half: Match #1 MVP Front-Portrait & Points Spotlight
    rx0 = left + 18 + sb_w
    rw = w - (18 + sb_w) - 10
    art_w = min(148, h - 16)
    art_h = h - 16
    bg = _action_card_bg(
        art_w,
        art_h,
        mvp_tones[0],
        mvp_tones[1] if len(mvp_tones) > 1 else "#ffffff",
        mvp=True,
        seed=int(mvp["code"]),
    )
    c.im.paste(bg, (rx0, top + 8))
    sprite, kind = _resolve_player_sprite(
        c.registry, season, mvp, art_w - 8, art_h - 4, demo=c.demo
    )
    _paste_hero_with_aura(
        c,
        sprite,
        rx0 + art_w // 2,
        top + 8 + art_h - sprite.height // 2 - (0 if kind == "portrait" else 4),
        mvp=True,
        rim_hex=mvp_tones[0],
    )
    c.image(_crown(2), rx0 + 20, top + 20)

    info_x = rx0 + art_w + 14
    info_w = rx0 + rw - info_x - 8
    info_cx = info_x + info_w // 2

    c.text("MVP ประจำคู่", info_cx, top + 25, info_w, 34, 23, "#f7df94")
    _fit_text(
        c,
        [f"{mvp['name']} ({mvp['club']})", str(mvp["name"])],
        info_cx,
        cy - 16,
        info_w,
        40,
        29,
        WHITE,
    )
    pts_plate_w = min(info_w - 8, 196)
    _metallic_bar(c.im, info_cx - pts_plate_w // 2, cy + 9, pts_plate_w, 42, kind="gold", step=6)
    c.text(
        f"{mvp['pts']} คะแนน",
        info_cx,
        cy + 30,
        pts_plate_w - 14,
        38,
        26,
        "#180d02",
    )
    tags = list(mvp.get("tags") or [])
    if tags and h >= 176:
        _fit_text(
            c,
            [" • ".join(tags[:2]), tags[0], f"BPS {mvp['bps']}"],
            info_cx,
            top + h - 20,
            info_w,
            32,
            22,
            "#8affd8",
            weight="Regular",
        )


def _draw_roundup_grid_tile(
    c: Card,
    season: str,
    match: Json,
    cx: int,
    cy: int,
    w: int,
    h: int,
) -> None:
    """Compact 2-column tile (for 6..10 simultaneous matches): top score bar + bottom MVP stage."""
    left, top = cx - w // 2, cy - h // 2
    home, away, mvp = match["home"], match["away"], match["mvp"]
    h_tone, a_tone = _club_tones(int(home["team_code"]), int(away["team_code"]))
    mvp_tones = CLUBS.get(str(mvp["team_code"]), ["#185df4", "#ffffff"])

    c.panel(left, top + 5, w, h, BLACK, step=8)
    c.panel(left, top, w, h, "#071024", edge="#466bb0", step=8)

    # Top Score Strip (h = 54)
    sb_h = 54
    wing_w = (w - 16 - 122) // 2
    c.panel(left + 8, top + 8, wing_w, sb_h - 8, h_tone, step=5)
    c.text(
        str(home["short_name"]).upper(),
        left + 8 + wing_w // 2,
        top + 8 + (sb_h - 8) // 2,
        wing_w - 12,
        34,
        28,
        WHITE,
        outline=2,
    )

    ax0 = left + w - 8 - wing_w
    c.panel(ax0, top + 8, wing_w, sb_h - 8, a_tone, step=5)
    c.text(
        str(away["short_name"]).upper(),
        ax0 + wing_w // 2,
        top + 8 + (sb_h - 8) // 2,
        wing_w - 12,
        34,
        28,
        WHITE,
        outline=2,
    )

    _metallic_bar(c.im, cx - 58, top + 6, 116, sb_h - 4, kind="gold", step=5)
    c.panel(cx - 55, top + 9, 110, sb_h - 10, "#0b0f1f", step=4)
    c.text(
        f"{home['score']} - {away['score']}", cx, top + 6 + (sb_h - 4) // 2, 100, 38, 32, "#fff7d1"
    )

    # Bottom MVP Spotlight
    body_top = top + sb_h + 6
    body_h = h - sb_h - 14
    art_w = min(132, body_h + 12)
    bg = _action_card_bg(
        art_w,
        body_h,
        mvp_tones[0],
        mvp_tones[1] if len(mvp_tones) > 1 else "#ffffff",
        mvp=True,
        seed=int(mvp["code"]),
    )
    c.im.paste(bg, (left + 8, body_top))
    sprite, kind = _resolve_player_sprite(
        c.registry, season, mvp, art_w - 6, body_h - 4, demo=c.demo
    )
    _paste_hero_with_aura(
        c,
        sprite,
        left + 8 + art_w // 2,
        body_top + body_h - sprite.height // 2 - (0 if kind == "portrait" else 3),
        mvp=True,
        rim_hex=mvp_tones[0],
    )

    c.image(_crown(2), left + 22, body_top + 16)
    ix0 = left + 16 + art_w
    iw = left + w - 10 - ix0
    icx = ix0 + iw // 2
    _fit_text(
        c,
        [f"{mvp['name']} ({mvp['club']})", str(mvp["name"])],
        icx,
        body_top + body_h // 2 - 22,
        iw,
        34,
        25,
        WHITE,
    )
    pw = min(iw - 6, 168)
    _metallic_bar(c.im, icx - pw // 2, body_top + body_h // 2 + 2, pw, 38, kind="gold", step=5)
    c.text(f"{mvp['pts']} PTS", icx, body_top + body_h // 2 + 21, pw - 12, 32, 24, "#180d02")


def render_fulltime_roundup_cover(
    slot_summary: Json,
    *,
    registry: Path | None = None,
    demo: bool = False,
    size: tuple[int, int] = (1080, 1350),
) -> bytes:
    """Render a 1080x1350 FULL-TIME ROUNDUP album cover for 2..10 simultaneous finished matches."""
    matches = slot_summary["matches"]
    if not 2 <= len(matches) <= 10:
        raise LayoutError("Roundup cover requires between 2 and 10 matches")
    w, h = size
    card = Card(round(1080 * h / w), "classic", registry, demo)
    _fulltime_backdrop(card, "#1859ff", "#15c988")

    ko_bkk = instant(slot_summary["kickoff_time"]).astimezone(BKK)
    ribbon = f"สรุปผล & ตัวท็อปประจำคู่  •  {len(matches)} คู่รอบ {ko_bkk:%H:%M} น."
    _header(card, int(slot_summary["gw"]), "FULL-TIME", 5, ribbon, 880)

    top_y, bot_y = 252, 1256
    avail_h = bot_y - top_y
    n = len(matches)

    if n <= 5:
        gap = 14
        rh = min(216, (avail_h - (n - 1) * gap) // n)
        used_h = n * rh + (n - 1) * gap
        start_y = top_y + (avail_h - used_h) // 2 + rh // 2
        for idx, m in enumerate(matches):
            _draw_roundup_wide_row(
                card, slot_summary["season"], m, 540, start_y + idx * (rh + gap), 1004, rh
            )
    else:
        cols = 2
        rows = (n + 1) // 2
        gap_x, gap_y = 16, 14
        tw = 494
        th = (avail_h - (rows - 1) * gap_y) // rows
        for idx, m in enumerate(matches):
            r, col = divmod(idx, cols)
            row_cells = min(cols, n - r * cols)
            cx = 540 if row_cells == 1 else 540 + (-1 if col == 0 else 1) * (tw // 2 + gap_x // 2)
            cy = top_y + th // 2 + r * (th + gap_y)
            _draw_roundup_grid_tile(card, slot_summary["season"], m, cx, cy, tw, th)

    _footer(card, slot_summary["captured_at"], bool(slot_summary["finalized"]))
    result = card.im.convert("RGB")
    if result.size != (w, h):
        result = result.resize((w, h), LANCZOS)
    buf = io.BytesIO()
    result.save(buf, "PNG", compress_level=3)
    return buf.getvalue()


def compose_fulltime_alt_match(match: Json) -> str:
    h, a = match["home"], match["away"]
    top_str = ", ".join(f"{p['name']} ({p['club']}) {p['pts']} คะแนน" for p in match["podium"])
    return f"จบเกม GW{match['gw']} {h['name']} {h['score']}-{a['score']} {a['name']} • ตัวท็อป: {top_str}"


def render_fulltime_slot_media(
    slot_summary: Json,
    *,
    registry: Path | None = None,
    demo: bool = False,
) -> tuple[list[bytes], list[str]]:
    """Return (images, alt_texts) for either a single-match card or a multi-match roundup album."""
    matches = slot_summary["matches"]
    if len(matches) == 1:
        m0 = matches[0]
        return [render_fulltime_match(m0, registry=registry, demo=demo)], [
            compose_fulltime_alt_match(m0)
        ]

    cover = render_fulltime_roundup_cover(slot_summary, registry=registry, demo=demo)
    cover_alt = (
        f"สรุปผลหลังจบเกมและ MVP พรีเมียร์ลีก GW{slot_summary['gw']} ({len(matches)} คู่): "
        + ", ".join(
            f"{m['home']['short_name']} {m['home']['score']}-{m['away']['score']} {m['away']['short_name']} ({m['mvp']['name']} {m['mvp']['pts']} คะแนน)"
            for m in matches
        )
    )
    # Keep total album images within MAX_PHOTOS (10): 1 cover + up to 9 per-match cards
    detail_matches = matches[: MAX_PHOTOS - 1]
    images = [
        cover,
        *(render_fulltime_match(m, registry=registry, demo=demo) for m in detail_matches),
    ]
    alts = [cover_alt, *(compose_fulltime_alt_match(m) for m in detail_matches)]
    return images, alts


def compose_fulltime_caption(slot_summary: Json) -> str:
    """Deterministic Thai post-match FPL points & bonus summary caption."""
    matches = slot_summary["matches"]
    gw = int(slot_summary["gw"])
    ko_bkk = instant(slot_summary["kickoff_time"]).astimezone(BKK)
    bonus_note = (
        ""
        if slot_summary["bonus_is_official"]
        else "\n(หมายเหตุ: รวมโบนัส +3/+2/+1 เบื้องต้นคำนวณจาก BPS จริงหลังจบเกม)"
    )

    if len(matches) == 1:
        m = matches[0]
        h, a = m["home"], m["away"]
        lines = [
            f"จบเกม! {h['name']} {h['score']} - {a['score']} {a['name']} สรุปแต้มแข้งตัวท็อป FPL ประจำคู่นี้ครับ 🏁⚽",
            "",
            f"พรีเมียร์ลีก GW{gw} • {DAYS_TH[ko_bkk.weekday()]} {ko_bkk.day} {MONTHS[ko_bkk.month - 1]} ({ko_bkk:%H:%M} น.)",
            "",
            "🏆 Top 3 คะแนนสูงสุดของแมตช์",
        ]
        medals = ("🥇", "🥈", "🥉")
        for idx, p in enumerate(m["podium"]):
            medal = medals[idx] if idx < len(medals) else "•"
            detail = f" ({', '.join(p['tags'])})" if p.get("tags") else ""
            lines.append(
                f"{medal} {p['name']} ({p['club']}) — {p['pts']} คะแนน | BPS {p['bps']} • คนถือ {p['ownership']:.1f}%{detail}"
            )
        for club, others in ((h, m["home_others"]), (a, m["away_others"])):
            if others:
                short_list = " / ".join(f"{p['name']} {p['pts']}" for p in others[:3])
                lines.append(f"▸ แข้งเด่น {club['short_name']} เพิ่มเติม: {short_list} คะแนน")
        if bonus_note:
            lines.append(bonus_note)
        lines.extend(
            [
                "",
                "คู่นี้ใครโกยแต้มจากตัวไหน หรือใครโดนปาดโบนัสนาทีท้าย มาเช็กชื่อกันหน่อยครับ 👇🔥",
                "",
                captions.SITE,
                f"{captions.HASHTAGS} #FullTimeFPL #GW{gw}",
            ]
        )
        return "\n".join(lines)

    lines = [
        f"จบเกมครบทั้ง {len(matches)} คู่รอบ {ko_bkk:%H:%M} น.! สรุปสกอร์และแข้งแต้มสูงสุดประจำแต่ละสนามครับ 🏁🔥",
        "",
        f"สรุปคะแนน FPL หลังจบเกม พรีเมียร์ลีก GW{gw} • รอบ {ko_bkk:%H:%M} น. เวลาไทย",
    ]
    for m in matches:
        h, a, mvp = m["home"], m["away"], m["mvp"]
        runners = ", ".join(f"{p['name']} ({p['pts']})" for p in m["podium"][1:3])
        runner_txt = f" | ตามด้วย {runners}" if runners else ""
        lines.extend(
            [
                "",
                f"⚽ {h['name']} {h['score']} - {a['score']} {a['name']}",
                f"👑 MVP: {mvp['name']} ({mvp['club']}) — {mvp['pts']} คะแนน ({', '.join(mvp['tags'][:3])}){runner_txt}",
            ]
        )
    lines.append("")
    lines.append("ปัดดูรายละเอียดแต้ม โบนัส BPS และแต้มเกมรับ (DC) แยกแต่ละคู่ในอัลบั้มได้เลยครับ 👉")
    if bonus_note:
        lines.append(bonus_note)
    lines.extend(
        [
            "",
            "รอบนี้ทีมของเพื่อน ๆ บวกเพิ่มกันกี่แต้ม ใครแบกทีมสุดในรอบนี้ มาขิงกันหน่อยครับ 👇⚽",
            "",
            captions.SITE,
            f"{captions.HASHTAGS} #FullTimeFPL #GW{gw}",
        ]
    )
    return "\n".join(lines)


DispatchFn = Callable[..., bool]


def run_scheduled_fulltime(
    db: Connection,
    svc: Delivery,
    official: Json,
    publisher: FacebookPublisher | MockPublisher,
    now: datetime,
    *,
    dispatch: DispatchFn,
) -> list[str]:
    """Auto-publish FULL-TIME FPL scores & top performers ~20-40 min after each kickoff slot ends.

    Groups all non-excluded fixtures sharing (gw, kickoff_time) so simultaneous matches always
    publish together as one multi-photo album once every match in that slot finishes.
    """
    season = str(official["season"])
    fixtures_all = [
        f
        for f in official.get("fixtures") or []
        if f.get("kickoff_time") and f.get("event") and int(f.get("id", -1)) not in svc.p.excluded
    ]

    slots: dict[tuple[int, datetime], list[Json]] = {}
    for f in fixtures_all:
        ko_utc = instant(f["kickoff_time"])
        slots.setdefault((int(f["event"]), ko_utc), []).append(f)

    sent: list[str] = []
    for (gw, ko_utc), slot_fx in sorted(slots.items(), key=lambda item: (item[0][1], item[0][0])):
        # Immediate post-whistle window: 112..200 min after kickoff (3 cron ticks; disjoint from >=205 min morning haulers)
        if not (ko_utc + minutes(112) <= now <= ko_utc + minutes(200)):
            continue
        # Wait until EVERY match in this kickoff slot has reached full-time with BPS populated
        if not all(
            (f.get("finished") or f.get("finished_provisional"))
            and type(f.get("team_h_score")) is int
            and type(f.get("team_a_score")) is int
            and (
                _has_bps(f)
                or (f.get("team_h_score") == 0 and f.get("team_a_score") == 0 and f.get("finished"))
            )
            for f in slot_fx
        ):
            continue

        ko_tag = ko_utc.strftime("%Y%m%dT%H%MZ")
        rkey = f"facebook:{svc.cfg.page}:fulltime:{season}:{gw}:{ko_tag}"
        if db.execute("SELECT 1 FROM recaps WHERE recap_key=?", (rkey,)).fetchone():
            continue
        if not svc.p.in_window(now) or not svc.capacity(now):
            return sent

        fids = sorted(int(f["id"]) for f in slot_fx)
        slot_summary = build_fulltime_slot(official, fids)
        images, alts = render_fulltime_slot_media(
            slot_summary, registry=svc.cfg.registry, demo=False
        )
        cap = compose_fulltime_caption(slot_summary)
        if dispatch(
            db,
            svc,
            publisher,
            recap_key=rkey,
            kind="fulltime",
            season=season,
            gw=gw,
            night_bkk=slot_summary["night_bkk"],
            images=images,
            caption_text=cap,
            alt_texts=alts,
            now=now,
        ):
            sent.append(rkey)
    return sent
