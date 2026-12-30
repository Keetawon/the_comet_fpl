"""THE COMET MATCHDAY. Only validated display values enter this renderer."""

from __future__ import annotations

import io
import json
import math
import random
import unicodedata
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps, features

from . import assets

if TYPE_CHECKING:
    from .sources import Json

THEMES = json.loads((assets.ROOT / "themes/palettes.json").read_bytes())
LAYOUTS = ("poster", "single", "stats", "spotlight", "cover", "session")
BANGKOK = ZoneInfo("Asia/Bangkok")
WHITE, SKY, BLACK = "#f8fbff", "#bddaee", "#020e28"
MONTHS = "ม.ค. ก.พ. มี.ค. เม.ย. พ.ค. มิ.ย. ก.ค. ส.ค. ก.ย. ต.ค. พ.ย. ธ.ค.".split()
DAYS = "จันทร์ อังคาร พุธ พฤหัสบดี ศุกร์ เสาร์ อาทิตย์".split()

# Original compact lettering for the matchday wordmark and versus graphic.
PIXELS = {
    "M": "10001/11011/11111/10101/10001/10001/10001",
    "A": "01110/11011/11011/11111/11011/11011/11011",
    "T": "111111/111111/001100/001100/001100/001100/001100",
    "C": "01111/11000/11000/11000/11000/11000/01111",
    "H": "11011/11011/11011/11111/11011/11011/11011",
    "D": "11110/11011/11011/11011/11011/11011/11110",
    "Y": "110011/110011/110011/011110/001100/001100/001100",
    "V": "11000011/11000011/11000011/01100110/01100110/00111100/00011000",
    "S": "01111/11000/11000/01110/00011/00011/11110",
}


class LayoutError(ValueError):
    """Quality gate for unrenderable artwork or text."""


class TextOverflow(LayoutError):
    """A valid label needs a shorter variant or more space."""


def _local(iso: str) -> datetime:
    stamp = datetime.fromisoformat(iso)
    if stamp.utcoffset() is None:
        raise LayoutError("Timezone missing from content")
    return stamp.astimezone(BANGKOK)


def _date(stamp: datetime) -> str:
    return f"{stamp.day} {MONTHS[stamp.month - 1]} {stamp.year}"


def _number(n: float | None, places: int = 0, *, percent: bool = False) -> str:
    if n is None:
        return "—"
    if type(n) not in (int, float) or not math.isfinite(n) or n < 0 or (percent and n > 1):
        raise LayoutError("Invalid metric")
    return f"{n * 100:.{places}f}%" if percent else f"{n:.{places}f}"


@lru_cache(maxsize=192)
def _font(size: int, weight: str = "Bold") -> ImageFont.FreeTypeFont:
    if not features.check_feature("raqm"):
        raise LayoutError("Thai rendering requires Pillow with RAQM and FriBidi")
    return ImageFont.truetype(
        str(assets.ROOT / f"fonts/Kanit-{weight}.ttf"), size, layout_engine=ImageFont.Layout.RAQM
    )


@lru_cache(maxsize=2048)
def _has_glyph(char: str, weight: str) -> bool:
    face = _font(40, weight)
    return bytes(face.getmask(char)) != bytes(face.getmask("\uffff"))


@lru_cache(maxsize=12)
def _wordmark(word: str, gold: str, step: int) -> Image.Image:
    """Draw each chunky pixel, highlight, outline and offset shadow on the sprite grid."""
    width = sum(len(PIXELS[c].split("/")[0]) + 1 for c in word) - 1
    sprite = Image.new("RGBA", (width * step + step * 3, step * 10))
    brush = ImageDraw.Draw(sprite)
    for pad, drop, tone in ((step // 2, step // 2, BLACK), (step // 2, 0, BLACK), (0, 0, None)):
        left = step
        for i, c in enumerate(word):
            glyph = PIXELS[c].split("/")
            for y, row in enumerate(glyph):
                for x, bit in enumerate(row):
                    if bit == "1":
                        a, b = left + x * step, (y + 1) * step + drop
                        warm = word == "VS" or i >= 5
                        shade = (
                            ("#fff7aa" if y == 0 else gold if y < 5 else "#ffb800")
                            if warm
                            else (WHITE if y < 5 else "#cce8ff")
                        )
                        brush.rectangle(
                            (a - pad, b - pad, a + step + pad - 1, b + step + pad - 1),
                            tone or shade,
                        )
            left += (len(glyph[0]) + 1) * step
    return sprite


@lru_cache(maxsize=1)
def _comet() -> Image.Image:
    icon = Image.new("RGBA", (29, 15))
    d = ImageDraw.Draw(icon)
    for offset, color in [(1, BLACK), (0, "#ffa700")]:
        d.polygon(
            [
                (0, 14 + offset),
                (6, 8 + offset),
                (14, 4 + offset),
                (20, 3 + offset),
                (20, 6 + offset),
                (11, 7 + offset),
            ],
            fill=color,
        )
        d.polygon(
            [(6, 14 + offset), (13, 9 + offset), (19, 7 + offset), (18, 9 + offset)], fill=color
        )
        pts = [
            (21, 0),
            (23, 4),
            (28, 4),
            (24, 7),
            (25, 12),
            (21, 9),
            (17, 12),
            (18, 7),
            (14, 4),
            (19, 4),
        ]
        d.polygon([(x, y + offset) for x, y in pts], BLACK if offset else "#ffdf23")
    d.line([(5, 10), (11, 7), (17, 5)], "#fff085")
    d.line([(21, 3), (21, 7)], WHITE)
    d.line([(19, 5), (23, 5)], WHITE)
    return icon.resize((87, 45), Image.Resampling.NEAREST)


@lru_cache(maxsize=6)
def _stadium(width: int, height: int, theme: str) -> Image.Image:
    palette = THEMES[theme]
    source = assets.ROOT / "stadiums/classic.png"
    if source.exists():
        with Image.open(source) as image:
            sky = ImageOps.fit(
                image.convert("RGB"),
                (width, height),
                method=Image.Resampling.NEAREST,
                centering=(0.5, 0.52),
            ).convert("RGBA")
    else:
        # Offline, no external assets required. Pixel tiers of crowd lights.
        sky = Image.new("RGBA", (270, 200), palette["sky"])
        d = ImageDraw.Draw(sky)
        rng = random.Random(7)
        for x in range(270):
            y = int(142 - 0.0017 * (x - 135) ** 2)
            d.line((x, y, x, 200), "#102d58")
            for section in range(y, 200, 15):
                d.line((x, section, x, section + 1), "#82cfff")
                for _ in range(8):
                    d.point(
                        (x, section + rng.randint(3, 14)),
                        rng.choice(["#214783", "#3773ba", "#86beff", WHITE]),
                    )
        sky = sky.resize((width, height), Image.Resampling.NEAREST)
    wash = Image.new("RGBA", sky.size)
    d = ImageDraw.Draw(wash)
    for y in range(height):
        shade = max(0, 1 - y / 240)
        d.line((0, y, width, y), (*ImageColor.getrgb(palette["ink"]), round(222 * shade)))
    sky.alpha_composite(wash)
    if palette["tint"]:
        sky.alpha_composite(
            Image.new("RGBA", sky.size, (*ImageColor.getrgb(palette["sky"]), palette["tint"]))
        )
    d = ImageDraw.Draw(sky)
    rng = random.Random(193)
    for _ in range(58):
        x, y = rng.randint(0, width), rng.randint(0, 225)
        d.rectangle((x, y, x + 2, y + 2), rng.choice([SKY, "#65b0ff", WHITE]))
    if theme in ("christmas", "new_year"):
        for i in range(30):
            x = i * 37
            y = 10 + int(8 * math.sin(i / 2))
            d.rectangle(
                (x, y, x + 9, y + 11), [palette["gold"], WHITE, "#f75d65", "#7effcf"][i % 4]
            )
    return sky


@lru_cache(maxsize=12)
def _sprite(data: bytes, w: int, h: int, *, trim: bool = False) -> Image.Image:
    with Image.open(io.BytesIO(data)) as img:
        art = img.convert("RGBA")
    if trim:
        bounds = art.getbbox()
        if not bounds:
            raise LayoutError("Empty portrait")
        if bounds != (0, 0, *art.size):
            art = art.crop(bounds)
    return ImageOps.contain(art, (w, h), method=Image.Resampling.NEAREST)


class Card:
    """Use a fixed-width editorial grid and refit vertical space to the aspect ratio."""

    def __init__(self, h: int, theme: str, registry: Path | None, demo: bool) -> None:
        self.h = h
        self.registry = registry
        self.demo = demo
        self.palette = THEMES[theme]
        self.theme = theme
        self.ink, self.table, self.gold, self.cyan = (
            self.palette[k] for k in ("ink", "table", "gold", "cyan")
        )
        self.im = Image.new("RGBA", (1080, h), self.ink)
        self.draw = ImageDraw.Draw(self.im)
        self.boxes: list[tuple[float, float, float, float]] = []

    def text(
        self,
        value: str,
        x: int,
        y: int,
        w: int,
        h: int,
        size: int,
        color: str = WHITE,
        *,
        weight: str = "Bold",
        outline: int = 0,
        align: str = "center",
        pixel: bool = False,
    ) -> None:
        """Bound a single shaped line by its ink, including Thai marks and stroke."""
        value = unicodedata.normalize("NFC", value.strip())
        if (
            not value
            or len(value) > 300
            or any(
                unicodedata.category(c).startswith("C") or not _has_glyph(c, weight) for c in value
            )
        ):
            raise LayoutError("Text has unsupported glyphs, control characters or length")
        if pixel:
            # Reserve the actual pixel lettering, including its shadow, in the same
            # collision map as shaped text. Each sprite is ten grid steps high.
            if value not in {"MATCHDAY", "VS"} or not 10 <= size <= min(h, self.h):
                raise LayoutError("Invalid pixel wordmark or size")
            sprite = _wordmark(value, color, size // 10)
            sprite = sprite.crop(sprite.getbbox())
            if sprite.width > w:
                raise TextOverflow("Text overflow in pixel wordmark")
            left, top = self._place(x, y, sprite.width, sprite.height, align)
            self.im.alpha_composite(sprite, (round(left), round(top)))
            return
        while size >= 22:
            face = _font(size, weight)
            x0, y0, x1, y1 = face.getbbox(value, stroke_width=outline)
            tw, th = x1 - x0, y1 - y0
            if tw <= w and th <= h:
                break
            size = min(size - 1, int(size * min(w / max(tw, 1), h / max(th, 1))))
        else:
            raise TextOverflow("Text overflow. Select a shorter fact or use an album")
        left, top = self._place(x, y, tw, th, align)
        self.draw.text(
            (left - x0, top - y0),
            value,
            font=face,
            fill=color,
            stroke_width=outline,
            stroke_fill=BLACK,
        )

    def _place(self, x: int, y: int, tw: float, th: float, align: str) -> tuple[float, float]:
        left = x if align == "left" else x - tw if align == "right" else x - tw // 2
        top = y - th // 2
        right, bottom = left + tw, top + th
        if (
            left < 0
            or right > 1080
            or top < 0
            or bottom > self.h
            or any(
                left < x1 and right > x0 and top < y1 and bottom > y0
                for x0, y0, x1, y1 in self.boxes
            )
        ):
            raise LayoutError("Text exceeds bounds or overlaps")
        self.boxes.append((left, top, right, bottom))
        return left, top

    def panel(
        self, x: int, y: int, w: int, h: int, fill: str, *, edge: str | None = None, step: int = 10
    ) -> None:
        for offset, color in [(0, edge or fill), (3, fill)]:
            a, b, c, d = x + offset, y + offset, x + w - offset - 1, y + h - offset - 1
            self.draw.polygon(
                [
                    (a + step, b),
                    (c - step, b),
                    (c - step, b + step // 2),
                    (c, b + step // 2),
                    (c, d - step),
                    (c - step, d - step),
                    (c - step, d),
                    (a + step, d),
                    (a + step, d - step // 2),
                    (a, d - step // 2),
                    (a, b + step),
                    (a + step, b + step),
                ],
                fill=color,
            )

    def image(self, png: Image.Image, x: int, y: int) -> None:
        self.im.alpha_composite(png, (x - png.width // 2, y - png.height // 2))

    def art(self, row: Json, x: int, bottom: int, w: int, h: int) -> None:
        data = assets.read_png(self.registry, row["id"])
        image = _sprite(data, w, h)
        # Offset silhouette for separation from bright floodlights.
        if row["kind"] != "badge":
            silhouette = Image.new("RGBA", image.size, BLACK)
            silhouette.putalpha(image.getchannel("A"))
            self.im.alpha_composite(
                silhouette, (x - image.width // 2 + 6, bottom - image.height + 4)
            )
        self.im.alpha_composite(image, (x - image.width // 2, bottom - image.height))

    def badge(self, side: Json, season: str, x: int, y: int, span: int) -> None:
        row = assets.resolve(self.registry, season, side["team_code"], demo=self.demo, kind="badge")
        if not row:
            # Reserve room for wide monograms in a nine-fixture square album.
            span = max(66, span)
        r = span // 2
        self.draw.ellipse((x - r - 4, y - r - 4, x + r + 4, y + r + 4), BLACK)
        self.draw.ellipse((x - r, y - r, x + r, y + r), WHITE)
        if row:
            px = int(span * 0.74)
            self.art(row, x, y + px // 2, px, px)
        elif span >= 130:
            self.draw.ellipse((x - r + 6, y - r + 6, x + r - 6, y + r - 6), self.ink)
            self.image(_comet(), x, y - span // 7)
            self.text(
                side["short_name"], x, y + span // 8, span - 22, span // 3, span // 4, self.gold
            )
        else:
            self.text(side["short_name"], x, y, span - 12, span - 10, max(22, span // 3), BLACK)

    def header(
        self, m: Json, hero_h: int, group: bool = False, until: datetime | None = None
    ) -> None:
        self.im.alpha_composite(_stadium(1080, hero_h, self.theme))
        self.image(_comet(), 84, 50)
        self.text("THE COMET FPL", 136, 49, 355, 42, 39, outline=3, align="left")
        if self.demo:
            self.panel(604, 25, 233, 49, "#87216a", edge="#ff76bc", step=7)
            self.text("ตัวอย่างย้อนหลัง", 721, 49, 214, 42, 27)
        self.panel(860, 20, 180, 59, self.gold)
        self.text(f"GW {m['gw']}", 950, 49, 162, 49, 43, BLACK)
        self.image(_wordmark("MATCHDAY", self.gold, 15), 540, 150)
        dt = _local(m["kickoff_time"])
        date = f"{DAYS[dt.weekday()]} {_date(dt)}"
        if until is not None and until.date() != dt.date():
            date = f"{_date(dt)}  –  {_date(until)}   •   เวลาไทย"
        elif not group:
            date += f"   •   {dt:%H:%M} น. เวลาไทย"
        self.text(date, 540, 239, 1000, 53, 42, outline=4)

    def footer(self, m: Json) -> None:
        y = self.h - 64
        self.draw.line((36, y, 1044, y), self.table, width=3)
        self.text("www.thecometfpl.com", 37, y + 31, 318, 40, 28, self.cyan, align="left")
        stamp = _local(m["updated_at"])
        self.text(
            f"อัปเดต {stamp.day} {MONTHS[stamp.month - 1]} {stamp:%H:%M} น.  •  โมเดลทดลอง ผลจริงอาจต่างออกไป",
            1044,
            y + 31,
            665,
            42,
            26,
            SKY,
            weight="Regular",
            align="right",
        )

    def hero(self, m: Json, edge: int) -> None:
        self.header(m, edge)
        self.image(_wordmark("VS", self.gold, 13), 540, 260 + (edge - 260) // 2)
        for i, key in enumerate(("home", "away")):
            side = m[key]
            x = 244 + 592 * i
            player = next(iter(side.get("players", [])), None)
            row = assets.resolve(
                self.registry, m["season"], side["team_code"], player, home=not i, demo=self.demo
            )
            slot = edge - 270
            if row and row["kind"] != "badge":
                self.art(row, x, edge, min(438, slot + 60), slot)
                self.badge(side, m["season"], x + (144 if i else -144), edge - 78, 108)
            else:
                self.badge(side, m["season"], x, 265 + slot // 2, min(slot - 52, 230))
        self.draw.rectangle((0, edge, 1080, edge + 112), self.ink)
        self.draw.line((0, edge, 1080, edge), self.gold, width=4)
        for i, key in enumerate(("home", "away")):
            side = m[key]
            x = 260 + 560 * i
            self.text(side["name"].upper(), x, edge + 36, 475, 53, 48)
            if side.get("players"):
                player = side["players"][0]
                self.text(player["name"], x - 67, edge + 86, 295, 42, 35, self.cyan)
                self.text(
                    f"{_number(player.get('xp'), 1)} xP", x + 163, edge + 86, 132, 43, 35, self.gold
                )
        self.draw.line((540, edge + 23, 540, edge + 96), self.table, width=3)

    def comparison(self, m: Json, top: int, bottom: int, detail: bool = False) -> None:
        sides = [m["home"], m["away"]]
        forms = [s.get("form") or {} for s in sides]

        def metric(field: str, places: int = 0, additional: str | None = None) -> list[str]:
            values = []
            for form in forms:
                sample = form.get("played")

                def shown(k: str, frm: Json = form, n: int | None = sample) -> str:
                    field_name = k.removesuffix("_avg")
                    if not n or (field_name in ("xg", "xgc") and frm.get(field_name + "_n") != n):
                        return "—"
                    return _number(frm.get(k), places)

                values.append(shown(field) + (f"  /  {shown(additional)}" if additional else ""))
            return values

        counts = [_number(f.get("played")) for f in forms]
        label = (
            f"ฟอร์ม {counts[0]} นัดหลัง"
            if counts[0] == counts[1] and "—" not in counts
            else "นัดหลัง  " + " / ".join(counts)
        )
        rows = [
            ("ประตูเฉลี่ยที่คาด", [_number(s.get("goals"), 2) for s in sides]),
            ("โอกาสคลีนชีต", [_number(s.get("cs"), 1, percent=True) for s in sides]),
            (label, []),
            ("ยิง  /  เสีย", metric("gf", 0, "ga")),
            ("xG  /  xGC รวม", metric("xg", 2, "xgc")),
            ("คลีนชีต", metric("cs")),
        ]
        if detail:
            rows.insert(4, ("ยิง  /  เสีย ต่อเกม", metric("gf_avg", 2, "ga_avg")))
            rows.insert(6, ("xG  /  xGC ต่อเกม", metric("xg_avg", 2, "xgc_avg")))
        provisional = sum(f.get("provisional", 0) or 0 for f in forms)
        if bottom - top - (43 if provisional else 0) < 350:
            rows = rows[:4]
        rows = [
            (key, nums)
            for key, nums in rows
            if not nums or any(v.replace("/", "").replace("—", "").strip() for v in nums)
        ]
        if provisional:
            bottom -= 43
            self.text(
                f"รวมผลเบื้องต้น  เจ้าบ้าน {forms[0].get('provisional', 0)} นัด  •  ทีมเยือน {forms[1].get('provisional', 0)} นัด",
                540,
                bottom + 22,
                990,
                35,
                27,
                SKY,
            )
        step = (bottom - top) // len(rows)
        if step < 42:
            raise LayoutError("Use a taller comparison layout")
        for i, (title, nums) in enumerate(rows):
            y = top + i * step
            center = y + step // 2
            if i % 2 == 0:
                self.panel(32, y, 1016, step - 3, self.table)
            if title == "ประตูเฉลี่ยที่คาด":
                for x in (220, 860):
                    self.panel(x - 99, y + 2, 198, step - 8, self.gold)
            self.text(title, 540, center, 347, step - 10, 40, self.cyan if not nums else SKY)
            if not nums:
                for x, form in zip((220, 860), forms, strict=True):
                    results = form.get("results", [])
                    if len(results) > 5 or len(results) != (form.get("played") or 0):
                        raise LayoutError("Form sample does not match results")
                    if not results:
                        self.text("—", x, center, 100, 35, 31)
                    for j, outcome in enumerate(results):
                        token = x + 56 * j - (len(results) - 1) * 28
                        block = min(49, step - 9)
                        color = {"W": "#49ecc0", "D": "#bccce8", "L": "#ff7186"}[outcome]
                        self.panel(
                            token - block // 2, center - block // 2, block, block, color, step=6
                        )
                        self.text(outcome, token, center, block - 4, block - 4, 34, BLACK)
                continue
            for x, val in zip((220, 860), nums, strict=True):
                projected = title == "ประตูเฉลี่ยที่คาด"
                self.text(
                    val,
                    x,
                    center - 2,
                    181 if projected else 342,
                    step - 13,
                    55 if projected else 43,
                    BLACK if projected else WHITE,
                )

    def players(self, m: Json, top: int, bottom: int, *, compact: bool = False) -> None:
        home, away = m["home"], m["away"]
        records = [(s, p) for s in [home, away] for p in s.get("players", [])[:3]]
        if not records:
            self.comparison(m, top, bottom)
            return
        self.text("ผู้เล่นน่าจับตา", 56, top + 34, 475, 52, 43, self.cyan, align="left")
        for x, title in ((579, "ราคา"), (764, "คนถือ"), (936, "xP")):
            self.text(title, x, top + 34, 164, 49, 36, SKY)
        top += 72
        step = (bottom - top) // len(records)
        if step < 42:
            raise LayoutError("Too many players for this format")
        for i, (side, p) in enumerate(records):
            mid = top + i * step + step // 2
            if i % 2 == 0:
                self.panel(30, mid - step // 2, 1020, step - 4, self.table)
            if compact or step < 88:
                self.text(
                    f"{side['short_name']}   {p['name']}", 55, mid, 430, step - 6, 34, align="left"
                )
            else:
                self.badge(side, m["season"], 90, mid, min(75, step - 22))
                self.text(p["name"], 151, mid - 20, 350, 39, 38, align="left")
                caption = f"{side['short_name']}   •   {p['position']}"
                if p.get("differential"):
                    caption += "   •   ตัวต่าง"
                self.text(caption, 151, mid + 22, 347, 34, 26, self.cyan, align="left")
            self.text(
                f"£{p['price']:.1f}m" if p.get("price") is not None else "—",
                579,
                mid,
                158,
                step - 6,
                33,
            )
            self.text(
                f"{p['ownership']:.1f}%" if p.get("ownership") is not None else "—",
                764,
                mid,
                158,
                step - 6,
                34,
            )
            self.text(_number(p.get("xp"), 1), 936, mid, 145, step - 8, 46, self.gold)

    def fixture(self, m: Json, layout: str) -> None:
        short = self.h < 1230
        tall = self.h >= 1680
        edge = 466 if short else (613 if tall else 582)
        if layout == "spotlight" and not short:
            edge -= 53
        if layout == "stats":
            edge -= 18
        self.hero(m, edge)
        top = edge + 122
        end = self.h - 80
        if m.get("insights") and (not short or layout == "single"):
            fact = m["insights"][0]["text"]
            self.panel(32, end - 87, 1016, 87, self.table, edge=self.gold)
            self.text("รู้หรือไม่?", 55, end - 44, 185, 57, 39, self.gold, align="left")
            try:
                self.text(fact, 641, end - 44, 753, 58, 35)
            except LayoutError as exc:
                if layout == "single" or "overflow" not in str(exc):
                    raise
                # A long insight can move into the caption without a truncated claim.
                self.text("อ่านบทวิเคราะห์เพิ่มเติมในแคปชัน", 641, end - 44, 753, 58, 35)
            end -= 104
        if layout == "spotlight":
            self.players(m, top, end)
        elif tall and any(m[key].get("players") for key in ("home", "away")):
            split = end - 440
            self.comparison(m, top, split, layout == "stats")
            self.players(m, split + 4, end, compact=True)
        else:
            self.comparison(m, top, end, layout == "stats" and not short)
        self.footer(m)

    def group(self, matches: list[Json], *, session: bool) -> None:
        first = matches[0]
        n = len(matches)
        top = max(290, min(540, self.h - 75 - n * 151))
        last = _local(matches[-1]["kickoff_time"])
        same_day = _local(first["kickoff_time"]).date() == last.date()
        self.header(first, top, group=True, until=last)
        if top > 362:
            self.text(
                f"พรีวิวพรีเมียร์ลีก  {n}  คู่", 540, (top + 255) // 2, 1010, 98, 70, self.gold, outline=6
            )
        step = (self.h - 80 - top) // n
        if step < 76:
            raise LayoutError("Split the album or select a taller cover")
        for i, m in enumerate(matches):
            y = top + i * step
            center = y + step // 2
            self.panel(
                27, y + 5, 1026, step - 10, self.table if not i % 2 else self.ink, edge=self.table
            )
            for x, side in ((93, m["home"]), (987, m["away"])):
                self.badge(side, m["season"], x, center, min(90, step - 24))
                self.text(
                    side["name"],
                    300 if x < 540 else 780,
                    center - 23 if session and step > 122 else center,
                    287,
                    step - 20,
                    41,
                )
                if session and step > 122:
                    self.text(
                        "ประตูเฉลี่ยที่คาด  " + _number(side.get("goals"), 2),
                        300 if x < 540 else 780,
                        center + 31,
                        285,
                        39,
                        29,
                        self.cyan,
                    )
            ko = _local(m["kickoff_time"])
            self.text(ko.strftime("%H:%M"), 540, center - 12, 168, step - 46, 50, self.gold)
            self.text(
                "เวลาไทย" if same_day else f"{ko.day} {MONTHS[ko.month - 1]}",
                540,
                center + min(35, step // 2 - 17),
                166,
                31,
                25,
                SKY,
            )
        self.footer(first)


def render(
    matches: list[Json],
    *,
    layout: str = "single",
    theme: str = "classic",
    size: tuple[int, int] = (1080, 1350),
    registry: Path | None = None,
    demo: bool = False,
) -> bytes:
    """Compose a portrait feed card, square cover, or vertical story from immutable facts."""
    if layout not in LAYOUTS or theme not in THEMES or not matches:
        raise LayoutError("Select supported layout, theme and fixture(s)")
    if len(matches) > 1 and layout not in ("cover", "session", "poster"):
        raise LayoutError("Use cover or session for multiple fixtures")
    w, h = size
    if type(w) is not int or type(h) is not int or not (720 <= w <= h <= 4096 and h <= 2 * w):
        raise LayoutError("Use portrait or square dimensions between 720 and 4096 pixels")
    identities = set()
    for match in matches:
        if not match.get("kickoff_time") or match.get("gw") is None:
            raise LayoutError("A dated gameweek is required")
        if match.get("blocks") or match.get("status") != "scheduled":
            raise LayoutError("Fixture blocked")
        if match.get("upcoming_preview") and (not demo or layout != "poster"):
            raise LayoutError("Upcoming samples require the labelled draft poster")
        for side in (match["home"], match["away"]):
            for p in side.get("players", []):
                if (
                    p.get("team_code", side["team_code"]) != side["team_code"]
                    or p.get("availability") != "a"
                ):
                    raise LayoutError("Featured player membership or availability invalid")
        identities.add((match["season"], match["fixture"]))
    if len(identities) != len(matches) or len({(m["season"], m["gw"]) for m in matches}) != 1:
        raise LayoutError("Album requires unique fixtures in one gameweek")
    card = Card(round(1080 * h / w), theme, registry, demo)
    if layout == "poster":
        from .poster import paint

        paint(card, matches)
    elif layout in ("cover", "session"):
        card.group(
            sorted(matches, key=lambda m: (_local(m["kickoff_time"]), m["fixture"])),
            session=layout == "session",
        )
    else:
        card.fixture(matches[0], layout)
    result = card.im.convert("RGB")
    if result.size != (w, h):
        result = result.resize((w, h), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    result.save(output, "PNG", compress_level=3)
    return output.getvalue()
