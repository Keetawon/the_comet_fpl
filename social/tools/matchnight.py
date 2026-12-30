"""Prepare or recheck one manually selected fixture group. No queue writes or Page access."""

import argparse
import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import yaml

from comet_social import assets, captions, poster, sources
from comet_social.config import BKK, ROOT, Policy, Settings
from comet_social.poster_stats import comparison, recent_form
from comet_social.series import Matchday, options
from comet_social.sources import Json, instant, utc
from comet_social.store import digest


def _caption(rows: list[Json]) -> str:
    """Keep both kickoff times and any provisional qualification with the graphics."""
    dates = [instant(m["kickoff_time"]).astimezone(BKK) for m in rows]
    if len({t.date() for t in dates}) != 1 or not all(t.hour < 6 for t in dates):
        return captions.compose(rows, layout="poster")
    first = dates[0]
    previous = first.date() - timedelta(days=1)
    counts = []
    for m in rows:
        pair = comparison(m)
        if not pair or any(len(recent_form(m[k], m["fixture"])) != 5 for k in ("home", "away")):
            return captions.compose(rows, layout="poster")
        counts.extend([pair.home.provisional, pair.away.provisional])
    if len(set(counts)) != 1:
        return captions.compose(rows, layout="poster")
    note = f"\nรวมผลเบื้องต้นทีมละ {counts[0]} นัด" if counts[0] else ""
    night = f"คืนวันที่ {previous.day} {captions.MONTHS[previous.month - 1]}"
    morning = f"เช้ามืดวันที่ {first.day} {captions.MONTHS[first.month - 1]}"
    schedule = [
        f"{t:%H:%M} น.  {m['home']['name']} พบ {m['away']['name']}"
        for m, t in zip(rows, dates, strict=True)
    ]
    hook = "ถ้าตั้งปลุกมาดูได้แค่คู่เดียว จะเลือกคู่ไหนครับ 👀"
    question = f"ทีม FPL ของใครมีตัวลงครบทั้ง {len(rows)} คู่บ้างครับ?"
    if len(rows) == 2 and dates[0] == dates[1]:
        hook = f"เตะพร้อมกันตอน {first:%H:%M} น. จะตั้งปลุกหรืออยู่ยาวกันเลยครับ 😅"
        question = "สองคู่นี้ ใครคือคนที่เพื่อน ๆ หวังให้ช่วยกู้คะแนนวีคนี้ครับ?"
    return "\n".join(
        [
            hook,
            "",
            f"พรีเมียร์ลีก GW{rows[0]['gw']} • {night} ต่อ{morning} ตามเวลาไทย",
            *schedule,
            "",
            "เลื่อนดูฟอร์ม 5 นัดหลังในลีกของแต่ละทีมได้เลยครับ นัดล่าสุดอยู่ขวาสุด",
            "ส่วน xG กับ xGC เป็นค่าเฉลี่ยต่อเกมจาก 5 นัดเดียวกัน" + note,
            "",
            question,
            "",
            captions.SITE,
            f"{captions.HASHTAGS} #GW{rows[0]['gw']}",
        ]
    )


def prepare(
    data: Json, now: datetime, ids: list[int], state: Path
) -> tuple[dict[str, bytes], Json]:
    if data.get("offline") is not False or data["provenance"].get("offline") is not False:
        raise ValueError("Use a verified public release")
    if len(ids) < 2 or len(set(ids)) != len(ids) or any(type(i) is not int or i <= 0 for i in ids):
        raise ValueError("Specify distinct fixture IDs")
    rules = yaml.safe_load((ROOT / "editorial.yaml").read_text("utf-8"))["series"]["matchday"]
    policy = Policy.model_validate({**rules, "mode": "DRY_RUN", "group_minutes": 45})
    cfg = Settings(directory=state, policy=policy)
    selected = [m for m in Matchday.discover(data, now, policy) if m["fixture"] in ids]
    holds = sorted({b for m in selected for b in m["blocks"]})
    if holds:
        raise ValueError("Held: " + ", ".join(holds))
    groups = Matchday.groups(selected, now, policy)
    if len(groups) != 1 or sorted(m["fixture"] for m in groups[0]) != sorted(ids):
        raise ValueError("Missing, excluded, outside the kickoff window or split across sessions")
    opts = options(policy, {"layout": "poster"})
    rows = Matchday.select(groups[0], opts)
    before = digest(assets.catalog(cfg.registry))
    art: Json = {}
    for m in rows:
        for key in ("home", "away"):
            row = poster.select_art(m, key, cfg.registry) or assets.resolve(
                cfg.registry, m["season"], m[key]["team_code"], kind="badge"
            )
            art[f"{m['fixture']}-{key}"] = (
                {k: row.get(k) for k in ("kind", "id", "name", "player_code", "pose", "sha256")}
                if row
                else {"kind": "monogram"}
            )
    pngs = Matchday.graphics(rows, opts, cfg)
    if before != digest(assets.catalog(cfg.registry)):
        raise ValueError("Artwork changed during rendering. Regenerate and review.")
    names = ["01-cover.png"] + [
        f"{i:02d}-fixture-{m['fixture']}.png" for i, m in enumerate(rows, 2)
    ]
    files = dict(zip(names, pngs, strict=True))
    files["caption.txt"] = _caption(rows).encode("utf-8")
    alt = Matchday.describe(rows, len(pngs), layout="poster")
    files["alt-text.txt"] = "\n\n".join(
        f"{n}\n{a}" for n, a in zip(names, alt, strict=True)
    ).encode("utf-8")
    receipt = {
        "checked_at": utc(now),
        "mode": "manual",
        "queued": False,
        "source": rows[0]["provenance"],
        "run": rows[0]["run_id"],
        "artwork": art,
        "portraits": {k: a["player_code"] for k, a in art.items() if a["kind"] == "portrait"},
        "fixtures": [
            {k: m[k] for k in ("fixture", "season", "gw", "kickoff_time", "warnings")}
            | {s: {"club": m[s]["team_code"], "form": m[s]["form"]} for s in ("home", "away")}
            for m in rows
        ],
        "files": {name: digest(blob) for name, blob in files.items()},
    }
    return files, receipt


def save(out: Path, files: dict[str, bytes], receipt: Json) -> None:
    if out.exists() or out.is_symlink():
        raise FileExistsError("Choose a new output directory")
    stage = out.parent / f".album-{uuid4().hex}"
    stage.mkdir(parents=True)
    try:
        with ZipFile(stage / "matchday.zip", "x", compression=ZIP_DEFLATED) as z:
            for name, blob in files.items():
                (stage / name).write_bytes(blob)
                z.writestr(name, blob)
        (stage / "receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), "utf-8"
        )
        stage.rename(out)
    except BaseException:
        shutil.rmtree(stage)
        raise


def check(out: Path, files: dict[str, bytes]) -> None:
    with ZipFile(out / "matchday.zip") as z:
        if z.namelist() != list(files) or any(
            z.read(n) != blob or (out / n).read_bytes() != blob for n, blob in files.items()
        ):
            raise ValueError("Album has changed. Regenerate and review before posting.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True, help="Read only assets/registry.json")
    parser.add_argument("--fixtures", type=int, nargs="+", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--check", type=Path)
    args = parser.parse_args()
    data = sources.load_public()
    files, receipt = prepare(data, datetime.now(UTC), args.fixtures, args.state)
    for side, row in receipt["artwork"].items():
        print(side, row["name"] if row["kind"] == "portrait" else "fallback: " + row["kind"])
    if args.check:
        check(args.check, files)
        print("Current public checks passed and the album files match.")
    else:
        save(args.output, files, receipt)
        print("Manual upload bundle saved. Nothing was queued or published.")


if __name__ == "__main__":
    main()
