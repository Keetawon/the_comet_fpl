"""Preview the published gameweek. No worker, private state, secrets or publishing client."""

import argparse
import csv
import json
import shutil
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import yaml

from comet_social import captions, demo, gallery, sources
from comet_social.config import BKK, ROOT, Policy, Settings
from comet_social.series import Matchday, minutes, options
from comet_social.sources import Json, instant, utc
from comet_social.store import digest


def read_capture(folder: Path) -> Json:
    """Apply the public receipt and replay digest checks to an explicit review copy."""

    def read(key: str, limit: int) -> bytes:
        name = "reporting.json" if key == "live-fpl/current.json" else key.rsplit("/", 1)[-1]
        if name not in {"reporting.json", "bootstrap-static.json.gz", "fixtures.json.gz"}:
            raise ValueError("Unexpected replay input")
        with (folder / name).open("rb") as stream:
            raw = stream.read(limit + 4097)
        if len(raw) > limit + 4096:
            raise ValueError("Oversized replay input")
        return sources._decoded(raw, limit)

    return sources._official(read)


def _receipt(official: Json, now: datetime) -> Json:
    return {
        "id": official["capture_id"],
        "captured_at": official["captured_at"],
        "age_minutes": round((now - instant(official["captured_at"])).total_seconds() / 60, 1),
        "players": len(official["players"]),
        "fixtures": len(official["fixtures"]),
        "hashes": official["hashes"],
    }


def _save(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False), "utf-8")


def _poster_set(group: list[Json], folder: Path, cfg: Settings) -> list[str]:
    """Render exactly one unblocked session, with a Thai draft label on every page."""
    opts = options(cfg.policy, {"players": demo.sample_players(group), "layout": "poster"})
    rows = Matchday.select(group, opts)
    for m in rows:
        m["upcoming_preview"] = True
    message = captions.compose(rows, opts["style"], layout="poster")
    files = [f"{m['fixture']}.png" for m in rows]
    if len(rows) > 1:
        files.insert(0, "cover.png")
    blobs = Matchday.graphics(rows, opts, cfg)
    folder.mkdir()
    for name, blob in zip(files, blobs, strict=True):
        (folder / name).write_bytes(blob)
    caption = "ฉบับร่าง • สำหรับตรวจทานเท่านั้น\n\n" + message
    (folder / "caption.txt").write_text(caption, "utf-8")
    _save(
        folder / "evidence.json",
        {
            "preview_only": True,
            "run": rows[0]["run_id"],
            "source": rows[0]["provenance"],
            "posters": [demo.poster_evidence(m) for m in rows],
            "images": dict(zip(files, map(digest, blobs), strict=True)),
            "caption_sha256": digest((folder / "caption.txt").read_bytes()),
            "alt": Matchday.describe(rows, len(files), layout="poster"),
        },
    )
    return files


def _groups(
    data: Json, now: datetime, policy: Policy, gw: int, local: Json | None
) -> tuple[list[list[Json]], Json]:
    def discover(docs: Json) -> list[Json]:
        return [m for m in Matchday.discover(docs, now, policy) if m["gw"] == gw]

    official = data["official"]
    public = discover(data)
    report: Json = {
        "mode": "DRY_RUN",
        "queued": False,
        "checked_at": utc(now),
        "season": official["season"],
        "gw": gw,
        "generation": data["provenance"]["generation"],
        "public_capture": _receipt(official, now),
        "public_checks": {str(m["fixture"]): m["blocks"] for m in public},
        "preview_source": "public" if local is None else "local_replay",
        "policy": policy.model_dump(mode="json"),
    }
    rows = public
    if local is not None:
        if local["season"] != official["season"]:
            raise ValueError("Replay season mismatch")
        if instant(local["captured_at"]) < instant(official["captured_at"]):
            raise ValueError("Replay predates public capture. Rerun without --capture.")
        report["local_capture"] = _receipt(local, now)
        rows = discover(
            {
                **data,
                "official": local,
                "offline": True,
                "provenance": {
                    **data["provenance"],
                    "offline": True,
                    "official_source": "local_replay",
                },
            }
        )
    groups = Matchday.groups(rows, now, policy)
    grouped = {m["fixture"] for group in groups for m in group}
    report["outside_groups"] = [
        {"fixture": m["fixture"], "status": m["status"], "blocks": m["blocks"]}
        for m in rows
        if m["fixture"] not in grouped
    ]
    return sorted(groups, key=lambda g: instant(g[0]["kickoff_time"])), report


def _write(out: Path, groups: list[list[Json]], report: Json, cfg: Settings, now: datetime) -> None:
    p = cfg.policy
    entries = []
    sessions: list[Json] = []
    public = report["public_capture"]
    notes = [
        "Bangkok time · Sample artwork · No posts queued",
    ]
    if report["preview_source"] == "local_replay":
        notes.append(
            "Drafts use a separate FPL capture from "
            f"{instant(report['local_capture']['captured_at']).astimezone(BKK):%d %b %Y %H:%M} ICT."
        )
    public_holds = sorted({b for codes in report["public_checks"].values() for b in codes})
    if public_holds == ["availability_stale", "official_capture_stale"]:
        notes.append(
            f"Public feed on hold. The FPL capture was {public['age_minutes']:.0f} minutes old "
            f"at {now.astimezone(BKK):%H:%M} ICT."
        )
    elif public_holds:
        notes.append("Public feed holds · " + ", ".join(public_holds))
    else:
        notes.append(
            f"Public FPL capture from {instant(public['captured_at']).astimezone(BKK):%d %b %Y %H:%M} ICT."
        )
    if not groups:
        notes.append("No scheduled fixtures in the seven-day review window.")
    # Earliest possible slots for this batch alone. No assumption about server ticks or approvals.
    earliest = now
    daily: Counter[str] = Counter()
    with (out / "calendar.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Mode", "Fixtures", "Kickoff ICT", "Target ICT", "Earliest ICT", "Holds"])
        for group in groups:
            ids = "-".join(str(m["fixture"]) for m in group)
            title = " / ".join(
                f"{m['home']['short_name']} v {m['away']['short_name']}" for m in group
            )
            kickoff = instant(group[0]["kickoff_time"])
            target = kickoff - minutes(p.publish)
            stop = kickoff - minutes(p.cutoff)
            slot = max(target, earliest)
            while slot < stop:
                day = slot.astimezone(BKK).date().isoformat()
                if p.in_window(slot) and daily[day] < p.max_per_day:
                    break
                slot += minutes(1)
            holds = sorted({block for m in group for block in m["blocks"]})
            if slot >= stop:
                holds.append("no_slot_before_cutoff")
            files: list[str] = []
            if holds:
                notes.append(f"Held · {title} · {', '.join(holds)}")
            else:
                files = _poster_set(group, out / ids, cfg)
                daily[slot.astimezone(BKK).date().isoformat()] += 1
                earliest = slot + minutes(p.gap)
                entries.append(
                    (ids, title, files, f"Earliest {slot.astimezone(BKK):%d %b %H:%M} ICT")
                )
            sessions.append(
                {
                    "id": ids,
                    "matches": title,
                    "target": utc(target),
                    "earliest": None if holds else utc(slot),
                    "holds": holds,
                    "files": files,
                    "fixtures": [
                        {
                            "id": m["fixture"],
                            "kickoff": m["kickoff_time"],
                            "warnings": m["warnings"],
                            "blocks": m["blocks"],
                        }
                        for m in group
                    ],
                }
            )
            writer.writerow(
                [
                    "DRY_RUN",
                    ids,
                    kickoff.astimezone(BKK).isoformat(),
                    target.astimezone(BKK).isoformat(),
                    "" if holds else slot.astimezone(BKK).isoformat(),
                    ", ".join(holds),
                ]
            )
    report["sessions"] = sessions
    _save(out / "report.json", report)
    gallery.write_gallery(out, entries, upcoming=report["gw"], notes=tuple(notes))


def export(out: Path, data: Json, now: datetime, local: Json | None = None) -> Json:
    """Use the shipped policy. Only the discovery window and isolated output mode change."""
    if out.exists() or out.is_symlink():
        raise FileExistsError("Use a new review directory")
    if data.get("offline") is not False:
        raise ValueError("A verified public release is required")
    gw = (data["summary"].get("latest_run") or {}).get("gw_from")
    if type(gw) is not int or not 1 <= gw <= 38:
        raise ValueError("Missing published forecast gameweek")
    policy = yaml.safe_load((ROOT / "editorial.yaml").read_text("utf-8"))["series"]["matchday"]
    policy = Policy.model_validate({**policy, "mode": "DRY_RUN", "discover": 7 * 1440})
    groups, report = _groups(data, instant(now), policy, gw, local)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Inherit the chosen export directory's permissions, including Windows ACLs.
    work = out.parent / f".review-{uuid4().hex}"
    work.mkdir()
    try:
        cfg = Settings(directory=work, policy=policy, demo=True)
        _write(work, groups, report, cfg, instant(now))
        work.rename(out)
    except BaseException:
        shutil.rmtree(work)
        raise
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--capture", type=Path, help="Explicit local FPL receipt folder for review only"
    )
    args = parser.parse_args()
    local = read_capture(args.capture) if args.capture else None
    data = sources.load_public()
    result = export(args.output, data, datetime.now(UTC), local)
    slots = result["sessions"]
    print(
        json.dumps(
            {
                "mode": "DRY_RUN",
                "gw": result["gw"],
                "source": result["preview_source"],
                "sessions": len(slots),
                "rendered": sum(bool(g["files"]) for g in slots),
                "holds": [g["holds"] for g in slots if g["holds"]],
            }
        )
    )


if __name__ == "__main__":
    main()
