"""Illustrated match posters and standalone album covers. Coordinates are at 1080 px."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from math import dist
from typing import TYPE_CHECKING

from PIL import Image, ImageColor, ImageFilter, ImageOps

from . import assets
from .poster_stats import Comparison, comparison, recent_form
from .render import (
    BLACK,
    MONTHS,
    SKY,
    WHITE,
    LayoutError,
    TextOverflow,
    _comet,
    _date,
    _local,
    _sprite,
    _wordmark,
)

if TYPE_CHECKING:
    from pathlib import Path

    from .render import Card
    from .sources import Json

CLUBS = json.loads((assets.ROOT / "themes/clubs.json").read_bytes())
NEAREST = Image.Resampling.NEAREST
WEEK = "จ. อ. พ. พฤ. ศ. ส. อา.".split()


def colours(m: Json) -> tuple[str, str]:
    """Keep home colours. Only change the visitors' lighting for a colour clash."""
    left = CLUBS.get(str(m["home"]["team_code"]), ["#185df4"])[0]
    right, alternate = CLUBS.get(str(m["away"]["team_code"]), ["#9b53ff", "#ffbd34"])

    def difference(tone: str) -> float:
        return dist(ImageColor.getrgb(left), ImageColor.getrgb(tone))

    if difference(right) < 105 and difference(alternate) > difference(right):
        right = alternate
    return left, right


@lru_cache(maxsize=1)
def _ground() -> Image.Image:
    with Image.open(assets.ROOT / "stadiums/night.png") as source:
        return ImageOps.grayscale(source)


@lru_cache(maxsize=6)
def _mask(h: int) -> Image.Image:
    # A diagonal seam with a narrow transition, on the stadium's pixel grid.
    grid = Image.new("L", (216, h // 5))
    grid.putdata(
        [
            max(0, min(255, (x - 108 + (y - grid.height // 2) // 5) * 6 + 128))
            for y in range(grid.height)
            for x in range(216)
        ]
    )
    return grid.resize((1080, h), NEAREST)


def _sky(c: Card, left: str, right: str, height: int) -> None:
    field = ImageOps.fit(_ground(), (1080, height), method=NEAREST, centering=(0.5, 0.43))

    def light(tone: str) -> Image.Image:
        return ImageOps.colorize(field, "#03072a", "#ffffff", mid=tone, midpoint=93)

    sky = Image.composite(light(right), light(left), _mask(height))
    c.im.paste(sky, (0, 0))
    if c.palette["tint"]:
        c.im.alpha_composite(
            Image.new("RGBA", sky.size, (*ImageColor.getrgb(c.palette["sky"]), c.palette["tint"]))
        )


@lru_cache(maxsize=12)
def _masthead(gold: str, height: int) -> Image.Image:
    word = _wordmark("MATCHDAY", gold, 16)
    word = word.crop(word.getbbox()).resize((932, height), NEAREST)
    slant = Image.new("RGBA", (972, height))
    for y in range(0, height, 8):
        slant.paste(
            word.crop((0, y, 932, min(y + 8, height))), (4 * round(10 * (1 - y / height)), y)
        )
    return slant


def _brand(c: Card, m: Json, bottom: int, width: int = 972) -> None:
    c.image(_comet(), 83, 40)
    c.text("THE COMET FPL", 139, 41, 372, 48, 37, outline=3, align="left")
    c.text("PREMIER LEAGUE", 867, 41, 335, 46, 33, outline=3, align="right")
    c.text(f"GW {m['gw']}", 1037, 41, 144, 46, 37, c.gold, outline=3, align="right")
    word = _masthead(c.gold, bottom - 76)
    if width != word.width:
        word = word.resize((width, word.height), NEAREST)
    c.image(word, 540, (bottom + 76) // 2)


def _banner(c: Card, label: str, y: int, width: int = 644) -> None:
    a, b = 540 - width // 2, 540 + width // 2
    for x0, x1 in [(a, b), (a - 30, a - 9), (a - 51, a - 39), (b + 9, b + 30), (b + 39, b + 51)]:
        c.draw.polygon(
            [(x0 + 10, y - 31), (x1 + 10, y - 31), (x1 - 10, y + 31), (x0 - 10, y + 31)], c.gold
        )
    c.text(label, 540, y, width - 36, 51, 39, BLACK)


def _credit(c: Card, m: Json) -> None:
    stamp = _local(m["updated_at"])
    preview = "ฉบับร่าง" if m.get("upcoming_preview") else "ตัวอย่างย้อนหลัง"
    replay = f"{preview}   •   " if c.demo else ""
    c.draw.line((40, c.h - 74, 1040, c.h - 74), c.table, width=3)
    c.text("www.thecometfpl.com", 41, c.h - 39, 386, 40, 30, c.cyan, align="left")
    c.text(
        f"{replay}อัปเดต {stamp.day} {MONTHS[stamp.month - 1]} {stamp:%H:%M} น.",
        1039,
        c.h - 39,
        608,
        42,
        28,
        SKY,
        weight="Regular",
        align="right",
    )


def featured(c: Card, m: Json, key: str) -> Json | None:
    return select_art(m, key, c.registry, demo=c.demo)


def select_art(m: Json, key: str, registry: Path | None, *, demo: bool = False) -> Json | None:
    """Choose a visual hero independently of the three players used for FPL analysis.

    When multiple eligible players share the top visual quality tier and no manual pin is set,
    rotate deterministically per (season, fixture, side) so repeat matchdays showcase different
    club stars while remaining stable across ticks and projection updates.
    """
    t = m[key]
    players = [
        p
        for p in t.get("candidates", t.get("players", []))
        if p.get("availability") == "a" and p.get("team_code") == t["team_code"]
    ]
    pin = t.get("poster_player_code")
    if pin is not None:
        players = [p for p in players if p["code"] == pin]
        if len(players) != 1:
            raise LayoutError("Pinned poster player is no longer eligible")
    home = key == "home"
    seen_ids: set[str] = set()
    portraits: list[Json] = []
    for p in players:
        art = assets.resolve(
            registry,
            m["season"],
            t["team_code"],
            p,
            home=home,
            demo=demo,
            kind="portrait",
            pose="duel",
        )
        if art and str(art["id"]) not in seen_ids:
            seen_ids.add(str(art["id"]))
            portraits.append(art)
    if portraits:
        if pin is not None or len(portraits) == 1:
            return portraits[0]

        def tier(r: Json) -> tuple[bool, bool, bool]:
            return (r["status"] == "sample", not _inward(r, home), r.get("pose") != "duel")

        best_tier = min(tier(r) for r in portraits)
        pool = sorted(
            (r for r in portraits if tier(r) == best_tier),
            key=lambda r: (int(r.get("player_code") or 0), str(r["id"])),
        )
        seed = hashlib.sha256(
            f"{m.get('season', '')}:{m.get('fixture', '')}:{key}".encode()
        ).digest()
        return pool[int.from_bytes(seed[:8], "big") % len(pool)]
    return assets.resolve(
        registry,
        m["season"],
        t["team_code"],
        players[0] if players else None,
        home=home,
        demo=demo,
        kind="shirt",
    )


def _can_reflect(row: Json) -> bool:
    # Only the unlettered illustrations in the reviewed set (and the demo) can turn.
    return row["status"] == "sample" or row.get("mirror_safe") is True


def _inward(row: Json, home: bool) -> bool:
    return row.get("pose") == "duel" and (
        row["facing"] == ("right" if home else "left") or _can_reflect(row)
    )


def _portrait(c: Card, row: Json, key: str, w: int, h: int) -> Image.Image:
    face = _sprite(assets.read_png(c.registry, row["id"]), w, h, trim=True)
    if row.get("pose") == "duel" and _can_reflect(row):
        if row["facing"] != ("right" if key == "home" else "left"):
            return ImageOps.mirror(face)
    return face


def _hero(c: Card, m: Json, key: str, top: int, bottom: int) -> bool:
    row = featured(c, m, key)
    centre = 270 if key == "home" else 810
    if not row:
        c.badge(m[key], m["season"], centre, (top + bottom) // 2, 338)
        return False
    if row["kind"] == "shirt":
        c.art(row, centre, (top + bottom) // 2 + 167, 336, 354)
        return False
    face = _portrait(c, row, key, 820, bottom - top)
    if row.get("pose") == "duel":
        # Anchor the inside edge, letting large shoulders run off the outside bleed.
        centre = min(270, max(90, 499 - face.width // 2))
        if key == "away":
            centre = 1080 - centre
    else:
        face = ImageOps.contain(face, (515, bottom - top), method=NEAREST)
    # Fade the shoulders into the pitch while preserving the source and the alpha edge.
    cut = max(1, face.height // 5)
    fade = Image.linear_gradient("L").resize((face.width, cut))
    face = face.copy()
    alpha = face.getchannel("A")
    alpha.paste(0, (0, face.height - cut, face.width, face.height), fade)
    face.putalpha(alpha)
    c.image(face, centre, (top + bottom) // 2)
    return True


@lru_cache(maxsize=1)
def _impact() -> Image.Image:
    with Image.open(assets.ROOT / "stadiums/impact.png") as source:
        return source.convert("RGB")


def _warm(tone: str) -> bool:
    red, _, blue = ImageColor.getrgb(tone)[:3]
    return red > blue + 38


def _arena(c: Card, tones: tuple[str, str]) -> None:
    """The warm side gets flames. Cool derbies use stadium lightning on both sides."""
    left, right = tones
    if not any(_warm(t) for t in tones):
        _sky(c, left, right, c.h)
        return
    source = _impact()
    # The plate is unlettered. Only the environment can change orientation.
    if not _warm(left):
        source = ImageOps.mirror(source)
    field = ImageOps.fit(source, (1080, c.h), method=NEAREST, centering=(0.5, 0.46))
    gray = ImageOps.grayscale(field)

    def light(tone: str) -> Image.Image:
        return ImageOps.colorize(gray, BLACK, "#fffef8", mid=tone, midpoint=95)

    wash = Image.composite(light(right), light(left), _mask(c.h))
    # Give warm away colours priority over the blue cast of the lightning.
    sky = Image.blend(field, wash, 0.88 if _warm(left) and _warm(right) else 0.44)
    c.im.paste(sky, (0, 0))
    if c.palette["tint"]:
        c.im.alpha_composite(
            Image.new("RGBA", c.im.size, (*ImageColor.getrgb(c.palette["sky"]), c.palette["tint"]))
        )


def _scrim(c: Card, names: int) -> None:
    """Lower contrast behind the text without covering the scene with a panel."""
    start = names - 223
    height = c.h - start
    mask = Image.new("L", (1, height))
    mask.putdata(
        [
            round(min(1, (y / 235) ** 1.6) * 180 + max(0, y - 235) * 34 / (height - 235))
            for y in range(height)
        ]
    )
    wash = Image.new("RGBA", (1080, height), c.ink)
    wash.putalpha(mask.resize(wash.size))
    c.im.alpha_composite(wash, (0, start))


def _crest(c: Card, m: Json, key: str, x: int, y: int, span: int, *, stroke: int = 4) -> bool:
    """Use the club's silhouette with a light keyline over the kit."""
    side = m[key]
    row = assets.resolve(c.registry, m["season"], side["team_code"], demo=c.demo, kind="badge")
    if not row:
        # The full club name already sits below the player. Keep the kit visible.
        return False
    badge = _sprite(assets.read_png(c.registry, row["id"]), span, span)
    # Bleed space for two pixel outlines around the transparent badge.
    alpha = ImageOps.expand(badge.getchannel("A"), border=2 * stroke + 1)
    for step, tone in ((4 * stroke + 1, BLACK), (2 * stroke + 1, WHITE)):
        layer = Image.new("RGBA", alpha.size, tone)
        layer.putalpha(alpha.filter(ImageFilter.MaxFilter(step)))
        c.image(layer, x, y)
    c.image(badge, x, y)
    return True


def _strip(c: Card, results: tuple[str, ...], x: int, y: int) -> None:
    colours = {"W": "#45edb1", "D": "#d8e3f7", "L": "#ff6976"}
    if not results:
        c.text("—", x, y, 160, 50, 44, SKY)
        return
    for j, result in enumerate(results):
        cx = x + 72 * j - 36 * (len(results) - 1)
        c.panel(cx - 32, y - 30, 64, 64, BLACK, step=8)
        c.panel(cx - 31, y - 30, 62, 57, colours[result], step=7)
        c.text(result, cx, y - 1, 54, 47, 44, BLACK)


def _averages(c: Card, stats: Comparison, y: int, tones: tuple[str, str]) -> None:
    c.text(stats.label, 540, y, 685, 49, 34, WHITE, weight="Regular", outline=2)
    for x, tone in [(39, tones[0]), (902, tones[1])]:
        c.draw.rectangle((x, y - 2, x + 139, y + 2), tone)
    c.draw.line((540, y + 43, 540, y + 110), SKY, width=2)
    for x, side in [(270, stats.home), (810, stats.away)]:
        for offset, label, value in [(-154, "xG", side.xg), (95, "xGC", side.xgc)]:
            c.text(label, x + offset - 11, y + 82, 83, 48, 39, c.gold, align="right", outline=2)
            c.text(f"{value:.2f}", x + offset, y + 78, 137, 69, 63, align="left", outline=2)


def _fixture(c: Card, m: Json) -> None:
    ko = _local(m["kickoff_time"])
    tones = colours(m)
    compact = c.h < 1240
    story = c.h >= 1680
    title = 166 if compact else 202 if not story else 250
    ribbon = title + 44
    fact = (
        next(
            (
                i["text"]
                for i in m.get("insights", [])
                if i.get("validation") == "verified_descriptive" and len(i["text"]) <= 68
            ),
            None,
        )
        if story
        else None
    )
    stats = comparison(m)
    keys = ("home", "away")
    forms = [recent_form(m[key], m["fixture"]) for key in keys]
    counts = {len(results) for results in forms if results}
    show_counts = len(counts) > 1 and not stats
    base = c.h - (177 if fact else 0) - (42 if show_counts else 0)
    names = base - 157 - (158 if stats else 0) - (89 if any(forms) else 0)
    # The ribbon extends 31 px on each side of its centre. Reserve a clear
    # gutter above the tallest sprite as well as below the pixel masthead.
    top = ribbon + 45
    # A tighter crop on square album tiles keeps the chin above the crest.
    end = names - 16 if compact else names + 35
    _arena(c, tones)
    portraits = [_hero(c, m, key, top, end) for key in keys]
    _scrim(c, names)
    _brand(c, m, title, 685 if compact else 812)
    _banner(c, f"{WEEK[ko.weekday()]} {_date(ko)}   •   {ko:%H:%M} น. เวลาไทย", ribbon, width=720)
    vs_y = names - (99 if compact else 119) if any(portraits) else (top + end) // 2
    c.image(_wordmark("VS", c.gold, 9 if compact or not all(portraits) else 11), 543, vs_y)
    for i, key in enumerate(keys):
        x = 270 + i * 540
        if portraits[i]:
            _crest(c, m, key, 365 + i * 350, vs_y, 88 if compact else 123)
        c.text(m[key]["name"].upper(), x, names, 480, 82, 68, WHITE, outline=4)
    if any(forms):
        y = names + 88
        for x, results in zip((247, 833), forms, strict=True):
            _strip(c, results, x, y)
        form_label = f"ฟอร์ม {max(counts)} นัด" if len(counts) == 1 else "ฟอร์มในลีก"
        c.text(form_label, 540, y - 17, 184, 39, 32, WHITE, outline=2)
        c.text("เก่า → ใหม่", 540, y + 18, 184, 35, 28, SKY, weight="Regular", outline=2)
        if show_counts:
            for key, x, results in zip(keys, (247, 833), forms, strict=True):
                c.text(
                    f"{m[key]['short_name']} {len(results)} นัดหลังในลีก",
                    x,
                    y + 62,
                    410,
                    40,
                    28,
                    WHITE,
                    outline=2,
                )
    if stats:
        _averages(c, stats, base - 237, tones)
    if fact:
        c.text("รู้หรือไม่?", 540, c.h - 219, 790, 70, 50, c.gold, outline=2)
        c.text(fact, 540, c.h - 146, 997, 62, 38, outline=2)
    _credit(c, m)


def _album_time(c: Card, m: Json, x: int, y: int, width: int, size: int, same_day: bool) -> None:
    kick = _local(m["kickoff_time"])
    c.text(f"{kick:%H:%M}", x, y if same_day else y - 14, width, 38, size, c.gold)
    if not same_day:
        c.text(f"{kick.day} {MONTHS[kick.month - 1]}", x, y + 18, width, 26, 24, SKY)


def _club_name(c: Card, team: Json, x: int, y: int, width: int, height: int, size: int) -> None:
    try:
        c.text(team["name"].upper(), x, y, width, height, size)
    except TextOverflow:
        # Invalid glyphs and actual collisions must still stop the render.
        c.text(team["short_name"], x, y, width, height, size)


def _card_badge(c: Card, m: Json, key: str, x: int, y: int, span: int, tone: str) -> None:
    """Use the registered crest or a scaled, club-coloured monogram shield."""
    if _crest(c, m, key, x, y, span - 10, stroke=2 if span < 120 else 3):
        return
    half = [(0, -10), (9, -10), (9, -9), (11, -9), (11, 4)]
    for level in range(5):
        half.extend([(10 - level * 2, 4 + level), (10 - level * 2, 5 + level)])
    outline = half + [(0, 10)] + [(-a, b) for a, b in reversed(half)]
    for scale, fill in ((1.0, BLACK), (0.94, WHITE), (0.86, tone), (0.76, c.ink)):
        unit = span * scale / 20
        c.draw.polygon([(x + round(a * unit), y + round(b * unit)) for a, b in outline], fill)
    if span >= 130:
        c.image(_comet(), x, y - span // 5)
    c.text(
        m[key]["short_name"],
        x,
        y + span // 12 if span >= 130 else y - 5,
        max(58, round(span * 0.77)),
        span // 3,
        max(24, span // 3),
    )


@lru_cache(maxsize=8)
def _duel_lights(width: int, height: int) -> tuple[Image.Image, Image.Image]:
    """Share the stadium and diagonal split across cards of the same dimensions."""
    stadium = ImageOps.fit(_ground(), (width, height), method=NEAREST, centering=(0.5, 0.4))
    return stadium, _mask(height).resize(stadium.size, NEAREST)


def _matchup(
    c: Card, m: Json, x: int, y: int, w: int, h: int, *, shared: bool, same_day: bool
) -> None:
    """Fit both players above a separate name strip, leaving a clear central lane."""
    wide = w > 600
    left, top = x - w // 2, y - h // 2
    band = min(66 if wide else 54, max(36, h // 5))
    arena_h = h - band - 8
    mid = top + 5 + arena_h // 2
    tones = colours(m)
    c.panel(left, top + 5, w, h, BLACK, step=10)
    c.panel(left, top, w, h, c.ink, edge=c.table, step=10)
    stadium, split = _duel_lights(w - 12, arena_h)
    lights = [
        ImageOps.colorize(stadium, BLACK, "#e5f4ff", mid=tone, midpoint=116) for tone in tones
    ]
    c.im.paste(Image.composite(lights[1], lights[0], split), (left + 6, top + 5))

    pixel_size = min(100 if wide else 70, (arena_h // 20) * 10)
    clock_w = 160 if wide else 108
    lane = (pixel_size * 3 // 2 if shared else clock_w) + 12
    max_w = (w - lane) // 2 - 14
    for key, sign, tone in zip(("home", "away"), (-1, 1), tones, strict=True):
        centre = x + sign * (w // 4)
        edge = x + sign * (w // 2 - 9)
        c.draw.rectangle((edge - 3, top + 12, edge + 3, top + arena_h - 2), tone)
        art = featured(c, m, key)
        if art and art["kind"] == "portrait":
            # Let inward-facing players fill tall cards. Crop only the outer
            # shoulder and lower torso, keeping the face clear of the clock.
            bleed = max_w // 3 if _inward(art, key == "home") else 0
            face = _portrait(c, art, key, max_w + bleed, arena_h + arena_h // 8)
            visible = min(face.height, arena_h - 7)
            width = min(face.width, max_w)
            start = face.width - width if key == "home" else 0
            face = face.crop((start, 0, start + width, visible))
            offset = max(w // 4, lane // 2 + (face.width + 1) // 2)
            c.image(face, x + sign * offset, top + 5 + arena_h - visible + visible // 2)
        else:
            # The shield's stepped outline is 11:10. Leave a gutter on both sides.
            span = min(arena_h - 16, (max_w - 12) * 10 // 11, 208)
            offset = max(w // 4, lane // 2 + max_w // 2)
            _card_badge(c, m, key, x + sign * offset, mid, span, tone)

        stripe = top + arena_h + 5
        c.draw.rectangle((centre - w // 4 + 6, stripe, centre + w // 4 - 6, stripe + 2), tone)
        _club_name(
            c,
            m[key],
            centre,
            top + h - band // 2,
            w // 2 - 18,
            band - 8,
            min(52 if wide else 38, band - 3),
        )

    if shared:
        c.text("VS", x, mid, lane, arena_h, pixel_size, c.gold, pixel=True)
    else:
        clock_h = 54 if same_day else 70
        c.panel(x - clock_w // 2, mid - clock_h // 2, clock_w, clock_h, BLACK, edge=c.gold, step=7)
        _album_time(c, m, x, mid, clock_w - 10, 42 if wide else 32, same_day)


def _album(c: Card, matches: list[Json]) -> None:
    if len(matches) > (10 if c.h >= 1350 else 9):
        raise LayoutError("Too many fixtures in one album")
    count = len(matches)
    times = [_local(m["kickoff_time"]) for m in matches]
    ko = times[0]
    shared = len(set(times)) == 1
    same_day = ko.date() == times[-1].date()
    _arena(c, ("#1859ff", "#ff3726"))
    _scrim(c, 414)
    _brand(c, matches[0], 172, 753)
    date = f"{WEEK[ko.weekday()]} {_date(ko)}" if same_day else "โปรแกรมพรีเมียร์ลีก"
    if shared:
        label = f"{count} คู่เตะพร้อมกัน • {date} • {ko:%H:%M} น. เวลาไทย"
    else:
        label = f"{count} คู่ • {date} • เวลาไทย"
    _banner(c, label, 216, width=900 if shared else 740)

    columns = 1 if count <= 3 else 2
    rows = (count + columns - 1) // columns
    top, gap = 264, 14
    width = 1024 if columns == 1 else 504
    height = (c.h - 92 - top - (rows - 1) * gap) // rows
    for index, m in enumerate(matches):
        row, col = divmod(index, columns)
        cells = min(columns, count - row * columns)
        x = 540 + (2 * col - cells + 1) * 260
        y = top + row * (height + gap) + height // 2
        _matchup(c, m, x, y, width, height, shared=shared, same_day=same_day)
    _credit(c, matches[0])


def paint(card: Card, matches: list[Json]) -> None:
    if len(matches) == 1:
        _fixture(card, matches[0])
    else:
        _album(card, sorted(matches, key=lambda m: (_local(m["kickoff_time"]), m["fixture"])))
