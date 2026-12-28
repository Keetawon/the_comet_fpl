"""Content series contract, deterministic time buckets and the Matchday renderer."""

import io
import os
from copy import deepcopy
from datetime import datetime, timedelta
from functools import lru_cache
from sqlite3 import Connection
from typing import Protocol

import httpx
from PIL import Image

from . import assets, captions, facts
from .config import BKK, ROOT, Policy, Settings
from .sources import Json, instant
from .store import digest, encode, setting, write


def minutes(n: float) -> timedelta:
    return timedelta(minutes=n)


class Series(Protocol):
    purpose: str

    def discover(self, data: Json, now: datetime, policy: Policy) -> list[Json]: ...
    def groups(self, rows: list[Json], now: datetime, policy: Policy) -> list[list[Json]]: ...
    def select(self, matches: list[Json], options: Json) -> list[Json]: ...
    def graphics(self, matches: list[Json], opts: Json, cfg: Settings) -> list[bytes]: ...
    def compose(
        self,
        db: Connection,
        cfg: Settings,
        matches: list[Json],
        style: str,
        now: datetime,
        key: str,
        *,
        layout: str,
    ) -> str: ...
    def validate(self, message: str, matches: list[Json], *, layout: str) -> bool: ...
    def describe(self, matches: list[Json], count: int, *, layout: str) -> list[str]: ...


class Matchday:
    purpose = "prematch"
    validate = staticmethod(captions.validate)

    @staticmethod
    def discover(data: Json, now: datetime, policy: Policy) -> list[Json]:
        return facts.matches(
            data,
            now,
            {
                **policy.model_dump(),
                "horizon_hours": max(168, policy.discover // 60 + 1),
            },
        )

    @staticmethod
    def compose(
        db: Connection,
        cfg: Settings,
        matches: list[Json],
        style: str,
        now: datetime,
        key: str,
        *,
        layout: str,
    ) -> str:
        return caption(db, cfg, matches, style, now, key, layout=layout)

    @staticmethod
    def describe(matches: list[Json], count: int, *, layout: str) -> list[str]:
        return alt_texts(matches, count, layout=layout)

    @staticmethod
    def groups(rows: list[Json], now: datetime, policy: Policy) -> list[list[Json]]:
        """Anchor at first kickoff. Never chain adjacent windows across a whole day."""
        eligible = sorted(
            (
                m
                for m in rows
                if m["kickoff_time"]
                and m["status"] == "scheduled"
                and m["fixture"] not in policy.excluded
                and now + minutes(policy.cutoff)
                < instant(m["kickoff_time"])
                <= now + minutes(policy.discover)
            ),
            key=lambda m: (instant(m["kickoff_time"]), m["fixture"]),
        )
        groups = []
        bucket: list[Json] = []
        for m in eligible:
            if m["fixture"] in policy.standalone:
                groups.append([m])
                continue
            if (
                not bucket
                or len(bucket) >= policy.max_album
                or (m["season"], m["gw"]) != (bucket[0]["season"], bucket[0]["gw"])
                or instant(m["kickoff_time"]) - instant(bucket[0]["kickoff_time"])
                > minutes(policy.group_minutes)
            ):
                bucket = []
                groups.append(bucket)
            bucket.append(m)
        return sorted(
            groups,
            key=lambda group: (
                not any(m["fixture"] in policy.priority for m in group),
                instant(group[0]["kickoff_time"]),
                group[0]["fixture"],
            ),
        )

    @staticmethod
    def select(matches: list[Json], options: Json) -> list[Json]:
        out = deepcopy(matches)
        for m in out:
            changed = False
            for side in ("home", "away"):
                t = m[side]
                t.pop("poster_player_code", None)
                code = options["players"].get(f"{m['fixture']}-{side}")
                if code is None:
                    continue
                selected = [
                    p
                    for p in t["candidates"]
                    if p["code"] == code
                    and p["team_code"] == t["team_code"]
                    and p["availability"] == "a"
                ]
                if len(selected) != 1:
                    raise ValueError("player_no_longer_eligible")
                t["players"] = (selected + [p for p in t["players"] if p["code"] != code])[:3]
                if options.get("layout") == "poster":
                    t["poster_player_code"] = code
                changed = True
            if changed:
                facts.refresh_insights(m)
            choice = options["insights"].get(str(m["fixture"]))
            if choice:
                found = [i for i in m["insight_options"] if i["id"] == choice]
                if len(found) != 1:
                    raise ValueError("insight_no_longer_available")
                m["insights"] = (found + [i for i in m["insights"] if i["id"] != choice])[:3]
        return out

    @staticmethod
    def graphics(matches: list[Json], opts: Json, cfg: Settings) -> list[bytes]:
        from .render import LayoutError, render

        def png(group: list[Json], layout: str, size: tuple[int, int] = (1080, 1350)) -> bytes:
            blob = render(
                group,
                layout=layout,
                theme=opts["theme"],
                registry=cfg.registry,
                demo=cfg.demo,
                size=size,
            )
            with Image.open(io.BytesIO(blob)) as im:
                if im.format != "PNG" or im.size != size or len(blob) > 9_900_000:
                    raise ValueError("invalid_image")
                im.verify()
            return blob

        if not matches:
            raise LayoutError("A card requires at least one fixture")
        layout = opts["layout"]
        album = len(matches) > 1
        if layout == "poster":
            if not album:
                return [png(matches, layout)]
            # Each album starts with a schedule, then one equally sized tile per fixture.
            square = (1080, 1080)
            return [png(matches, layout, square), *(png([m], layout, square) for m in matches)]
        pages = []
        if album:
            cover = layout if layout in {"session", "cover"} else "cover"
            pages.append(png(matches, cover, (1080, 1080)))
            if layout in {"session", "cover"}:
                layout = "single"
        for match in matches:
            try:
                pages.append(png([match], layout))
            except LayoutError as exc:
                if layout != "single" or "overflow" not in str(exc).lower():
                    raise
                # The comparison layout moves lengthy analysis to the caption.
                # Keep one image per match in albums so alt text and photo limits hold.
                pages.append(png([match], "stats"))
                if not album:
                    pages.append(png([match], "spotlight"))
        return pages


SERIES: dict[str, Series] = {"matchday": Matchday()}


def options(policy: Policy, edits: Json | None = None) -> Json:
    from .render import LAYOUTS, THEMES

    o: Json = {
        "theme": policy.theme,
        "style": policy.style,
        "layout": policy.layout,
        "players": {},
        "insights": {},
    }
    if edits:
        if not isinstance(edits, dict) or set(edits) - o.keys():
            raise ValueError("unknown_option")
        o.update(edits)
    if (
        o["theme"] not in THEMES
        or o["layout"] not in LAYOUTS
        or o["style"] not in captions.STYLES
        or not isinstance(o["players"], dict)
        or not isinstance(o["insights"], dict)
    ):
        raise ValueError("invalid_options")
    return o


@lru_cache(maxsize=1)
def template_digest() -> str:
    # Templates, fonts and stadium are immutable for one process/image.
    files = [
        *sorted((ROOT / "comet_social").glob("*.py")),
        *sorted((ROOT / "assets/fonts").glob("*.ttf")),
        ROOT / "assets/themes/palettes.json",
        ROOT / "assets/themes/clubs.json",
        ROOT / "assets/stadiums/classic.png",
        ROOT / "assets/stadiums/night.png",
        ROOT / "assets/stadiums/impact.png",
    ]
    return digest([(f.name, digest(f.read_bytes())) for f in files])


def content_key(matches: list[Json], opts: Json, cfg: Settings, stage: str) -> str:
    """Ignore capture-only heartbeats, retain sports facts, timestamps in copy and all warnings."""

    def material(x: object) -> object:
        if isinstance(x, dict):
            return {
                k: material(v)
                for k, v in x.items()
                if k not in {"provenance", "official_at", "captured_at"}
            }
        if isinstance(x, list):
            return [material(v) for v in x]
        return x

    return digest(
        [
            material(matches),
            opts,
            cfg.policy.model_dump(),
            stage,
            assets.catalog(cfg.registry),
            template_digest(),
        ]
    )


def caption(
    db: Connection,
    cfg: Settings,
    group: list[Json],
    style: str,
    now: datetime,
    cache_key: str,
    *,
    layout: str,
) -> str:
    """Reserve conservative input size plus schema/instructions and output cap before I/O."""
    fallback = captions.compose(group, style, layout=layout)
    if (
        layout == "poster"
        or cfg.demo
        or cfg.provider != "openai"
        or cfg.policy.mode == "DRY_RUN"
        or not cfg.enabled
        or cfg.stop
        or setting(db, "pause") == "1"
        or not cfg.model
        or not os.getenv("OPENAI_API_KEY")
        or min(cfg.input_rate, cfg.output_rate, cfg.budget) <= 0
        or not any(m["insights"] for m in group)
    ):
        return fallback
    day = now.astimezone(BKK).date().isoformat()
    reserve = (cfg.input_rate * 16384 + cfg.output_rate * 128) / 1_000_000
    with write(db):
        cached = db.execute("SELECT caption FROM ai WHERE cache_key=?", (cache_key,)).fetchone()
        if cached:
            return (
                str(cached[0])
                if cached[0] and captions.validate(cached[0], group, layout=layout)
                else fallback
            )
        spent = db.execute(
            "SELECT COALESCE(SUM(COALESCE(cost,reserve)),0) FROM ai WHERE day=?", (day,)
        ).fetchone()[0]
        if spent + reserve > cfg.budget:
            return fallback
        db.execute("INSERT INTO ai(cache_key,day,reserve) VALUES(?,?,?)", (cache_key, day, reserve))
    usage: list[Json] = []
    with httpx.Client(trust_env=False) as http:
        selector = captions.openai_selector(
            http,
            cfg.model,
            os.environ["OPENAI_API_KEY"],
            input_usd_per_million=cfg.input_rate,
            output_usd_per_million=cfg.output_rate,
        )
        text = captions.compose(group, style, layout=layout, selector=selector, usage=usage)
    with db:
        db.execute(
            "UPDATE ai SET cost=?,usage=?,caption=? WHERE cache_key=?",
            (usage[0].get("estimated_usd") if usage else None, encode(usage), text, cache_key),
        )
    return text


def alt_texts(matches: list[Json], count: int, *, layout: str = "single") -> list[str]:
    names = [
        f"{m['home']['name']} พบ {m['away']['name']} • {instant(m['kickoff_time']).astimezone(BKK):%d/%m %H:%M} เวลาไทย"
        for m in matches
    ]
    if layout == "poster":
        if count != (len(matches) + 1 if len(matches) > 1 else 1):
            raise ValueError("Poster pages do not match the reviewed fixtures")
        descriptions = [captions.poster_alt(m) for m in matches]
    else:
        descriptions = [
            f"{name} • ประตูคาดการณ์ {m['home']['goals']:.2f} และ {m['away']['goals']:.2f} ตามลำดับ"
            for name, m in zip(names, matches, strict=True)
        ]
    return (
        ["THE COMET MATCHDAY • " + ", ".join(names), *descriptions]
        if len(matches) > 1
        else descriptions * count
    )
