"""Post-matchday Popular Haulers and post-Gameweek Dream XI graphics + Thai captions.

All player scores, ownership percentages, match results and stat breakdowns come
strictly from verified official FPL captures. No projected values or invented claims.
"""

from __future__ import annotations

import io
import json
from datetime import date, datetime, timedelta
from functools import lru_cache
from math import atan2, hypot, sin
from pathlib import Path
from sqlite3 import Connection
from typing import TYPE_CHECKING

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageOps

from . import assets, captions
from .config import BKK
from .facebook import FacebookPublisher, MockPublisher, PublishError
from .render import BLACK, MONTHS, SKY, WHITE, Card, LayoutError, _comet, _sprite, render
from .series import minutes
from .sources import instant, utc
from .store import encode, event, write

if TYPE_CHECKING:
    from .delivery import Delivery
    from .sources import Json

NEAREST = Image.Resampling.NEAREST
LANCZOS = Image.Resampling.LANCZOS
CLUBS: dict[str, list[str]] = json.loads((assets.ROOT / "themes/clubs.json").read_bytes())
POS_MAP = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
POS_TH = {"GK": "ผู้รักษาประตู", "DEF": "กองหลัง", "MID": "กองกลาง", "FWD": "กองหน้า"}
DAYS_TH = (
    "วันจันทร์ที่",
    "วันอังคารที่",
    "วันพุธที่",
    "วันพฤหัสบดีที่",
    "วันศุกร์ที่",
    "วันเสาร์ที่",
    "วันอาทิตย์ที่",
)

# Chunky 7-row arcade pixel glyphs matching render._wordmark aesthetics.
ARCADE_GLYPHS: dict[str, str] = {
    "A": "01110/11011/11011/11111/11011/11011/11011",
    "B": "11110/11011/11011/11110/11011/11011/11110",
    "C": "01111/11000/11000/11000/11000/11000/01111",
    "D": "11110/11011/11011/11011/11011/11011/11110",
    "E": "11111/11000/11000/11110/11000/11000/11111",
    "F": "11111/11000/11000/11110/11000/11000/11000",
    "G": "01111/11000/11000/11011/11011/11011/01111",
    "H": "11011/11011/11011/11111/11011/11011/11011",
    "I": "1111/0110/0110/0110/0110/0110/1111",
    "K": "11011/11011/11110/11100/11110/11011/11011",
    "L": "11000/11000/11000/11000/11000/11000/11111",
    "M": "10001/11011/11111/10101/10001/10001/10001",
    "N": "110011/111011/111111/110111/110011/110011/110011",
    "O": "01110/11011/11011/11011/11011/11011/01110",
    "P": "11110/11011/11011/11110/11000/11000/11000",
    "R": "11110/11011/11011/11110/11110/11011/11011",
    "S": "01111/11000/11000/01110/00011/00011/11110",
    "T": "111111/111111/001100/001100/001100/001100/001100",
    "U": "11011/11011/11011/11011/11011/11011/01110",
    "V": "110011/110011/110011/110011/011110/011110/001100",
    "W": "10001/10001/10001/10101/11111/11011/10001",
    "X": "110011/110011/011110/001100/011110/110011/110011",
    "Y": "110011/110011/110011/011110/001100/001100/001100",
    "-": "0000/0000/0000/1111/0000/0000/0000",
    " ": "000/000/000/000/000/000/000",
}

# Club-accurate 16-bit pixel kit styles (body, secondary, trim, pattern).
# Patterns: "solid", "stripes", "sleeves"
KIT_SPECS: dict[int, tuple[str, str, str, str]] = {
    1: ("#df1b2d", "#df1b2d", "#f5f8ff", "solid"),  # MUN
    2: ("#f2f6fc", "#f2f6fc", "#2565d2", "solid"),  # LEE
    3: ("#e01b34", "#f4f7fc", "#f4f7fc", "sleeves"),  # ARS
    4: ("#171c26", "#f2f6fc", "#f2f6fc", "stripes"),  # NEW
    6: ("#f2f6fc", "#132042", "#132042", "solid"),  # TOT
    7: ("#8b184b", "#6ec7fa", "#6ec7fa", "sleeves"),  # AVL
    8: ("#1d4ee8", "#1d4ee8", "#f6f9ff", "solid"),  # CHE
    9: ("#42c5f5", "#42c5f5", "#0f2347", "solid"),  # COV
    11: ("#154cf5", "#154cf5", "#f5f8ff", "solid"),  # EVE
    14: ("#d6112c", "#d6112c", "#f7e594", "solid"),  # LIV
    17: ("#e2192e", "#e2192e", "#f5f8ff", "solid"),  # NFO
    31: ("#1a47db", "#e31f39", "#f5f8ff", "stripes"),  # CRY
    36: ("#1b72f2", "#f4f7fc", "#ffcf2e", "stripes"),  # BHA
    40: ("#195bf0", "#195bf0", "#f5f8ff", "solid"),  # IPS
    43: ("#5ac3f0", "#5ac3f0", "#f5f8ff", "solid"),  # MCI
    54: ("#f2f6fc", "#181d26", "#e01e31", "sleeves"),  # FUL
    56: ("#e61f36", "#f4f7fc", "#151922", "stripes"),  # SUN
    88: ("#f5940c", "#181c24", "#f5940c", "stripes"),  # HUL
    91: ("#de1f2c", "#181b24", "#f2b632", "stripes"),  # BOU
    94: ("#e31c35", "#f4f7fc", "#161a24", "stripes"),  # BRE
}


def football_night_bkk(iso_kickoff: str) -> date:
    """Group UK evening/night fixtures (up to 07:59 ICT next morning) under one Thai match night."""
    ko = datetime.fromisoformat(iso_kickoff).astimezone(captions.BANGKOK)
    return (ko - timedelta(hours=8)).date()


def _shade(hex_color: str, factor: float) -> tuple[int, int, int]:
    r, g, b = ImageColor.getrgb(hex_color)[:3]
    if factor >= 1.0:
        t = min(1.0, factor - 1.0)
        return (round(r + (255 - r) * t), round(g + (255 - g) * t), round(b + (255 - b) * t))
    return (round(r * factor), round(g * factor), round(b * factor))


@lru_cache(maxsize=48)
def _arcade_title(
    text: str, accent_from: int, gold: str, height: int, max_width: int
) -> Image.Image:
    """Slanted chunky pixel masthead with icy platinum & 24K metallic trophy gold split."""
    _ = gold
    gold_rows = (
        "#fffdf0",  # blazing champagne specular top
        "#f7d774",  # bright 24k crest
        "#e0a428",  # rich royal gold
        "#b5760c",  # deep burnished bronze horizon
        "#dca022",  # lower gold reflection
        "#f6d46b",  # warm bounce light
        "#8f5705",  # antique base bevel
    )
    ice_rows = ("#ffffff", "#f2f8ff", "#dceeff", "#b8dafc", "#e4f2ff", "#ffffff", "#8fbbe8")
    step = 14
    cols = sum(len(ARCADE_GLYPHS[c].split("/")[0]) + 1 for c in text) - 1
    raw = Image.new("RGBA", (cols * step + step * 3, step * 10))
    brush = ImageDraw.Draw(raw)
    for pad, drop, outline in (
        (step // 2, step // 2 + 2, "#020714"),
        (step // 2, 0, "#1c1102"),
        (0, 0, None),
    ):
        left = step
        for idx, ch in enumerate(text):
            rows = ARCADE_GLYPHS[ch].split("/")
            warm = idx >= accent_from
            for gy, row in enumerate(rows):
                for gx, bit in enumerate(row):
                    if bit != "1":
                        continue
                    a, b = left + gx * step, (gy + 1) * step + drop
                    sheen = warm and ((gx + gy + idx * 2) % 6 == 0) and gy in (1, 2)
                    fill = outline or (
                        "#fffef5"
                        if sheen
                        else (gold_rows[min(gy, 6)] if warm else ice_rows[min(gy, 6)])
                    )
                    brush.rectangle(
                        (a - pad, b - pad, a + step + pad - 1, b + step + pad - 1), fill
                    )
            left += (len(rows[0]) + 1) * step
    cropped = raw.crop(raw.getbbox())
    target_w = min(max_width, round(cropped.width * (height / cropped.height)))
    scaled = cropped.resize((target_w, height), NEAREST)
    slanted = Image.new("RGBA", (target_w + 36, height))
    for y in range(0, height, 6):
        strip = scaled.crop((0, y, target_w, min(y + 6, height)))
        slanted.paste(strip, (round(28 * (1 - y / height)), y))
    return slanted


@lru_cache(maxsize=64)
def _pixel_kit(team_code: int, is_gk: bool, size: int) -> Image.Image:
    """Render a shaded 16-bit pixel-art football jersey on a 56x54 sprite grid."""
    if is_gk:
        body_hex, sec_hex, trim_hex, pattern = ("#16c982", "#11a368", "#fff275", "solid")
    else:
        body_hex, sec_hex, trim_hex, pattern = KIT_SPECS.get(
            team_code, (CLUBS.get(str(team_code), ["#1d56f0"])[0], "#f5f8ff", "#f5f8ff", "solid")
        )

    gw, gh = 56, 54
    px = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    grid = px.load()
    assert grid is not None

    mask = [[0] * gw for _ in range(gh)]
    # 1 = torso, 2 = sleeve, 3 = collar trim, 4 = cuff trim, 5 = inner neck
    for y in range(6, 50):
        for x in range(6, 50):
            dx = abs(x - 27.5)
            # Collar cutout & trim
            in_neck = y < 13 and dx < (6.2 - (y - 6) * 0.55)
            in_collar = not in_neck and y < 15 and dx < (8.6 - (y - 6) * 0.52)
            if in_neck and y >= 7:
                mask[y][x] = 5
                continue
            # Shoulders + sleeves (y 7..27)
            if y <= 27:
                shoulder_top = 6 + max(0.0, (dx - 8.0) * 0.46)
                sleeve_outer = 15.5 + (y - 8) * 0.58
                if y >= shoulder_top and dx <= min(23.5, sleeve_outer):
                    if dx > 15.2:
                        # Sleeve end slope
                        cuff_line = 26.5 - (dx - 15.5) * 0.34
                        if y <= cuff_line:
                            mask[y][x] = 4 if y >= cuff_line - 2.2 else 2
                    else:
                        mask[y][x] = 3 if in_collar else 1
            # Lower torso (y 22..49) with natural athletic waist taper
            if 18 <= y <= 49:
                waist = 15.2 - (1.0 if 25 <= y <= 35 else 0.0) + (0.6 if y >= 42 else 0.0)
                hem = 48.5 - (dx / 16.0) ** 2 * 1.4
                if dx <= waist and y <= hem and mask[y][x] == 0:
                    mask[y][x] = 1

    # Paint dark navy 2-px arcade outline first
    outline_pts = set()
    for y in range(gh):
        for x in range(gw):
            if mask[y][x] != 0:
                continue
            for ny in range(max(0, y - 2), min(gh, y + 3)):
                for nx in range(max(0, x - 2), min(gw, x + 3)):
                    if mask[ny][nx] != 0 and abs(ny - y) + abs(nx - x) <= 2:
                        outline_pts.add((x, y))
                        break
    for x, y in outline_pts:
        grid[x, y] = (3, 10, 28, 255)

    # Paint shaded fabric pixels
    for y in range(gh):
        for x in range(gw):
            zone = mask[y][x]
            if zone == 0:
                continue
            if zone == 5:
                grid[x, y] = (*_shade(body_hex, 0.38), 255)
                continue
            if zone in (3, 4):
                tone = 1.08 if x < 28 else 0.88
                grid[x, y] = (*_shade(trim_hex, tone), 255)
                continue

            base = body_hex
            if zone == 2 and pattern == "sleeves":
                base = sec_hex
            elif zone == 1 and pattern == "stripes":
                stripe_idx = int((x - 12) // 4)
                base = body_hex if stripe_idx % 2 == 0 else sec_hex
            elif is_gk and zone == 1 and ((x + y) // 5) % 3 == 0 and 15 <= y <= 38:
                base = sec_hex

            # 16-bit cel-shaded diagonal folds + chest specular highlight
            dx = (x - 27.5) / 16.0
            fold = ((x * 0.72 + y * 0.48) % 7.0) / 7.0
            light = 1.0 - 0.22 * (dx * dx) - (0.14 if y > 43 else 0.0)
            if zone == 2:
                light -= 0.08 if x > 28 else -0.04
            if 15 <= y <= 28 and 18 <= x <= 26:
                light += 0.12
            if fold < 0.22:
                light -= 0.11
            elif fold > 0.80:
                light += 0.10
            # Quantize to 5 crisp arcade shades
            q = (
                1.22
                if light > 1.07
                else 1.08
                if light > 0.98
                else 0.96
                if light > 0.88
                else 0.82
                if light > 0.78
                else 0.68
            )
            grid[x, y] = (*_shade(base, q), 255)

    return px.resize((size, round(size * gh / gw)), NEAREST)


@lru_cache(maxsize=4)
def _crown(scale: int = 4) -> Image.Image:
    """Ornate 24K royal jeweled pixel crown for the Golden Throne MVP."""
    pattern = [
        "00010000100001000",
        "00141001410014100",
        "00121011211012100",
        "01122112421122110",
        "01222223532222210",
        "00123332223332100",
        "00142224242224100",
        "00133333333333100",
        "00011111111111000",
    ]
    w, h = len(pattern[0]), len(pattern)
    im = Image.new("RGBA", ((w + 2) * scale, (h + 2) * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    colors = {
        "1": "#fff9d2",  # champagne highlight
        "2": "#e5a922",  # 24K gold
        "3": "#995c06",  # burnished bronze
        "4": "#ffffff",  # diamond glint
        "5": "#ff2a4b",  # royal ruby jewel
    }
    for outline in (True, False):
        for y, row in enumerate(pattern):
            for x, ch in enumerate(row):
                if ch == "0":
                    continue
                x0, y0 = (x + 1) * scale, (y + 1) * scale
                if outline:
                    d.rectangle(
                        (x0 - scale, y0 - scale, x0 + 2 * scale - 1, y0 + 2 * scale - 1),
                        "#140b02",
                    )
                else:
                    d.rectangle((x0, y0, x0 + scale - 1, y0 + scale - 1), colors[ch])
    return im


def _stat_tags(player: Json) -> list[str]:
    st = player.get("stats") or {}
    pos = player["pos"]
    tags: list[str] = []
    if g := st.get("goals_scored", 0):
        tags.append(f"{g} ประตู")
    if a := st.get("assists", 0):
        tags.append(f"{a} แอสซิสต์")
    if ps := st.get("penalties_saved", 0):
        tags.append(f"เซฟโทษ {ps}")
    if pos in ("GK", "DEF") and player.get("conceded") == 0 and player["pts"] >= 5:
        tags.append("คลีนชีต")
    if pos == "GK" and (sv := st.get("saves", 0)) >= 3:
        tags.append(f"{sv} เซฟ")
    dc = st.get("defensive_contribution", 0)
    if (pos == "DEF" and dc >= 10) or (pos in ("MID", "FWD") and dc >= 12):
        tags.append(f"เกมรับ {dc}")
    if b := st.get("bonus", 0):
        tags.append(f"+{b} โบนัส")
    return tags


def extract_gw_players(
    official: Json, gw: int | None = None
) -> tuple[int, Json, list[Json], list[Json]]:
    """Extract verified player scores & per-fixture stats for a completed/active Gameweek."""
    fixtures_all = official["fixtures"]
    teams_raw = official["teams"]
    players_raw = official["players"]
    events_raw = official.get("events") or []

    if gw is None:
        played_gws = sorted(
            {
                f["event"]
                for f in fixtures_all
                if f.get("event") and (f.get("finished") or f.get("finished_provisional"))
            }
        )
        if not played_gws:
            raise ValueError("No completed fixtures found in official capture")
        gw = int(played_gws[-1])

    gw_fixtures = [f for f in fixtures_all if f.get("event") == gw]
    if not gw_fixtures:
        raise ValueError(f"No fixtures for GW{gw}")

    event_meta = next((e for e in events_raw if e.get("id") == gw), {"id": gw})
    teams_by_id = {t["id"]: t for t in teams_raw}

    # Fail closed if a club played >1 completed fixture in this GW without per-fixture live points.
    live_map: dict[int, dict[int, tuple[int, dict[str, int]]]] = {}
    live_doc = (official.get("event_live") or {}).get(gw)
    if isinstance(live_doc, dict) and isinstance(live_doc.get("elements"), list):
        for el in live_doc["elements"]:
            eid = el.get("id")
            if type(eid) is not int:
                continue
            for exp in el.get("explain") or []:
                fid = exp.get("fixture")
                if type(fid) is not int:
                    continue
                pts_sum = 0
                exp_stats: dict[str, int] = {}
                for item in exp.get("stats") or []:
                    pts_sum += int(item.get("points") or 0)
                    ident = item.get("identifier")
                    if isinstance(ident, str):
                        exp_stats[ident] = int(item.get("value") or 0)
                live_map.setdefault(eid, {})[fid] = (pts_sum, exp_stats)

    played_counts: dict[int, int] = {}
    for f in gw_fixtures:
        if f.get("finished") or f.get("finished_provisional"):
            played_counts[f["team_h"]] = played_counts.get(f["team_h"], 0) + 1
            played_counts[f["team_a"]] = played_counts.get(f["team_a"], 0) + 1
    if any(c > 1 for c in played_counts.values()) and not live_map:
        raise ValueError("Double Gameweek requires per-fixture event_live capture")

    fx_el_stats: dict[tuple[int, int], dict[str, int]] = {}
    team_fixtures: dict[int, list[Json]] = {}
    for f in gw_fixtures:
        if not (f.get("finished") or f.get("finished_provisional")):
            continue
        fid = int(f["id"])
        h, a = teams_by_id[f["team_h"]], teams_by_id[f["team_a"]]
        hs, as_ = f.get("team_h_score"), f.get("team_a_score")
        score = f"{h['short_name']} {hs}-{as_} {a['short_name']}"
        team_fixtures.setdefault(f["team_h"], []).append(
            {
                "fixture": fid,
                "kickoff_time": f["kickoff_time"],
                "score": score,
                "conceded": as_,
                "finished": bool(f.get("finished")),
            }
        )
        team_fixtures.setdefault(f["team_a"], []).append(
            {
                "fixture": fid,
                "kickoff_time": f["kickoff_time"],
                "score": score,
                "conceded": hs,
                "finished": bool(f.get("finished")),
            }
        )
        for s in f.get("stats") or []:
            ident = s.get("identifier")
            if not ident:
                continue
            for side in ("h", "a"):
                for entry in s.get(side) or []:
                    fx_el_stats.setdefault((int(entry["element"]), fid), {})[ident] = int(
                        entry["value"]
                    )

    enriched: list[Json] = []
    for p in players_raw:
        et = p.get("element_type")
        if et not in POS_MAP or p["team"] not in team_fixtures:
            continue
        t = teams_by_id[p["team"]]
        for tf in team_fixtures[p["team"]]:
            fid = tf["fixture"]
            st = dict(fx_el_stats.get((p["id"], fid), {}))
            if live_map:
                fx_pts, live_st = live_map.get(p["id"], {}).get(fid, (0, {}))
                for lk, lv in live_st.items():
                    st.setdefault(lk, lv)
            else:
                fx_pts = int(p.get("event_points") or 0)
            row: Json = {
                "id": p["id"],
                "code": p["code"],
                "name": p["web_name"],
                "pos": POS_MAP[et],
                "team_code": t["code"],
                "club": t["short_name"],
                "club_name": t["name"],
                "pts": fx_pts,
                "ownership": float(p.get("selected_by_percent") or 0.0),
                "cost": int(p.get("now_cost") or 0),
                "bps": int(st.get("bps") or 0),
                "stats": st,
                "fixture": fid,
                "kickoff_time": tf["kickoff_time"],
                "night_bkk": football_night_bkk(tf["kickoff_time"]).isoformat(),
                "match": tf["score"],
                "conceded": tf["conceded"],
            }
            row["tags"] = _stat_tags(row)
            enriched.append(row)
    return gw, event_meta, gw_fixtures, enriched


def _aggregate_gw_players(rows: list[Json]) -> list[Json]:
    """Sum per-fixture rows into one GW total row per player (handles both SGW and DGW)."""
    grouped: dict[int, Json] = {}
    for r in rows:
        code = int(r["code"])
        if code not in grouped:
            grouped[code] = {
                **r,
                "stats": dict(r.get("stats") or {}),
                "matches": [r["match"]],
                "clean_sheets": 1
                if r["pos"] in ("GK", "DEF") and r.get("conceded") == 0 and r["pts"] >= 5
                else 0,
            }
        else:
            agg = grouped[code]
            agg["pts"] += r["pts"]
            agg["bps"] += r["bps"]
            agg["matches"].append(r["match"])
            if r["pos"] in ("GK", "DEF") and r.get("conceded") == 0 and r["pts"] >= 5:
                agg["clean_sheets"] += 1
            for sk, sv in (r.get("stats") or {}).items():
                agg["stats"][sk] = agg["stats"].get(sk, 0) + int(sv)
    out: list[Json] = []
    for agg in grouped.values():
        if len(agg["matches"]) > 1:
            agg["match"] = " / ".join(agg["matches"])
            agg["conceded"] = 0 if agg["clean_sheets"] > 0 else 1
        agg["tags"] = _stat_tags(agg)
        out.append(agg)
    return out


def build_dream_xi(official: Json, gw: int | None = None) -> Json:
    """Select the highest-scoring legal 11-player FPL formation for a completed GW."""
    gw_num, event_meta, gw_fixtures, raw_rows = extract_gw_players(official, gw)
    if any(not (f.get("finished") or f.get("finished_provisional")) for f in gw_fixtures):
        raise ValueError(f"GW{gw_num} still has unfinished fixtures")
    players = _aggregate_gw_players(raw_rows)

    by_pos = {
        pos: sorted(
            [p for p in players if p["pos"] == pos],
            key=lambda x: (x["pts"], x["bps"], -x["cost"], x["ownership"], -x["code"]),
            reverse=True,
        )
        for pos in ("GK", "DEF", "MID", "FWD")
    }
    best_rows: dict[str, list[Json]] | None = None
    best_key: tuple[int, int, int, int] | None = None
    best_formation = ""
    for d in range(3, 6):
        for m in range(2, 6):
            f_cnt = 10 - d - m
            if not (1 <= f_cnt <= 3):
                continue
            cand = {
                "GK": by_pos["GK"][:1],
                "DEF": by_pos["DEF"][:d],
                "MID": by_pos["MID"][:m],
                "FWD": by_pos["FWD"][:f_cnt],
            }
            flat = [p for group in cand.values() for p in group]
            if len(flat) != 11:
                continue
            key = (sum(p["pts"] for p in flat), sum(p["bps"] for p in flat), f_cnt, m)
            if best_key is None or key > best_key:
                best_key = key
                best_rows = cand
                best_formation = f"{d}-{m}-{f_cnt}"

    if best_rows is None or best_key is None:
        raise ValueError("Unable to form a valid 11-player Dream XI")

    xi = [p for pos in ("GK", "DEF", "MID", "FWD") for p in best_rows[pos]]
    top_pts = max(p["pts"] for p in xi)
    for p in xi:
        p["is_mvp"] = p["pts"] == top_pts

    return {
        "season": official["season"],
        "gw": gw_num,
        "captured_at": official["captured_at"],
        "finalized": bool(event_meta.get("finished") and event_meta.get("data_checked")),
        "formation": best_formation,
        "total_points": best_key[0],
        "average_score": event_meta.get("average_entry_score"),
        "highest_score": event_meta.get("highest_score"),
        "top_points": top_pts,
        "lines": best_rows,
        "players": xi,
    }


def build_matchday_haulers(
    official: Json,
    *,
    gw: int | None = None,
    night_bkk: str | None = None,
    min_points: int = 10,
    min_ownership: float = 10.0,
    limit: int = 6,
) -> Json:
    """Select popular double-digit haulers from one completed match night."""
    gw_num, event_meta, gw_fixtures, players = extract_gw_players(official, gw)
    nights = sorted({p["night_bkk"] for p in players})
    if not nights:
        raise ValueError("No completed match nights available")
    target_night = night_bkk or nights[-1]
    night_fixtures = [
        f
        for f in gw_fixtures
        if f.get("kickoff_time")
        and football_night_bkk(f["kickoff_time"]).isoformat() == target_night
    ]
    if not night_fixtures or any(
        not (f.get("finished") or f.get("finished_provisional")) for f in night_fixtures
    ):
        raise ValueError(f"Match night {target_night} has unfinished fixtures")

    pool = [p for p in players if p["night_bkk"] == target_night and p["pts"] >= min_points]
    popular = [p for p in pool if p["ownership"] >= min_ownership]
    used_threshold = min_ownership
    if len(popular) < 2 and min_ownership > 7.5:
        fallback = [p for p in pool if p["ownership"] >= 7.5]
        if len(fallback) > len(popular):
            popular = fallback
            used_threshold = 7.5

    popular.sort(key=lambda x: (x["pts"], x["ownership"], x["bps"], -x["code"]), reverse=True)
    chosen = popular[:limit]
    if chosen:
        top_pts = max(p["pts"] for p in chosen)
        for p in chosen:
            p["is_mvp"] = p["pts"] == top_pts

    return {
        "season": official["season"],
        "gw": gw_num,
        "night_bkk": target_night,
        "fixture_count": len(night_fixtures),
        "captured_at": official["captured_at"],
        "finalized": bool(
            (event_meta.get("finished") and event_meta.get("data_checked"))
            or all(f.get("finished") for f in night_fixtures)
        ),
        "min_points": min_points,
        "min_ownership": used_threshold,
        "players": chosen,
    }


def _recolor_template_shirt(
    base_png: bytes,
    team_code: int,
    is_gk: bool,
    max_w: int,
    max_h: int,
) -> Image.Image:
    """Recolor a verified neutral pixel jersey template while preserving exact cloth folds."""
    import colorsys

    if is_gk:
        body_hex, sec_hex, trim_hex, pattern = ("#12bd78", "#0d965f", "#ffe866", "solid")
    else:
        body_hex, sec_hex, trim_hex, pattern = KIT_SPECS.get(
            team_code, (CLUBS.get(str(team_code), ["#1d56f0"])[0], "#f5f8ff", "#f5f8ff", "solid")
        )
    b_rgb = ImageColor.getrgb(body_hex)[:3]
    s_rgb = ImageColor.getrgb(sec_hex)[:3]
    t_rgb = ImageColor.getrgb(trim_hex)[:3]

    src = _sprite(base_png, max_w, max_h, trim=True).copy()
    w, h = src.size
    px = src.load()
    assert px is not None

    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a < 18:
                continue
            _, sat, val = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
            if val < 0.28:
                # Preserve crisp dark pixel outline & deep inner collar shadow
                continue
            if sat < 0.17 and val > 0.72:
                # Collar & cuff trim
                scale = min(1.12, val / 0.92)
                px[x, y] = (
                    min(255, round(t_rgb[0] * scale)),
                    min(255, round(t_rgb[1] * scale)),
                    min(255, round(t_rgb[2] * scale)),
                    a,
                )
                continue

            # Map template's sky-blue luminance (~0.45..0.98) onto target club colour
            nx = (x - w * 0.5) / max(1.0, w * 0.5)
            ny = y / max(1.0, h)
            is_sleeve = abs(nx) > 0.48 and ny < 0.54
            target = b_rgb
            if pattern == "sleeves" and is_sleeve:
                target = s_rgb
            elif pattern == "stripes" and not is_sleeve:
                stripe = int((x - w * 0.26) // max(4, w // 11))
                target = b_rgb if stripe % 2 == 0 else s_rgb

            lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
            ratio = lum / 0.74
            if ratio <= 1.0:
                nr = round(target[0] * (ratio**0.88))
                ng = round(target[1] * (ratio**0.88))
                nb = round(target[2] * (ratio**0.88))
            else:
                hi = min(0.55, (ratio - 1.0) * 1.15)
                nr = round(target[0] + (255 - target[0]) * hi)
                ng = round(target[1] + (255 - target[1]) * hi)
                nb = round(target[2] + (255 - target[2]) * hi)
            px[x, y] = (max(0, min(255, nr)), max(0, min(255, ng)), max(0, min(255, nb)), a)
    return src


def _resolve_player_sprite(
    registry: Path | None,
    season: str,
    player: Json,
    max_w: int,
    max_h: int,
    *,
    demo: bool = False,
) -> tuple[Image.Image, str]:
    """Return (RGBA sprite, 'portrait' | 'shirt' | 'pixel_kit') fitted to (max_w, max_h)."""
    p_stub = {"code": player["code"], "position": player["pos"]}
    # Prefer straight-on front portraits on formations & stat cards; fall back to duel, then shirt.
    portrait = assets.resolve(
        registry,
        season,
        player["team_code"],
        p_stub,
        home=True,
        demo=demo,
        kind="portrait",
        pose="front",
    ) or assets.resolve(
        registry,
        season,
        player["team_code"],
        p_stub,
        home=True,
        demo=demo,
        kind="portrait",
        pose="duel",
    )
    if portrait:
        face = _sprite(
            assets.read_png(registry, portrait["id"]),
            round(max_w * 1.14),
            round(max_h * 1.08),
            trim=True,
        )
        vis_h = min(face.height, max_h)
        vis_w = min(face.width, max_w)
        x0 = max(0, (face.width - vis_w) // 2)
        face = face.crop((x0, 0, x0 + vis_w, vis_h))
        return face, "portrait"

    kit_w, kit_h = round(max_w * 0.86), round(max_h * 0.90)
    if player["pos"] != "GK":
        shirt = assets.resolve(
            registry, season, player["team_code"], p_stub, home=True, demo=demo, kind="shirt"
        )
        if shirt:
            kit_im = _sprite(assets.read_png(registry, shirt["id"]), kit_w, kit_h, trim=True)
            return kit_im, "shirt"

    # Use Man City's verified single-tone pixel shirt as cloth-fold base when available
    template = assets.resolve(registry, season, 43, None, home=True, demo=demo, kind="shirt")
    if template:
        base_bytes = assets.read_png(registry, template["id"])
        return (
            _recolor_template_shirt(
                base_bytes, int(player["team_code"]), player["pos"] == "GK", kit_w, kit_h
            ),
            "shirt",
        )

    span = min(kit_w, kit_h)
    return _pixel_kit(int(player["team_code"]), player["pos"] == "GK", span), "pixel_kit"


@lru_cache(maxsize=1)
def _impact_plate() -> Image.Image:
    with Image.open(assets.ROOT / "stadiums/impact.png") as src:
        return src.convert("RGB")


def _lerp_rgb(c0: tuple[int, int, int], c1: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, t))
    return (
        round(c0[0] + (c1[0] - c0[0]) * u),
        round(c0[1] + (c1[1] - c0[1]) * u),
        round(c0[2] + (c1[2] - c0[2]) * u),
    )


def _multi_gradient(
    stops: list[tuple[float, tuple[int, int, int]]], t: float
) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, t))
    for i in range(len(stops) - 1):
        p0, c0 = stops[i]
        p1, c1 = stops[i + 1]
        if u <= p1:
            return _lerp_rgb(c0, c1, (u - p0) / max(1e-6, p1 - p0))
    return stops[-1][1]


GOLD_STOPS: list[tuple[float, tuple[int, int, int]]] = [
    (0.00, (255, 249, 210)),  # top champagne bevel
    (0.16, (238, 189, 72)),  # bright 24K gold
    (0.42, (198, 136, 22)),  # rich royal gold
    (0.54, (132, 80, 8)),  # metallic horizon reflection
    (0.76, (224, 168, 46)),  # lower warm bounce
    (0.92, (250, 219, 120)),  # rim glint
    (1.00, (108, 63, 5)),  # bottom bronze bevel
]

JADE_STOPS: list[tuple[float, tuple[int, int, int]]] = [
    (0.00, (214, 255, 240)),
    (0.20, (66, 232, 174)),
    (0.52, (20, 168, 118)),
    (0.78, (46, 214, 158)),
    (1.00, (11, 105, 73)),
]


@lru_cache(maxsize=32)
def _metallic_texture(w: int, h: int, kind: str = "gold") -> Image.Image:
    """Brushed 3D metallic gold or emerald-jade surface with diagonal specular glints."""
    stops = GOLD_STOPS if kind == "gold" else JADE_STOPS
    sheen_rgb = (255, 253, 232) if kind == "gold" else (232, 255, 247)
    im = Image.new("RGBA", (w, h))
    px = im.load()
    assert px is not None
    for y in range(h):
        ty = y / max(1, h - 1)
        base = _multi_gradient(stops, ty)
        # Subtle brushed horizontal micro-grain
        grain = 1.03 if (y // 2) % 2 == 0 else 0.97
        row_rgb = tuple(min(255, round(v * grain)) for v in base)
        for x in range(w):
            # Two crisp diagonal light sweeps across the brushed metal
            diag = (x + y * 1.7) / max(1.0, w + h * 0.6)
            glint = 0.0
            if 0.20 <= diag <= 0.31:
                glint = 0.52 * (1.0 - abs(diag - 0.255) / 0.055)
            elif 0.68 <= diag <= 0.75:
                glint = 0.34 * (1.0 - abs(diag - 0.715) / 0.035)
            rgb = (
                _lerp_rgb((row_rgb[0], row_rgb[1], row_rgb[2]), sheen_rgb, glint)
                if glint > 0
                else (row_rgb[0], row_rgb[1], row_rgb[2])
            )
            px[x, y] = (*rgb, 255)
    return im


def _stepped_mask(w: int, h: int, step: int = 8, pad: int = 0) -> Image.Image:
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    a, b, c, e = pad, pad, w - pad - 1, h - pad - 1
    s = max(2, step - pad // 2)
    d.polygon(
        [
            (a + s, b),
            (c - s, b),
            (c - s, b + s // 2),
            (c, b + s // 2),
            (c, e - s),
            (c - s, e - s),
            (c - s, e),
            (a + s, e),
            (a + s, e - s // 2),
            (a, e - s // 2),
            (a, b + s),
            (a + s, b + s),
        ],
        fill=255,
    )
    return mask


def _metallic_bar(
    canvas: Image.Image, x: int, y: int, w: int, h: int, *, kind: str = "gold", step: int = 6
) -> None:
    """Composite a 3D stepped brushed metallic plate with dark rim & bright inner bevel."""
    outer = _stepped_mask(w, h, step=step, pad=0)
    inner = _stepped_mask(w, h, step=step, pad=2)
    plate = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rim_col = (46, 26, 3, 255) if kind == "gold" else (5, 48, 34, 255)
    plate.paste(rim_col, (0, 0), outer)
    plate.paste(_metallic_texture(w, h, kind), (0, 0), inner)
    canvas.alpha_composite(plate, (x, y))


def _sparkle(canvas: Image.Image, cx: int, cy: int, radius: int, *, warm: bool = True) -> None:
    """Draw a glowing 4-point diamond star flare with soft golden aura."""
    span = radius * 3 + 6
    layer = Image.new("RGBA", (span * 2 + 1, span * 2 + 1), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    ox, oy = span, span
    glow_rgb = (255, 192, 46) if warm else (140, 232, 255)
    # Soft multi-ring radial aura
    for r in range(radius * 2 + 2, 2, -2):
        alpha = round(95 * (1.0 - r / (radius * 2 + 3)) ** 1.7)
        d.ellipse((ox - r, oy - r, ox + r, oy + r), (*glow_rgb, alpha))
    # Crisp 4-point pixel diamond rays + diagonal micro-glints
    core_col = (255, 250, 214, 245) if warm else (235, 252, 255, 245)
    d.polygon(
        [
            (ox, oy - radius - 2),
            (ox + max(2, radius // 4), oy - max(2, radius // 4)),
            (ox + radius + 2, oy),
            (ox + max(2, radius // 4), oy + max(2, radius // 4)),
            (ox, oy + radius + 2),
            (ox - max(2, radius // 4), oy + max(2, radius // 4)),
            (ox - radius - 2, oy),
            (ox - max(2, radius // 4), oy - max(2, radius // 4)),
        ],
        fill=core_col,
    )
    diag = max(2, radius // 2)
    d.line((ox - diag, oy - diag, ox + diag, oy + diag), (*glow_rgb, 210), width=2)
    d.line((ox - diag, oy + diag, ox + diag, oy - diag), (*glow_rgb, 210), width=2)
    d.rectangle((ox - 2, oy - 2, ox + 2, oy + 2), (255, 255, 255, 255))
    canvas.alpha_composite(layer, (cx - ox, cy - oy))


def _throne_aura(canvas: Image.Image, cx: int, cy: int, w: int, h: int) -> None:
    """Radiant Golden Throne ('บัลลังก์ทอง') halo, light pillars & diamond sparkles behind MVP."""
    pad = 42
    aw, ah = w + pad * 2, h + pad * 2
    aura = Image.new("RGBA", (aw, ah), (0, 0, 0, 0))
    d = ImageDraw.Draw(aura)
    # Expanding golden halo rings around the stepped card
    for step_i in range(18, 0, -2):
        alpha = round(26 * (1.0 - step_i / 19.0) ** 1.3)
        d.rounded_rectangle(
            (pad - step_i * 2, pad - step_i * 2, pad + w + step_i * 2, pad + h + step_i * 2),
            radius=18 + step_i,
            fill=(255, 184, 28, alpha),
        )
    # Royal golden crest wings / throne finials peeking at top-left, top-right and crown pedestal
    wing_gold = (238, 182, 52, 225)
    wing_hi = (255, 244, 184, 240)
    wing_dark = (112, 66, 6, 235)
    for sign in (-1, 1):
        wx = aw // 2 + sign * (w // 2 - 3)
        wy = pad + 18
        pts = [
            (wx, wy - 12),
            (wx + sign * 10, wy - 20),
            (wx + sign * 8, wy - 4),
            (wx + sign * 11, wy + 3),
            (wx, wy + 12),
        ]
        d.polygon(pts, fill=wing_gold, outline=wing_dark)
        d.line([pts[0], pts[1], pts[2]], fill=wing_hi, width=2)

    canvas.alpha_composite(aura, (cx - aw // 2, cy - ah // 2))
    # Twinkling diamond sparkles floating around the Golden Throne
    left, top = cx - w // 2, cy - h // 2
    sparkles = [
        (left - 4, top + 14, 9),
        (left + w + 4, top + 22, 10),
        (cx - 34, top - 8, 7),
        (cx + 36, top - 6, 8),
        (left - 6, top + h - 34, 8),
        (left + w + 6, top + h - 46, 9),
        (left + 26, top + h + 3, 6),
        (left + w - 28, top + h + 2, 7),
    ]
    for sx, sy, rad in sparkles:
        _sparkle(canvas, sx, sy, rad, warm=True)


def _header(
    c: Card, gw: int, title: str, accent_from: int, ribbon_text: str, ribbon_w: int
) -> None:
    # Subtle golden light bloom behind masthead
    glow = Image.new("RGBA", (760, 120), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for r in range(56, 8, -6):
        gd.ellipse(
            (380 - r * 5, 60 - r, 380 + r * 5, 60 + r),
            fill=(255, 184, 36, round(18 * (1 - r / 60))),
        )
    c.im.alpha_composite(glow, (540 - 380, 56))

    c.image(_comet(), 83, 38)
    c.text("THE COMET FPL", 139, 39, 372, 46, 36, outline=3, align="left")
    c.text("PREMIER LEAGUE", 867, 39, 335, 44, 32, outline=3, align="right")
    c.text(f"GW {gw}", 1037, 39, 144, 46, 36, "#f6cf65", outline=3, align="right")
    c.image(_arcade_title(title, accent_from, c.gold, 86, 860), 540, 115)

    # 3D Brushed 24K Metallic Gold Ribbon with slanted stripes & sparkles
    y = 203
    rh = 56
    full_w = ribbon_w + 116
    metal = _metallic_texture(full_w, rh, "gold")
    mask = Image.new("L", (full_w, rh), 0)
    border_mask = Image.new("L", (full_w, rh), 0)
    md = ImageDraw.Draw(mask)
    bd = ImageDraw.Draw(border_mask)
    cx_local = full_w // 2
    a, b = cx_local - ribbon_w // 2, cx_local + ribbon_w // 2
    segments = [(a, b), (a - 28, a - 9), (a - 47, a - 36), (b + 9, b + 28), (b + 36, b + 47)]
    for x0, x1 in segments:
        outer_poly = [(x0 + 10, 0), (x1 + 10, 0), (x1 - 10, rh - 1), (x0 - 10, rh - 1)]
        inner_poly = [(x0 + 11, 2), (x1 + 8, 2), (x1 - 11, rh - 3), (x0 - 8, rh - 3)]
        bd.polygon(outer_poly, fill=255)
        md.polygon(inner_poly, fill=255)

    ribbon_layer = Image.new("RGBA", (full_w, rh + 6), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (full_w, rh), (3, 8, 20, 210))
    ribbon_layer.paste(shadow, (0, 5), border_mask)
    rim = Image.new("RGBA", (full_w, rh), (72, 41, 4, 255))
    ribbon_layer.paste(rim, (0, 0), border_mask)
    ribbon_layer.paste(metal, (0, 0), mask)
    c.im.alpha_composite(ribbon_layer, (540 - cx_local, y - rh // 2))
    _sparkle(c.im, 540 - ribbon_w // 2 - 22, y - 18, 7, warm=True)
    _sparkle(c.im, 540 + ribbon_w // 2 + 24, y + 14, 8, warm=True)
    c.text(ribbon_text, 540, y, ribbon_w - 34, 46, 34, "#140b02")


def _footer(c: Card, captured_at: str, finalized: bool) -> None:
    stamp = datetime.fromisoformat(captured_at).astimezone(captions.BANGKOK)
    status = "คะแนนทางการ FPL" if finalized else "คะแนนเบื้องต้น FPL"
    c.draw.line((40, c.h - 72, 1040, c.h - 72), c.table, width=3)
    c.text("www.thecometfpl.com", 41, c.h - 38, 386, 40, 30, c.cyan, align="left")
    c.text(
        f"{status} • อัปเดต {stamp.day} {MONTHS[stamp.month - 1]} {stamp:%H:%M} น.",
        1039,
        c.h - 38,
        620,
        40,
        26,
        SKY,
        weight="Regular",
        align="right",
    )


def _pitch_backdrop(c: Card) -> None:
    """Floodlit championship stadium top merging into a 16-bit perspective emerald pitch."""
    with Image.open(assets.ROOT / "stadiums/night.png") as src:
        gray = ImageOps.grayscale(
            ImageOps.fit(src, (1080, c.h), method=NEAREST, centering=(0.5, 0.25))
        )
    stadium = ImageOps.colorize(gray, "#040d1a", "#fff7cc", mid="#1d6c55", midpoint=108).convert(
        "RGBA"
    )
    c.im.paste(stadium, (0, 0))

    # Darken sky slightly behind header so gold pixel masthead gleams
    top_wash = Image.new("RGBA", (1080, 290), (3, 11, 24, 0))
    td = ImageDraw.Draw(top_wash)
    for y in range(290):
        alpha = round(165 * (1 - y / 290) ** 0.8) if y < 235 else round(155 * ((y - 235) / 55))
        td.line((0, y, 1080, y), (3, 12, 24, min(210, alpha)))
    c.im.alpha_composite(top_wash, (0, 0))

    # 16-bit pixel turf perspective trapezoid (y = 250..1274)
    pitch = Image.new("RGBA", (1080, c.h), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pitch)
    p_top, p_bot = 252, 1272
    bands = [252, 316, 384, 456, 532, 612, 696, 784, 876, 972, 1070, 1170, 1272]
    for idx in range(len(bands) - 1):
        y0, y1 = bands[idx], bands[idx + 1]
        even = idx % 2 == 0
        base_rgb = (12, 68, 49) if even else (17, 86, 62)
        for y in range(y0, y1, 4):
            t = (y - p_top) / (p_bot - p_top)
            # Subtle radial spotlight brightening toward center of the pitch
            glow = 1.08 - 0.16 * abs(t - 0.45)
            fill = tuple(min(255, round(v * glow)) for v in base_rgb) + (246,)
            pd.rectangle((0, y, 1080, min(y1, y + 4) - 1), fill)

    # Perspective pitch markings (4-px chunky pixel lines, soft mint-white)
    line_col = (214, 248, 232, 108)

    def x_persp(nx: float, y: float) -> int:
        # nx in [-1, 1] -> tapers wider toward bottom
        t = (y - p_top) / (p_bot - p_top)
        half_w = 418 + t * 96
        return round(540 + nx * half_w)

    def p_line(nx0: float, y0: int, nx1: float, y1: int, thick: int = 4) -> None:
        steps = max(abs(y1 - y0), abs(round((nx1 - nx0) * 500)), 1) // 3 + 1
        for s in range(steps + 1):
            u = s / max(1, steps)
            yy = round(y0 + (y1 - y0) * u)
            xx = x_persp(nx0 + (nx1 - nx0) * u, yy)
            pd.rectangle(
                (xx - thick // 2, yy - thick // 2, xx + thick // 2, yy + thick // 2), line_col
            )

    # Touchlines, goal lines & halfway line
    p_line(-1.0, 264, 1.0, 264)
    p_line(-1.0, 1256, 1.0, 1256)
    p_line(-1.0, 264, -1.0, 1256)
    p_line(1.0, 264, 1.0, 1256)
    p_line(-1.0, 748, 1.0, 748)

    # Top GK penalty box & 6-yard box
    p_line(-0.46, 264, -0.46, 424)
    p_line(0.46, 264, 0.46, 424)
    p_line(-0.46, 424, 0.46, 424)
    p_line(-0.22, 264, -0.22, 330)
    p_line(0.22, 264, 0.22, 330)
    p_line(-0.22, 330, 0.22, 330)

    # Bottom FWD penalty box
    p_line(-0.48, 1086, -0.48, 1256)
    p_line(0.48, 1086, 0.48, 1256)
    p_line(-0.48, 1086, 0.48, 1086)

    # Perspective center circle & penalty arcs
    pd.ellipse((540 - 158, 748 - 52, 540 + 158, 748 + 52), outline=line_col, width=4)
    pd.ellipse((540 - 7, 748 - 5, 540 + 7, 748 + 5), fill=line_col)
    pd.arc((540 - 92, 424 - 28, 540 + 92, 424 + 32), start=12, end=168, fill=line_col, width=4)
    pd.arc((540 - 104, 1086 - 34, 540 + 104, 1086 + 34), start=192, end=348, fill=line_col, width=4)

    # Dark footer vignette below y=1258
    pd.rectangle((0, 1264, 1080, c.h), (4, 13, 26, 248))
    c.im.alpha_composite(pitch, (0, 0))


def _boost_vivid(hex_color: str) -> tuple[int, int, int]:
    """Boost dark or desaturated club colours into high-energy cinema neon lighting."""
    import colorsys

    r, g, b = ImageColor.getrgb(hex_color)[:3]
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if s < 0.18:
        # White/black clubs get crisp icy electric blue-silver stadium plasma
        return (110, 195, 255)
    s = min(1.0, max(0.78, s * 1.18))
    v = min(1.0, max(0.88, v * 1.15))
    rr, gg, bb = colorsys.hsv_to_rgb(h, s, v)
    return (round(rr * 255), round(gg * 255), round(bb * 255))


def _action_rim_color(primary_rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """Pick explosive action-movie complementary rim light (fiery magma vs plasma cyan)."""
    r, _, b = primary_rgb
    # Warm red/claret/amber kits get electric plasma-cyan/gold contrast; cool kits get fiery amber-flame!
    return (46, 226, 255) if r > b + 45 else (255, 136, 28)


def _action_card_bg(
    w: int,
    h: int,
    primary: str,
    secondary: str,
    *,
    mvp: bool = False,
    seed: int = 0,
) -> Image.Image:
    """Explosive action-movie poster card backdrop (or 24K Golden Throne sunburst for MVP)."""
    _ = secondary
    plate = _impact_plate()
    if seed % 2 == 1:
        plate = ImageOps.mirror(plate)
    # Crop tightly into the central lightning + fire explosion core of impact.png
    pw, ph = plate.size
    shift_x = ((seed * 37) % 11 - 5) * 0.015
    crop_box = (
        round(pw * (0.14 + shift_x)),
        round(ph * 0.11),
        round(pw * (0.86 + shift_x)),
        round(ph * 0.63),
    )
    core = ImageOps.fit(plate.crop(crop_box), (w, h), method=NEAREST)
    gray = ImageOps.grayscale(core)

    # Render on a chunky 2px arcade pixel grid for authentic 16-bit texture + speed
    gw, gh = max(32, w // 2), max(28, h // 2)
    g_small = gray.resize((gw, gh), NEAREST)
    g_px = g_small.load()
    assert g_px is not None

    out = Image.new("RGBA", (gw, gh))
    px = out.load()
    assert px is not None

    main_rgb = (242, 178, 38) if mvp else _boost_vivid(primary)
    rim_rgb = (255, 232, 132) if mvp else _action_rim_color(main_rgb)
    dark_rgb = (20, 11, 2) if mvp else (4, 8, 22)
    hot_rgb = (255, 252, 224) if mvp else (255, 248, 230)

    cx, cy = gw * 0.5, gh * 0.58
    max_d = hypot(cx, cy) or 1.0

    for y in range(gh):
        ny = y / max(1, gh - 1)
        for x in range(gw):
            nx = x / max(1, gw - 1)
            dx, dy = x - cx, y - cy
            dist_n = hypot(dx, dy) / max_d
            angle = atan2(dy, dx)

            # High-contrast S-curve on impact.png lightning & flame filaments
            lum = g_px[x, y] / 255.0
            energy = min(1.0, max(0.0, (lum - 0.14) / 0.72) ** 1.25)

            # Radial action-poster speed-rays bursting from behind player's torso
            ray_wave = 0.5 + 0.5 * sin(angle * (14 if mvp else 16) + (seed % 7) * 0.9)
            ray_boost = (ray_wave**3.2) * max(0.0, 1.0 - dist_n * 0.95) * (0.44 if mvp else 0.34)

            # Golden Throne vertical cathedral light pillars behind MVP
            throne_pillar = 0.0
            if mvp:
                ax = abs(nx - 0.5)
                if 0.18 <= ax <= 0.24 or ax <= 0.06:
                    throne_pillar = 0.24 * (1.0 - ny * 0.55)
                # Halo ring behind MVP head/shoulders
                ring_d = abs(dist_n - 0.44)
                if ring_d < 0.065:
                    throne_pillar += 0.32 * (1.0 - ring_d / 0.065)

            # Center flash behind character shoulders
            core_bloom = max(0.0, 1.0 - dist_n * 1.32) ** 1.8 * (0.46 if mvp else 0.32)
            total = min(1.0, energy * 0.88 + ray_boost + core_bloom + throne_pillar)

            # Diagonal split between vivid club neon and fiery/electric action rim light
            mix = max(0.0, min(1.0, (nx * 0.72 + (1.0 - ny) * 0.28 - 0.18) / 0.64))
            mid_tone = _lerp_rgb(main_rgb, rim_rgb, mix if not mvp else mix * 0.45)

            if total < 0.46:
                rgb = _lerp_rgb(dark_rgb, mid_tone, total / 0.46)
            elif total < 0.82:
                rgb = _lerp_rgb(mid_tone, hot_rgb, (total - 0.46) / 0.36 * 0.65)
            else:
                rgb = _lerp_rgb(mid_tone, hot_rgb, 0.65 + (total - 0.82) / 0.18 * 0.35)

            # Subtle cinematic edge vignette so frame & player face pop cleanly
            vig = 1.0 - 0.38 * max(0.0, dist_n - 0.58) / 0.42
            px[x, y] = (
                min(255, round(rgb[0] * vig)),
                min(255, round(rgb[1] * vig)),
                min(255, round(rgb[2] * vig)),
                255,
            )

    bg = out.resize((w, h), NEAREST)

    # Alpha-composited cinema sparks, glowing embers & micro-flares (never overwrite RGBA!)
    fx_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fx_layer)
    spark_count = 18 if mvp else 14
    for i in range(spark_count):
        sx = round(((seed * 53 + i * 67 + 19) % 97) / 97.0 * (w - 20)) + 10
        sy = round(((seed * 29 + i * 43 + 11) % 89) / 89.0 * (h - 22)) + 10
        # Keep center face zone clearer so sparks frame the hero cleanly
        if 0.32 * w < sx < 0.68 * w and 0.18 * h < sy < 0.72 * h and i % 2 == 0:
            sx = sx - round(w * 0.26) if sx < w * 0.5 else sx + round(w * 0.26)
            sx = max(8, min(w - 9, sx))
        glow_c = (255, 190, 42) if (mvp or i % 2 == 0) else rim_rgb
        core_c = (255, 252, 224) if (mvp or i % 2 == 0) else (235, 250, 255)
        # Soft radial ember halo + diagonal action streak + hot 2px core
        for rad, alp in ((6, 36), (4, 78), (2, 160)):
            fd.ellipse((sx - rad, sy - rad, sx + rad, sy + rad), (*glow_c, alp))
        fd.line((sx - 6, sy + 7, sx + 1, sy - 1), (*glow_c, 125), width=2)
        fd.rectangle((sx - 1, sy - 1, sx + 1, sy + 1), (*core_c, 245))

    bg.alpha_composite(fx_layer)
    if mvp:
        _sparkle(bg, round(w * 0.15), round(h * 0.24), 6, warm=True)
        _sparkle(bg, round(w * 0.85), round(h * 0.20), 7, warm=True)
        _sparkle(bg, round(w * 0.20), round(h * 0.74), 5, warm=True)
    else:
        _sparkle(bg, round(w * (0.16 if seed % 2 == 0 else 0.84)), round(h * 0.24), 5, warm=False)
    return bg


def _paste_hero_with_aura(
    c: Card,
    sprite: Image.Image,
    cx: int,
    cy: int,
    *,
    mvp: bool,
    rim_hex: str,
) -> None:
    """Add an electric/golden rim-light aura around the player before compositing."""
    pad = 8
    alpha = ImageOps.expand(sprite.getchannel("A"), border=pad)
    aura_rgb = (255, 214, 74) if mvp else _boost_vivid(rim_hex)
    outer_glow = Image.new("RGBA", alpha.size, (*aura_rgb, 120 if mvp else 92))
    outer_glow.putalpha(
        alpha.filter(ImageFilter.MaxFilter(9)).point(lambda p: round(p * (0.58 if mvp else 0.44)))
    )
    c.image(outer_glow, cx, cy)

    bright_rim = Image.new("RGBA", alpha.size, (255, 248, 200) if mvp else (*aura_rgb, 210))
    bright_rim.putalpha(
        alpha.filter(ImageFilter.MaxFilter(5)).point(lambda p: round(p * (0.85 if mvp else 0.62)))
    )
    c.image(bright_rim, cx, cy)

    sil = Image.new("RGBA", sprite.size, BLACK)
    sil.putalpha(sprite.getchannel("A"))
    c.image(sil, cx + 3, cy + 2)
    c.image(sprite, cx, cy)


def _pitch_card(
    c: Card,
    season: str,
    player: Json,
    cx: int,
    cy: int,
    w: int,
    h: int,
) -> None:
    left, top = cx - w // 2, cy - h // 2
    mvp = bool(player.get("is_mvp"))
    tones = CLUBS.get(str(player["team_code"]), ["#1d56f0", "#ffd034"])
    primary, secondary = tones[0], tones[1] if len(tones) > 1 else tones[0]

    if mvp:
        _throne_aura(c.im, cx, cy, w, h)

    # Drop shadow + stepped arcade frame (24K Brushed Metallic Gold Throne for MVP)
    c.panel(left, top + 6, w, h, BLACK, step=8)
    if mvp:
        _metallic_bar(c.im, left, top, w, h, kind="gold", step=8)
        c.panel(left + 5, top + 5, w - 10, h - 10, "#0b0803", edge="#5c3604", step=6)
    else:
        c.panel(left, top, w, h, "#071326", edge="#4b89b8", step=8)

    # Dedicated top meta bar so club & ownership pills never touch portrait hair
    meta_top = top + 6
    meta_h = 28
    c.draw.rectangle(
        (left + 6, meta_top, left + w - 7, meta_top + meta_h), "#171004" if mvp else "#050d1e"
    )
    bar_accent = "#f5c856" if mvp else primary
    c.draw.rectangle((left + 7, meta_top + 3, left + 12, meta_top + meta_h - 3), bar_accent)
    c.text(player["club"], left + 17, meta_top + meta_h // 2, 72, 24, 22, WHITE, align="left")

    own_val = player["ownership"]
    own_txt = f"{own_val:.0f}%" if own_val >= 10 else f"{own_val:.1f}%"
    own_col = "#fae084" if own_val >= 25 else "#7ce8ff" if own_val < 5 else SKY
    c.text(own_txt, left + w - 12, meta_top + meta_h // 2, 82, 24, 22, own_col, align="right")

    art_top = meta_top + meta_h + 1
    art_h = h - 84 - meta_h - 1
    bg = _action_card_bg(w - 12, art_h, primary, secondary, mvp=mvp, seed=int(player["code"]))
    c.im.paste(bg, (left + 6, art_top))
    c.draw.line(
        (left + 6, art_top - 1, left + w - 7, art_top - 1),
        "#b88418" if mvp else "#244773",
        width=1,
    )

    sprite, kind = _resolve_player_sprite(
        c.registry, season, player, w - 16, art_h - 4, demo=c.demo
    )
    sy = art_top + art_h - sprite.height // 2 - (0 if kind == "portrait" else 3)
    _paste_hero_with_aura(c, sprite, cx, sy, mvp=mvp, rim_hex=primary)

    # Name strip
    name_top = art_top + art_h
    c.draw.rectangle(
        (left + 6, name_top, left + w - 7, name_top + 37), "#120c03" if mvp else "#061022"
    )
    c.draw.rectangle(
        (left + 6, name_top, left + w - 7, name_top + 2), "#f6d36b" if mvp else primary
    )
    c.text(player["name"], cx, name_top + 19, w - 18, 31, 25, "#fff8dc" if mvp else WHITE)

    # Points strip (3D Brushed Metallic Gold for MVP, Brushed Metallic Jade for XI stars)
    pts_top = name_top + 37
    _metallic_bar(c.im, left + 5, pts_top, w - 10, 38, kind="gold" if mvp else "jade", step=6)
    c.text(
        f"{player['pts']} แต้ม",
        cx,
        pts_top + 19,
        w - 22,
        31,
        26,
        "#1a0e02" if mvp else "#031710",
    )

    if mvp:
        c.image(_crown(3), cx, top - 7)


def render_dream_xi(
    summary: Json,
    *,
    registry: Path | None = None,
    demo: bool = False,
    size: tuple[int, int] = (1080, 1350),
) -> bytes:
    """Render a 1080x1350 4:5 FPL Pitch Formation Team of the Week graphic."""
    w, h = size
    card = Card(round(1080 * h / w), "classic", registry, demo)
    _pitch_backdrop(card)

    avg = summary.get("average_score")
    avg_part = f"  •  ค่าเฉลี่ย {avg}" if isinstance(avg, int) and avg > 0 else ""
    prefix = "ทีมยอดเยี่ยม" if summary.get("finalized") else "ทีมยอดเยี่ยม (เบื้องต้น)"
    ribbon = f"{prefix} GW{summary['gw']}  •  รวม {summary['total_points']} คะแนน{avg_part}"
    _header(card, int(summary["gw"]), "DREAM XI", 6, ribbon, 920)

    row_centers = [366, 615, 865, 1116]
    card_h = 228
    for row_y, pos in zip(row_centers, ("GK", "DEF", "MID", "FWD"), strict=True):
        line = summary["lines"][pos]
        n = len(line)
        card_w = 192 if n >= 5 else 206
        gap = 14 if n >= 5 else 26 if n == 4 else 42 if n == 3 else 64
        total_w = n * card_w + (n - 1) * gap
        start_x = 540 - total_w // 2 + card_w // 2
        for idx, p in enumerate(line):
            _pitch_card(
                card, summary["season"], p, start_x + idx * (card_w + gap), row_y, card_w, card_h
            )

    _footer(card, summary["captured_at"], bool(summary.get("finalized")))
    result = card.im.convert("RGB")
    if result.size != (w, h):
        result = result.resize((w, h), LANCZOS)
    buf = io.BytesIO()
    result.save(buf, "PNG", compress_level=3)
    return buf.getvalue()


def _hauler_backdrop(c: Card) -> None:
    """High-octane Royal Obsidian, Electric Indigo & Molten 24K Gold action arena."""
    impact_gray = ImageOps.grayscale(
        ImageOps.fit(_impact_plate(), (1080, c.h), method=NEAREST, centering=(0.5, 0.34))
    )
    left_light = ImageOps.colorize(impact_gray, "#040616", "#e9e0ff", mid="#4324a8", midpoint=106)
    right_light = ImageOps.colorize(impact_gray, "#0c0702", "#fff8dc", mid="#c88814", midpoint=102)
    mask = Image.new("L", (216, c.h // 5))
    mask.putdata(
        [
            max(0, min(255, (x - 108 + (y - mask.height // 2) // 4) * 5 + 128))
            for y in range(mask.height)
            for x in range(216)
        ]
    )
    arena = Image.composite(right_light, left_light, mask.resize((1080, c.h), NEAREST)).convert(
        "RGBA"
    )
    c.im.paste(arena, (0, 0))

    scrim = Image.new("RGBA", (1080, c.h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    for y in range(c.h):
        alpha = 132 if y < 235 else min(210, round(154 + (y - 235) * 54 / (c.h - 235)))
        sd.line((0, y, 1080, y), (6, 8, 22, alpha))
    c.im.alpha_composite(scrim, (0, 0))


def _hauler_card(
    c: Card,
    season: str,
    player: Json,
    cx: int,
    cy: int,
    w: int,
    h: int,
) -> None:
    left, top = cx - w // 2, cy - h // 2
    wide = w >= 800
    mvp = bool(player.get("is_mvp"))
    tones = CLUBS.get(str(player["team_code"]), ["#1d56f0", "#ffd034"])
    primary, secondary = tones[0], tones[1] if len(tones) > 1 else tones[0]

    if mvp:
        _throne_aura(c.im, cx, cy, w, h)

    c.panel(left, top + 7, w, h, BLACK, step=10)
    if mvp:
        _metallic_bar(c.im, left, top, w, h, kind="gold", step=10)
        c.panel(left + 5, top + 5, w - 10, h - 10, "#0f0b04", edge="#613904", step=8)
    else:
        c.panel(left, top, w, h, "#081026", edge="#4b6fb0", step=10)

    name_h = 56 if not wide else 62
    body_h = h - name_h - 12
    art_w = 320 if wide else 174
    bg = _action_card_bg(art_w, body_h, primary, secondary, mvp=mvp, seed=int(player["code"]))
    c.im.paste(bg, (left + 8, top + 6))
    divider_col = "#eab538" if mvp else primary
    c.draw.rectangle((left + 8 + art_w, top + 8, left + 10 + art_w, top + 4 + body_h), divider_col)

    sprite, kind = _resolve_player_sprite(
        c.registry, season, player, art_w - 10, body_h - 6, demo=c.demo
    )
    art_cx = left + 8 + art_w // 2
    art_cy = top + 6 + body_h - sprite.height // 2 - (0 if kind == "portrait" else 6)
    _paste_hero_with_aura(c, sprite, art_cx, art_cy, mvp=mvp, rim_hex=primary)

    if mvp:
        c.image(_crown(3), left + 34, top + 19)

    # Right stats column (with subtle radial action sheen behind the points)
    info_left = left + 18 + art_w
    info_right = left + w - 16
    info_w = info_right - info_left
    info_cx = (info_left + info_right) // 2

    # 1. Match score pill at top
    c.text(
        f"{player['club']}  •  {player['match']}",
        info_cx,
        top + 32,
        info_w - 6,
        32,
        26 if wide else 23,
        "#f7df94" if mvp else SKY,
    )

    # 2. Giant Points badge (3D Metallic Gold plate for MVP, glowing emerald for co-stars)
    pts_y = top + (body_h // 2) - (16 if player.get("tags") else 0)
    if mvp:
        pts_plate_w = min(info_w - 8, 266 if wide else 236)
        _metallic_bar(
            c.im, info_cx - pts_plate_w // 2, pts_y - 40, pts_plate_w, 54, kind="gold", step=7
        )
        _sparkle(c.im, info_cx + pts_plate_w // 2 - 4, pts_y - 38, 6, warm=True)
        c.text(
            f"{player['pts']} คะแนน",
            info_cx,
            pts_y - 13,
            pts_plate_w - 18,
            46,
            44 if wide else 37,
            "#170c01",
        )
    else:
        c.text(
            f"{player['pts']} คะแนน",
            info_cx,
            pts_y - 14,
            info_w - 6,
            62,
            54 if wide else 44,
            "#47f7b8",
            outline=3,
        )

    # 3. Ownership highlight pill (Brushed Metallic Gold rim!)
    own_y = pts_y + 39
    pill_w = min(info_w - 12, 248 if wide else 218)
    _metallic_bar(c.im, info_cx - pill_w // 2, own_y - 20, pill_w, 40, kind="gold", step=6)
    c.panel(info_cx - pill_w // 2 + 3, own_y - 17, pill_w - 6, 34, "#12172e", step=5)
    c.text(
        f"คนถือ {player['ownership']:.1f}%",
        info_cx,
        own_y,
        pill_w - 20,
        30,
        26 if wide else 23,
        "#fae28c",
    )

    # 4. Verified achievement summary line
    tags = player.get("tags") or []
    if tags:
        candidates = [" • ".join(tags[:3]), " · ".join(tags[:3]), " • ".join(tags[:2]), tags[0]]
        for label in candidates:
            try:
                c.text(
                    label,
                    info_cx,
                    top + body_h - 19,
                    info_w - 4,
                    34,
                    25 if wide else 23,
                    WHITE,
                    weight="Regular",
                )
                break
            except LayoutError:
                continue

    # Bottom full-width Name & Position bar
    bar_top = top + 6 + body_h
    c.draw.rectangle(
        (left + 6, bar_top, left + w - 7, top + h - 6), "#140d03" if mvp else "#050b1c"
    )
    c.draw.rectangle((left + 6, bar_top, left + w - 7, bar_top + 3), "#f6d36b" if mvp else primary)
    c.text(
        player["name"].upper(),
        left + 20,
        bar_top + name_h // 2 - 2,
        w - 120,
        40,
        36 if wide else 31,
        "#fff7db" if mvp else WHITE,
        align="left",
    )
    pos_w = 80
    px0 = left + w - 14 - pos_w
    py0 = bar_top + (name_h - 34) // 2 - 1
    if mvp:
        _metallic_bar(c.im, px0, py0, pos_w, 34, kind="gold", step=5)
        c.text(player["pos"], px0 + pos_w // 2, py0 + 17, pos_w - 8, 30, 24, "#1a0e02")
    else:
        c.panel(px0, py0, pos_w, 34, primary, step=5)
        c.text(player["pos"], px0 + pos_w // 2, py0 + 17, pos_w - 8, 30, 24, WHITE)


def render_haulers(
    summary: Json,
    *,
    registry: Path | None = None,
    demo: bool = False,
    size: tuple[int, int] = (1080, 1350),
) -> bytes:
    """Render a 1080x1350 4:5 Matchday Popular Haulers celebration cover."""
    players = summary["players"]
    if not players:
        raise LayoutError("No popular haulers met the threshold for this matchday")

    w, h = size
    card = Card(round(1080 * h / w), "classic", registry, demo)
    _hauler_backdrop(card)

    night = date.fromisoformat(summary["night_bkk"])
    night_str = f"คืน {night.day} {MONTHS[night.month - 1]} {night.year}"
    ribbon = f"ตัวแบกขวัญใจมหาชน  •  {night_str}  •  {len(players)} แข้งแต้มแตก"
    _header(card, int(summary["gw"]), "TOP HAULS", 4, ribbon, 900)

    top_y, bot_y = 254, 1254
    avail_h = bot_y - top_y
    n = len(players)

    if n <= 3:
        gap = 22
        ch = min(440, (avail_h - (n - 1) * gap) // n)
        start_y = top_y + (avail_h - (n * ch + (n - 1) * gap)) // 2 + ch // 2
        for i, p in enumerate(players):
            _hauler_card(card, summary["season"], p, 540, start_y + i * (ch + gap), 996, ch)
    elif n == 4:
        gap_x, gap_y = 18, 22
        cw, ch = 490, (avail_h - gap_y) // 2
        for i, p in enumerate(players):
            r, col = divmod(i, 2)
            cx = 540 + (-1 if col == 0 else 1) * (cw // 2 + gap_x // 2)
            cy = top_y + ch // 2 + r * (ch + gap_y)
            _hauler_card(card, summary["season"], p, cx, cy, cw, ch)
    elif n == 5:
        gap_x, gap_y = 18, 16
        ch = (avail_h - 2 * gap_y) // 3
        _hauler_card(card, summary["season"], players[0], 540, top_y + ch // 2, 998, ch)
        cw = 490
        for i, p in enumerate(players[1:]):
            r, col = divmod(i, 2)
            cx = 540 + (-1 if col == 0 else 1) * (cw // 2 + gap_x // 2)
            cy = top_y + ch + gap_y + ch // 2 + r * (ch + gap_y)
            _hauler_card(card, summary["season"], p, cx, cy, cw, ch)
    else:
        # 6 cards -> clean 3x2 grid of 490x320 hero cards
        shown = players[:6]
        gap_x, gap_y = 18, 16
        cw, ch = 490, (avail_h - 2 * gap_y) // 3
        for i, p in enumerate(shown):
            r, col = divmod(i, 2)
            cx = 540 + (-1 if col == 0 else 1) * (cw // 2 + gap_x // 2)
            cy = top_y + ch // 2 + r * (ch + gap_y)
            _hauler_card(card, summary["season"], p, cx, cy, cw, ch)

    _footer(card, summary["captured_at"], bool(summary.get("finalized")))
    result = card.im.convert("RGB")
    if result.size != (w, h):
        result = result.resize((w, h), LANCZOS)
    buf = io.BytesIO()
    result.save(buf, "PNG", compress_level=3)
    return buf.getvalue()


def compose_dream_xi_caption(summary: Json) -> str:
    gw = summary["gw"]
    avg = summary.get("average_score")
    note = "" if summary.get("finalized") else " (คะแนนเบื้องต้น รอ FPL ยืนยันขั้นสุดท้าย)"
    avg_line = f" • ค่าเฉลี่ยทั่วโลก {avg} คะแนน" if isinstance(avg, int) and avg > 0 else ""

    lines = [
        "ขอแสดงความยินดีกับทุกท่านที่มีนักเตะเหล่านี้ในทีมด้วยครับ! 🎉🏆",
        "",
        f"ทีมยอดเยี่ยมประจำสัปดาห์ พรีเมียร์ลีก GW{gw}{note}",
        f"ระบบ {summary['formation']} • กดรวมกัน {summary['total_points']} คะแนน{avg_line}",
    ]
    for pos in ("GK", "DEF", "MID", "FWD"):
        lines.append("")
        lines.append(f"▸ {POS_TH[pos]} ({pos})")
        for p in summary["lines"][pos]:
            crown = " 👑" if p.get("is_mvp") else ""
            detail = f" — {', '.join(p['tags'])}" if p.get("tags") else ""
            lines.append(
                f"• {p['name']} ({p['club']}) : {p['pts']} คะแนน{crown} | คนถือ {p['ownership']:.1f}%{detail}"
            )

    lines.extend(
        [
            "",
            "ใน 11 คนนี้ ทีมของเพื่อน ๆ มีติดกันกี่ตัว และใครตั้งกัปตันเข้าเป้าบ้าง มาขิงคะแนนวีคนี้กันหน่อยครับ 👇🔥",
            "",
            captions.SITE,
            f"{captions.HASHTAGS} #DreamTeam #GW{gw}",
        ]
    )
    return "\n".join(lines)


def compose_haulers_caption(summary: Json) -> str:
    gw = summary["gw"]
    night = date.fromisoformat(summary["night_bkk"])
    night_str = f"คืนวันที่ {night.day} {MONTHS[night.month - 1]} {night.year}"
    note = "" if summary.get("finalized") else "\n(หมายเหตุ: คะแนนโบนัสเบื้องต้นจาก FPL)"

    lines = [
        "ตื่นเช้ามายิ้มหวาน! ขอแสดงความยินดีกับทุกท่านที่มีตัวแบกขวัญใจมหาชนเมื่อคืนด้วยครับ 🎉🔥",
        "",
        f"สรุปแข้งยอดนิยมแต้มแตก พรีเมียร์ลีก GW{gw} • {night_str} ({summary['fixture_count']} คู่)",
        "",
    ]
    for p in summary["players"]:
        crown = " 👑" if p.get("is_mvp") else ""
        detail = f" ({', '.join(p['tags'])})" if p.get("tags") else ""
        lines.append(
            f"• {p['name']} ({p['club']}) — {p['pts']} คะแนน{crown} | คนถือ {p['ownership']:.1f}%{detail}"
        )

    if note:
        lines.append(note)
    lines.extend(
        [
            "",
            "เมื่อคืนใครมีกี่ตัวในลิสต์นี้ หรือใครปลอกแขนกัปตันเข้าเต็ม ๆ มาเช็กชื่อรับแต้มกันหน่อยครับ 👇⚽",
            "",
            captions.SITE,
            f"{captions.HASHTAGS} #GW{gw}",
        ]
    )
    return "\n".join(lines)


def _has_bonus(fixture: Json) -> bool:
    return any(
        s.get("identifier") == "bonus" and (s.get("h") or s.get("a"))
        for s in (fixture.get("stats") or [])
    )


def _dispatch_recap_media(
    db: Connection,
    svc: Delivery,
    publisher: FacebookPublisher | MockPublisher,
    *,
    recap_key: str,
    kind: str,
    season: str,
    gw: int,
    night_bkk: str | None,
    images: list[bytes],
    caption_text: str,
    alt_texts: list[str],
    now: datetime,
) -> bool:
    with write(db):
        if db.execute("SELECT 1 FROM recaps WHERE recap_key=?", (recap_key,)).fetchone():
            return False
        if not svc.capacity(now):
            return False
        db.execute(
            """INSERT INTO recaps(recap_key,page,kind,season,gw,night_bkk,state,detail,updated)
            VALUES(?,?,?,?,?,?,'publishing','',?)""",
            (recap_key, svc.cfg.page, kind, season, gw, night_bkk, utc(now)),
        )
        event(db, now, None, "recap_publishing", recap_key)

    def guard() -> None:
        cur = svc.clock()
        row = db.execute("SELECT state FROM recaps WHERE recap_key=?", (recap_key,)).fetchone()
        if (
            svc.paused()
            or not svc.cfg.enabled
            or svc.p.mode != "FULL_AUTO"
            or not row
            or row[0] != "publishing"
            or not timedelta(0) <= cur - now <= minutes(3)
        ):
            raise PublishError("dispatch_guard")

    try:
        publisher.before_write = guard  # type: ignore[attr-defined]
        guard()
        receipt = publisher.publish(images, caption_text, alt_texts)
        if not receipt.get("post_id") or receipt.get("page_id") != svc.cfg.page:
            raise PublishError("receipt_mismatch", ambiguous=True)
    except PublishError as exc:
        state = "uncertain" if exc.ambiguous else "failed"
        with write(db):
            if exc.ambiguous:
                db.execute(
                    "UPDATE recaps SET state=?,detail=?,updated=? WHERE recap_key=?",
                    (
                        state,
                        encode({"reason": str(exc), "receipt": exc.receipt}),
                        utc(svc.clock()),
                        recap_key,
                    ),
                )
            else:
                # Non-ambiguous failure (e.g. temporary rate limit): release claim for next tick
                db.execute(
                    "DELETE FROM recaps WHERE recap_key=? AND state='publishing'", (recap_key,)
                )
            event(
                db,
                svc.clock(),
                None,
                "recap_error",
                {"key": recap_key, "state": state, "reason": str(exc)},
            )
        return False
    except Exception:
        with write(db):
            db.execute(
                "UPDATE recaps SET state='uncertain',detail='unknown_dispatch_result',updated=? WHERE recap_key=?",
                (utc(svc.clock()), recap_key),
            )
            event(db, svc.clock(), None, "recap_error", {"key": recap_key, "state": "uncertain"})
        return False

    done = svc.clock()
    with write(db):
        db.execute(
            """UPDATE recaps SET state='published',post_id=?,published=?,detail=?,updated=?
            WHERE recap_key=?""",
            (
                receipt["post_id"],
                receipt.get("published_at") or utc(done),
                encode(receipt),
                utc(done),
                recap_key,
            ),
        )
        event(db, done, None, "recap_published", {"key": recap_key, "post_id": receipt["post_id"]})
    return True


def _dispatch_recap(
    db: Connection,
    svc: Delivery,
    publisher: FacebookPublisher | MockPublisher,
    *,
    recap_key: str,
    kind: str,
    season: str,
    gw: int,
    night_bkk: str | None,
    png_bytes: bytes,
    caption_text: str,
    alt_text: str,
    now: datetime,
) -> bool:
    return _dispatch_recap_media(
        db,
        svc,
        publisher,
        recap_key=recap_key,
        kind=kind,
        season=season,
        gw=gw,
        night_bkk=night_bkk,
        images=[png_bytes],
        caption_text=caption_text,
        alt_texts=[alt_text],
        now=now,
    )


def render_daily_schedule(
    matches: list[Json],
    *,
    theme: str = "classic",
    registry: Path | None = None,
    demo: bool = False,
) -> bytes:
    """Render a single 1080x1350 full-day Matchday schedule cover across 2..10 fixtures."""
    if not 2 <= len(matches) <= 10:
        raise LayoutError("Daily schedule cover requires between 2 and 10 fixtures")
    ordered = sorted(matches, key=lambda m: (instant(m["kickoff_time"]), int(m["fixture"])))
    blob = render(
        ordered,
        layout="poster",
        theme=theme,
        registry=registry,
        demo=demo,
        size=(1080, 1350),
    )
    with Image.open(io.BytesIO(blob)) as im:
        if im.format != "PNG" or im.size != (1080, 1350) or len(blob) > 9_900_000:
            raise ValueError("invalid_daily_schedule_image")
        im.verify()
    return blob


def compose_daily_schedule_caption(matches: list[Json]) -> str:
    """Deterministic Thai full-day schedule caption grouping fixtures by kickoff time."""
    if len(matches) < 2:
        raise ValueError("Daily schedule caption requires at least 2 fixtures")
    ordered = sorted(matches, key=lambda m: (instant(m["kickoff_time"]), int(m["fixture"])))
    first_ko = instant(ordered[0]["kickoff_time"]).astimezone(BKK)
    last_ko = instant(ordered[-1]["kickoff_time"]).astimezone(BKK)
    gws = sorted({int(m["gw"]) for m in ordered})
    gw_label = "/".join(f"GW{g}" for g in gws)

    if first_ko.date() == last_ko.date():
        if first_ko.hour < 8:
            night_d = first_ko.date() - timedelta(days=1)
            date_line = (
                f"คืน{DAYS_TH[night_d.weekday()]} {night_d.day} {captions.MONTHS[night_d.month - 1]} "
                f"ต่อเช้ามืดวันที่ {first_ko.day} {captions.MONTHS[first_ko.month - 1]} {first_ko.year} ตามเวลาไทย"
            )
        else:
            date_line = (
                f"{DAYS_TH[first_ko.weekday()]} {first_ko.day} "
                f"{captions.MONTHS[first_ko.month - 1]} {first_ko.year} ตามเวลาไทย"
            )
    else:
        date_line = (
            f"{DAYS_TH[first_ko.weekday()]} {first_ko.day} {captions.MONTHS[first_ko.month - 1]} "
            f"ต่อคืนเช้ามืดวันที่ {last_ko.day} {captions.MONTHS[last_ko.month - 1]} {last_ko.year} ตามเวลาไทย"
        )

    lead = (
        f"เช็กโปรแกรมพรีเมียร์ลีกวันนี้ อัดแน่นครบทั้ง {len(ordered)} คู่ รอเชียร์คู่ไหนกันบ้างครับ 👀⚽"
        if len(ordered) >= 4
        else f"เช็กโปรแกรมพรีเมียร์ลีกคืนนี้ ครบทั้ง {len(ordered)} คู่ รอเชียร์คู่ไหนกันบ้างครับ 👀⚽"
    )
    lines = [
        lead,
        "",
        f"โปรแกรมพรีเมียร์ลีก {gw_label} • {date_line}",
    ]
    slots: dict[datetime, list[Json]] = {}
    for m in ordered:
        ko = instant(m["kickoff_time"]).astimezone(BKK)
        slots.setdefault(ko, []).append(m)

    for ko, group in slots.items():
        lines.append("")
        if ko.date() != first_ko.date():
            lines.append(
                f"⏰ เวลา {ko:%H:%M} น. (เช้ามืดวันที่ {ko.day} {captions.MONTHS[ko.month - 1]})"
            )
        else:
            lines.append(f"⏰ เวลา {ko:%H:%M} น.")
        for m in group:
            lines.append(f"• {m['home']['name']} พบ {m['away']['name']}")

    lines.extend(
        [
            "",
            "ส่วนเจาะลึกฟอร์ม 5 นัดหลังและค่าเฉลี่ย xG / xGC รายคู่ รอติดตามในโพสต์ก่อนเตะแต่ละรอบได้เลยครับ 🔥",
            "",
            "วันนี้ทีม FPL ของเพื่อน ๆ มีนักเตะลงสนามกี่คน ลุ้นกัปตันคู่ไหนกันบ้างครับ?",
            "",
            captions.SITE,
            " ".join([captions.HASHTAGS, "#PremierLeague", *[f"#GW{g}" for g in gws]]),
        ]
    )
    return "\n".join(lines)


def compose_daily_schedule_alt(matches: list[Json]) -> str:
    ordered = sorted(matches, key=lambda m: (instant(m["kickoff_time"]), int(m["fixture"])))
    gws = sorted({int(m["gw"]) for m in ordered})
    gw_label = "/".join(f"GW{g}" for g in gws)
    items = ", ".join(
        f"{m['home']['name']} พบ {m['away']['name']} "
        f"({instant(m['kickoff_time']).astimezone(BKK):%d/%m %H:%M} น.)"
        for m in ordered
    )
    return f"สรุปโปรแกรมพรีเมียร์ลีก {gw_label} ({len(ordered)} คู่): {items}"


def run_scheduled_recaps(
    db: Connection,
    svc: Delivery,
    official: Json,
    publisher: FacebookPublisher | MockPublisher,
    now: datetime,
    *,
    matches: list[Json] | None = None,
) -> list[str]:
    """Automated morning recaps and afternoon/evening full-day schedule roundup:
    - 08:00 ICT: Matchday Popular Haulers ('TOP HAULS') after every match night with popular >=10pt haulers.
    - 12:00 ICT: Gameweek Team of the Week ('DREAM XI') on the day after a GW finishes (once data_checked).
    - 13:50-19:00+ ICT: Full-Day Matchday Schedule Cover ('daily_schedule') on matchdays with 2..10 fixtures,
      finishing >=70 min before the first kickoff's prematch due time so the 60-min post gap never collides.
    """
    if (
        svc.cfg.demo
        or not svc.cfg.enabled
        or svc.paused()
        or svc.p.mode != "FULL_AUTO"
        or not official.get("captured_at")
    ):
        return []
    age = now - instant(official["captured_at"])
    if not timedelta(0) <= age <= minutes(svc.p.max_official_minutes):
        return []

    now_bkk = now.astimezone(BKK)
    yesterday_night = (now_bkk.date() - timedelta(days=1)).isoformat()
    season = str(official["season"])
    fixtures_all = [
        f for f in official.get("fixtures") or [] if f.get("kickoff_time") and f.get("event")
    ]
    sent: list[str] = []

    # 0. Immediate post-match FULL-TIME FPL scores & top performers (~20-40 min after each kickoff slot)
    from . import fulltime

    sent.extend(
        fulltime.run_scheduled_fulltime(
            db, svc, official, publisher, now, dispatch=_dispatch_recap_media
        )
    )

    # 1. 08:00 - 18:00 ICT: Matchday Popular Haulers for last night's completed fixtures
    if 8 <= now_bkk.hour < 18:
        night_fx = [
            f
            for f in fixtures_all
            if football_night_bkk(f["kickoff_time"]).isoformat() == yesterday_night
        ]
        if night_fx and all(f.get("finished") or f.get("finished_provisional") for f in night_fx):
            last_ko = max(instant(f["kickoff_time"]) for f in night_fx)
            # Wait >=205 min after last kickoff (~95 min post-whistle) & bonus populated
            bonus_ready = all(
                _has_bonus(f)
                or (f.get("team_h_score") == 0 and f.get("team_a_score") == 0 and f.get("finished"))
                for f in night_fx
            )
            if now >= last_ko + minutes(205) and bonus_ready:
                night_gws = sorted({int(f["event"]) for f in night_fx})
                for gw in night_gws:
                    rkey = f"facebook:{svc.cfg.page}:haulers:{season}:{gw}:{yesterday_night}"
                    if db.execute("SELECT 1 FROM recaps WHERE recap_key=?", (rkey,)).fetchone():
                        continue
                    summary = build_matchday_haulers(official, gw=gw, night_bkk=yesterday_night)
                    if not summary["players"]:
                        with write(db):
                            db.execute(
                                """INSERT OR IGNORE INTO recaps
                                (recap_key,page,kind,season,gw,night_bkk,state,detail,updated)
                                VALUES(?,?,?,?,?,?,'skipped','no_popular_hauls',?)""",
                                (
                                    rkey,
                                    svc.cfg.page,
                                    "haulers",
                                    season,
                                    gw,
                                    yesterday_night,
                                    utc(now),
                                ),
                            )
                            event(db, now, None, "recap_skipped", rkey)
                        continue
                    if not svc.capacity(now):
                        return sent
                    png = render_haulers(summary, registry=svc.cfg.registry, demo=False)
                    cap = compose_haulers_caption(summary)
                    alt = f"สรุปตัวแบกขวัญใจมหาชน พรีเมียร์ลีก GW{gw} คืน {yesterday_night}: " + ", ".join(
                        f"{p['name']} ({p['club']}) {p['pts']} คะแนน คนถือ {p['ownership']:.1f}%"
                        for p in summary["players"]
                    )
                    if _dispatch_recap(
                        db,
                        svc,
                        publisher,
                        recap_key=rkey,
                        kind="haulers",
                        season=season,
                        gw=gw,
                        night_bkk=yesterday_night,
                        png_bytes=png,
                        caption_text=cap,
                        alt_text=alt,
                        now=now,
                    ):
                        sent.append(rkey)

    # 2. 12:00 - 22:00 ICT: Post-Gameweek DREAM XI on the day after the GW's final match night
    if 12 <= now_bkk.hour < 22:
        gws = sorted({int(f["event"]) for f in fixtures_all})
        events_by_id = {int(e["id"]): e for e in (official.get("events") or []) if e.get("id")}
        for gw in gws:
            gw_fx = [f for f in fixtures_all if int(f["event"]) == gw]
            if not gw_fx or any(
                not (f.get("finished") or f.get("finished_provisional")) for f in gw_fx
            ):
                continue
            final_night = max(football_night_bkk(f["kickoff_time"]).isoformat() for f in gw_fx)
            if final_night != yesterday_night:
                continue
            rkey = f"facebook:{svc.cfg.page}:dream_xi:{season}:{gw}"
            if db.execute("SELECT 1 FROM recaps WHERE recap_key=?", (rkey,)).fetchone():
                continue
            ev_meta = events_by_id.get(gw, {})
            officially_checked = bool(ev_meta.get("finished") and ev_meta.get("data_checked"))
            late_fallback = now_bkk.hour >= 15 and all(
                bool(f.get("finished")) and _has_bonus(f) for f in gw_fx
            )
            if not (officially_checked or late_fallback):
                continue
            if not svc.capacity(now):
                return sent
            summary = build_dream_xi(official, gw=gw)
            png = render_dream_xi(summary, registry=svc.cfg.registry, demo=False)
            cap = compose_dream_xi_caption(summary)
            alt = (
                f"ทีมยอดเยี่ยมประจำสัปดาห์ พรีเมียร์ลีก GW{gw} ระบบ {summary['formation']} รวม {summary['total_points']} คะแนน: "
                + ", ".join(
                    f"{p['name']} ({p['club']}) {p['pts']} คะแนน" for p in summary["players"]
                )
            )
            if _dispatch_recap(
                db,
                svc,
                publisher,
                recap_key=rkey,
                kind="dream_xi",
                season=season,
                gw=gw,
                night_bkk=None,
                png_bytes=png,
                caption_text=cap,
                alt_text=alt,
                now=now,
            ):
                sent.append(rkey)

    # 3. Afternoon / evening prime-time Full-Day Matchday Schedule Cover (2..10 fixtures tonight)
    if matches and now_bkk.hour >= 12 and svc.p.in_window(now):
        today_night = now_bkk.date().isoformat()
        tonight_official = [
            f
            for f in fixtures_all
            if int(f["id"]) not in svc.p.excluded
            and football_night_bkk(f["kickoff_time"]).isoformat() == today_night
        ]
        night_matches = sorted(
            [
                m
                for m in matches
                if m.get("kickoff_time")
                and m.get("status") == "scheduled"
                and int(m["fixture"]) not in svc.p.excluded
                and not m.get("blocks")
                and football_night_bkk(m["kickoff_time"]).isoformat() == today_night
            ],
            key=lambda m: (instant(m["kickoff_time"]), int(m["fixture"])),
        )
        if (
            2 <= len(tonight_official) <= 10
            and len(night_matches) == len(tonight_official)
            and len({(str(m["season"]), int(m["gw"])) for m in night_matches}) == 1
        ):
            first_ko = instant(night_matches[0]["kickoff_time"])
            floor_bkk = datetime(now_bkk.year, now_bkk.month, now_bkk.day, 13, 0, tzinfo=BKK)
            prime_bkk = datetime(now_bkk.year, now_bkk.month, now_bkk.day, 19, 0, tzinfo=BKK)
            late_cap_bkk = datetime(now_bkk.year, now_bkk.month, now_bkk.day, 22, 30, tzinfo=BKK)
            due_at = max(
                floor_bkk,
                min(prime_bkk, first_ko - minutes(svc.p.publish + svc.p.gap + 100)),
            )
            cutoff_at = min(
                late_cap_bkk,
                first_ko - minutes(svc.p.publish + svc.p.gap + 10),
            )
            if due_at <= now <= cutoff_at:
                gw = int(night_matches[0]["gw"])
                rkey = f"facebook:{svc.cfg.page}:daily_schedule:{season}:{gw}:{today_night}"
                if not db.execute("SELECT 1 FROM recaps WHERE recap_key=?", (rkey,)).fetchone():
                    if not svc.capacity(now):
                        return sent
                    png = render_daily_schedule(
                        night_matches,
                        theme=svc.p.theme,
                        registry=svc.cfg.registry,
                        demo=False,
                    )
                    cap = compose_daily_schedule_caption(night_matches)
                    alt = compose_daily_schedule_alt(night_matches)
                    if _dispatch_recap(
                        db,
                        svc,
                        publisher,
                        recap_key=rkey,
                        kind="daily_schedule",
                        season=season,
                        gw=gw,
                        night_bkk=today_night,
                        png_bytes=png,
                        caption_text=cap,
                        alt_text=alt,
                        now=now,
                    ):
                        sent.append(rkey)
    return sent
