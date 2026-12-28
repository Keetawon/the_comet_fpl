"""Historical fixture replay. The only publisher imported for this flow is MockPublisher."""

import csv
import gzip
import json
import tempfile
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from . import assets, facts, metrics, render, sources
from .config import BKK, ROOT, Policy, Settings
from .delivery import Delivery
from .gallery import write_gallery
from .poster import featured
from .poster_stats import comparison, recent_form
from .series import minutes
from .sources import Json, instant
from .store import connect, encode, image, migrate

SAMPLE = ROOT / "examples/gw17.json.gz"
AS_OF = instant("2026-12-25T10:00:00Z")


def extract(root: Path, official: Path | None, output: Path) -> None:
    """Build a portable, football-only offline test case from a sanitized historical export."""
    data = sources.load_local(root, official)
    matches = facts.matches(
        data, AS_OF, {"max_availability_minutes": 7200, "max_official_minutes": 7200}
    )
    group = [m for m in matches if m["gw"] == 17 and m["season"] == "2026-27"]
    if len(group) != 10 or any(m["blocks"] or not m["provenance"]["offline"] for m in group):
        raise ValueError("Historical replay requires the complete verified December GW17 export")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as f:
        f.write(gzip.compress(encode(group).encode(), mtime=0))


def sample() -> list[Json]:
    rows: list[Json] = json.loads(gzip.decompress(SAMPLE.read_bytes()))
    for m in rows:
        if not m["provenance"]["offline"]:
            raise ValueError("Requires offline evidence")
        facts.refresh_insights(m)
    return rows


def settings(directory: Path, simulate: bool = False) -> Settings:
    return Settings(
        directory=directory,
        page="100",
        demo=True,
        enabled=simulate,
        stop=not simulate,
        policy=Policy(
            mode="REVIEW_REQUIRED" if simulate else "DRY_RUN",
            max_availability_minutes=10080,
            max_official_minutes=10080,
            discover=4320,
        ),
    )


def sample_players(matches: list[Json]) -> dict[str, int]:
    """Pin only available, matching candidates with sample art for an isolated preview."""
    players: dict[str, int] = {}
    for m in matches:
        for side in ("home", "away"):
            t = m[side]
            for p in t["candidates"]:
                if p["availability"] == "a" and assets.resolve(
                    None,
                    m["season"],
                    t["team_code"],
                    p,
                    home=side == "home",
                    demo=True,
                    kind="portrait",
                    pose="duel",
                ):
                    players[f"{m['fixture']}-{side}"] = p["code"]
                    break
    return players


def seed(directory: Path) -> Settings:
    cfg = settings(directory)
    migrate(directory)
    with closing(connect(directory)) as db:
        svc = Delivery(db, cfg, lambda: AS_OF)
        if not db.execute("SELECT 1 FROM jobs WHERE scope=?", (cfg.scope,)).fetchone():
            rows = sample()
            jobs = svc.plan(rows, AS_OF, preview=True)
            for jid in jobs:
                j = svc.require_job(jid)
                if j["state"] != "review":
                    raise ValueError(f"Preview blocked: {j['error']}")
                matches = json.loads(j["fixtures"])
                opts = json.loads(j["options"])
                opts["players"] = sample_players(matches)
                opts["style"] = {166: "informative", 169: "humorous", 168: "storytelling"}.get(
                    matches[0]["fixture"], "friendly"
                )
                svc.action(
                    {"action": "regenerate", "job": jid, "version": j["version"], "options": opts}
                )
    return cfg


def simulate() -> list[Json]:
    from .facebook import MockPublisher

    results = []
    for failure in (None, "ambiguous", "retryable"):
        with tempfile.TemporaryDirectory() as temp:
            cfg = settings(Path(temp), True)
            m = next(m for m in sample() if m["fixture"] == 168)
            when = instant(m["kickoff_time"]) - minutes(175)
            migrate(cfg.directory)
            with closing(connect(cfg.directory)) as db:
                svc = Delivery(db, cfg, lambda: when)  # noqa: B023 - advance the simulated clock
                (jid,) = svc.plan([m], when)
                j = svc.require_job(jid)
                svc.action({"action": "approve", "job": jid, "version": j["version"]})
                publisher = MockPublisher(fail=failure)
                when = instant(j["due"])
                svc.send(jid, [m], publisher, when)
                if failure == "ambiguous":
                    if svc.send(jid, [m], publisher, when):
                        raise RuntimeError("Ambiguous dispatch was repeated")
                    svc.reconcile(jid, next(iter(publisher.posts)), publisher)
                if failure == "retryable":
                    when += minutes(10)
                    svc.send(jid, [m], publisher, when)
                posted = db.execute("SELECT * FROM posts").fetchone()
                if not posted or not posted["simulated"] or len(publisher.posts) != 1:
                    raise RuntimeError("Expected one confirmed mock post")
                metrics.collect(
                    db, publisher, posted["post_id"], when + minutes(72 * 60), published_at=when
                )
                results.append(
                    {
                        "simulated": True,
                        "scenario": failure or "success",
                        "events": [dict(r) for r in db.execute("SELECT * FROM events ORDER BY id")],
                        "post": json.loads(posted["receipt"]),
                        "cohorts": metrics.report(db)["cohorts"],
                    }
                )
    return results


def poster_evidence(m: Json) -> Json:
    """Show the exact recent windows and editorial artwork behind an offline tile."""
    card = render.Card(1080, "classic", None, True)
    stats = comparison(m)
    sides = {}
    for key in ("home", "away"):
        art = featured(card, m, key)
        results = recent_form(m[key], m["fixture"])
        sides[key] = {
            "club": m[key]["name"],
            "team_code": m[key]["team_code"],
            "fixtures": m[key]["form"]["fixtures"] if stats or results else [],
            "results_oldest_first": results,
            "illustration": (
                {
                    k: art.get(k)
                    for k in ("id", "kind", "name", "player_code", "pose", "facing", "status")
                }
                if art
                else None
            ),
        }
    return {"fixture": m["fixture"], **sides, "per_match": asdict(stats) if stats else None}


def export(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=False)
    entries = []
    with tempfile.TemporaryDirectory() as temp:
        cfg = seed(Path(temp))
        with (
            closing(connect(cfg.directory)) as db,
            (out / "calendar.csv").open("w", encoding="utf-8-sig", newline="") as calendar,
        ):
            svc = Delivery(db, cfg, lambda: AS_OF)
            writer = csv.writer(calendar)
            writer.writerow(
                [
                    "Historical demo",
                    "Fixture IDs",
                    "Matches",
                    "Publish Bangkok",
                    "Kickoff Bangkok",
                    "Images",
                    "Status",
                ]
            )
            for j in db.execute("SELECT * FROM jobs ORDER BY kickoff"):
                v = svc.version(j)
                ms = json.loads(v["facts"])
                ids = "-".join(str(m["fixture"]) for m in ms)
                if len(ms) > 1:
                    # A separate art study for the same fixture with no featured player.
                    clubs = deepcopy(ms[0])
                    for side in ("home", "away"):
                        clubs[side]["players"] = []
                        clubs[side].pop("poster_player_code", None)
                    (out / "badge-fallback.png").write_bytes(
                        render.render([clubs], layout="poster", demo=True, size=(1080, 1080))
                    )
                folder = out / ("album" if len(ms) > 1 else ids)
                folder.mkdir()
                names = []
                for n, key in enumerate(json.loads(v["images"])):
                    name = (
                        "cover.png"
                        if len(ms) > 1 and n == 0
                        else str(ms[n - 1 if len(ms) > 1 else 0]["fixture"]) + ".png"
                    )
                    (folder / name).write_bytes(image(db, key))
                    names.append(name)
                (folder / "caption.txt").write_text(
                    "ตัวอย่างย้อนหลัง • GW17 ฤดูกาล 2026/27\n\n" + v["caption"], "utf-8"
                )
                (folder / "evidence.json").write_text(
                    encode(
                        {
                            "offline": True,
                            "version": v["id"],
                            "sources": json.loads(v["evidence"]),
                            "posters": [poster_evidence(m) for m in ms],
                            "insights": [m["insights"] for m in ms],
                            "images": json.loads(v["images"]),
                        }
                    ),
                    "utf-8",
                )
                if ids == "168":
                    for name, layout, size in [
                        ("story", "poster", (1080, 1920)),
                        ("stats", "stats", (1080, 1350)),
                        ("players", "spotlight", (1080, 1350)),
                    ]:
                        (folder / f"{name}.png").write_bytes(
                            render.render(ms, layout=layout, size=size, demo=True)
                        )
                title = " / ".join(
                    m["home"]["short_name"] + " v " + m["away"]["short_name"] for m in ms
                )
                entries.append(
                    (
                        folder.name,
                        title,
                        names,
                        instant(j["due"]).astimezone(BKK).strftime("%d %b %H:%M"),
                    )
                )
                writer.writerow(
                    [
                        "DRY_RUN",
                        ids,
                        title,
                        instant(j["due"]).astimezone(BKK).isoformat(),
                        instant(j["kickoff"]).astimezone(BKK).isoformat(),
                        " ".join(names),
                        j["state"],
                    ]
                )
    (out / "mock-results.json").write_text(
        json.dumps(simulate(), ensure_ascii=False, indent=2), "utf-8"
    )
    write_gallery(out, entries)
