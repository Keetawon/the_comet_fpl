"""Measure archived injury notice and later roster coverage. Read bootstrap inputs only."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

from pydantic import BaseModel, NonNegativeInt, PositiveInt

from fpl.validate.v3_evidence_input import unique_fields
from fpl.validate.v3_fixture_availability import (
    _LONDON,
    Instant,
    _Element,
    _Event,
    _notice,
    _Team,
)

type Row = dict[str, Any]
_SEASON = "2026-27"
_LEADS = range(1, 5)


class _Round(_Event):
    deadline_time: Instant


class _Player(_Element):
    element_type: PositiveInt


class _Source(BaseModel):
    elements: list[_Player]
    teams: list[_Team]
    events: list[_Round]


class _Manifest(BaseModel):
    captured_at: Instant
    schema_version: str
    season: str
    teams: NonNegativeInt
    events: NonNegativeInt
    elements: NonNegativeInt


@dataclass(frozen=True)
class _Capture:
    stamp: datetime
    gw: int
    deadline: datetime
    digest: str
    roster: dict[int, tuple[int, _Player]]
    clubs: dict[int, int]
    folder: Path


def _read(folder: Path) -> _Capture:
    manifest = _Manifest.model_validate(
        json.loads((folder / "manifest.json").read_bytes(), object_pairs_hook=unique_fields),
        strict=True,
    )
    ts = manifest.captured_at
    if (
        manifest.season != _SEASON
        or manifest.schema_version != "1"
        or folder.name != ts.strftime("%Y-%m-%dT%H%M%SZ")
        or folder.parent.name != ts.date().isoformat()
    ):
        raise ValueError("unexpected season, schema or capture path")
    raw, digest = _verified(folder, "bootstrap-static.json.gz")
    source = _Source.model_validate(
        json.loads(gzip.decompress(raw), object_pairs_hook=unique_fields), strict=True
    )
    clubs = {t.id: t.code for t in source.teams}
    upcoming = [e for e in source.events if e.is_next]
    if (
        len(clubs) != len(source.teams)
        or len(clubs) != manifest.teams
        or len(set(clubs.values())) != manifest.teams
        or len({p.code for p in source.elements}) != len(source.elements)
        or len(source.elements) != manifest.elements
        or len({e.id for e in source.events}) != len(source.events)
        or len(source.events) != manifest.events
        or len(upcoming) != 1
        or any(p.team not in clubs or not p.status.strip() for p in source.elements)
    ):
        raise ValueError("ambiguous snapshot identities, population or next deadline")
    if any(p.news_added and p.news_added > ts for p in source.elements):
        raise ValueError("future news timestamp")
    event = upcoming[0]
    roster = {p.code: (clubs[p.team], p) for p in source.elements if p.element_type in {1, 2, 3, 4}}
    return _Capture(ts, event.id, event.deadline_time, digest, roster, clubs, folder)


def _verified(folder: Path, name: str) -> tuple[bytes, str]:
    raw = (folder / name).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    lines = (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    expected = [
        line.partition("  ")[0] for line in lines if Path(line.partition("  ")[2]).name == name
    ]
    if expected != [digest]:
        raise ValueError(f"missing or mismatched {name} checksum for {folder.name}")
    return raw, digest


def _coverage(selected: dict[int, _Capture], target: int, code: int, club: int, day: date) -> str:
    if target > max(selected):
        return "outside_window"
    cap = selected.get(target)
    if cap is None:
        return "missing_gw"
    if code not in cap.roster:
        return "missing_player"
    if cap.roster[code][0] != club:
        return "changed_club"
    return "after" if cap.stamp.astimezone(_LONDON).date() > day else "on_or_before"


def select_deadlines(
    daily: Path, *, as_of: datetime | None = None
) -> tuple[dict[int, _Capture], Row]:
    """Keep only snapshots known by cutoff, even if the local archive has grown."""
    if as_of is not None and as_of.utcoffset() is None:
        raise ValueError("cutoff needs a timezone")
    folders = sorted(
        {
            p.parent
            for pattern in ("manifest.json", "bootstrap-static.json.gz", "SHA256SUMS")
            for p in daily.glob("*/*/" + pattern)
            if as_of is None
            or datetime.strptime(p.parent.name, "%Y-%m-%dT%H%M%SZ").replace(tzinfo=UTC) <= as_of
        }
    )
    if not folders:
        raise ValueError("no daily captures")
    latest: dict[int, _Capture] = {}
    deadlines: dict[int, datetime] = {}
    archive = hashlib.sha256()
    for folder in folders:
        cap = _read(folder)
        if as_of is not None and cap.stamp > as_of:
            raise ValueError("capture outside cutoff")
        if deadlines.setdefault(cap.gw, cap.deadline) != cap.deadline:
            raise ValueError("ambiguous deadline revision")
        archive.update(f"{cap.stamp.isoformat()} {cap.digest}\n".encode())
        if cap.stamp < cap.deadline:
            latest[cap.gw] = cap
    cutoff = cap.stamp
    selected = {g: c for g, c in sorted(latest.items()) if c.deadline <= cutoff}
    if any(
        selected[a].deadline >= selected[b].deadline or selected[a].deadline > selected[b].stamp
        for a, b in pairwise(selected)
    ):
        raise ValueError("overlapping or reversed deadline windows")
    return selected, {
        "archive_through": cutoff.isoformat(),
        "daily_captures": len(folders),
        "archive_sha256": archive.hexdigest(),
    }


def audit(daily: Path) -> tuple[Row, list[Row]]:
    """Select origins independently, then measure the presence of later same-club records."""
    selected, metadata = select_deadlines(daily)

    versions: dict[tuple[int, int, datetime], set[date]] = defaultdict(set)
    rows: list[Row] = []
    injured = 0
    for gw, origin in selected.items():
        for code, (club, p) in sorted(origin.roster.items()):
            if p.status != "i" or p.chance_of_playing_next_round != 0:
                continue
            injured += 1
            day = _notice(p, 2026)
            if not p.news_added or day is None or day < origin.stamp.astimezone(_LONDON).date():
                continue
            days = versions[code, club, p.news_added]
            rows.append(
                {
                    "gw": gw,
                    "captured_at": origin.stamp.isoformat(),
                    "deadline": origin.deadline.isoformat(),
                    "code": code,
                    "club_code": club,
                    "news_added": p.news_added.isoformat(),
                    "advisory_day": day.isoformat(),
                    "first_for_version": day not in days,
                }
            )
            days.add(day)

    counts = {str(i): Counter[str]() for i in _LEADS}
    supported = 0
    for row in rows:
        for i in _LEADS:
            status = _coverage(
                selected,
                row["gw"] + i,
                row["code"],
                row["club_code"],
                date.fromisoformat(row["advisory_day"]),
            )
            row[f"next_{i}"] = status
            counts[str(i)][status] += 1
        if row["first_for_version"] and any(row[f"next_{i}"] == "after" for i in _LEADS):
            supported += 1

    return {
        "scope": "coverage_only",
        "season": _SEASON,
        **metadata,
        "selected_gws": list(selected),
        "sources": [
            {
                "gw": c.gw,
                "captured_at": c.stamp.isoformat(),
                "deadline": c.deadline.isoformat(),
                "bootstrap_gzip_sha256": c.digest,
            }
            for c in selected.values()
        ],
        "injured_zero_rows": injured,
        "fresh_dated_rows": len(rows),
        "unique_players": len({r["code"] for r in rows}),
        "notice_timestamps": len(versions),
        "timestamps_with_revisions": sum(len(ds) > 1 for ds in versions.values()),
        "notice_versions": sum(map(len, versions.values())),
        "versions_with_post_date_coverage": supported,
        "target_coverage": counts,
    }, rows


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--daily", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    summary, rows = audit(args.daily)
    args.output_dir.mkdir(parents=True, exist_ok=False)
    columns = [
        "gw",
        "captured_at",
        "deadline",
        "code",
        "club_code",
        "news_added",
        "advisory_day",
        "first_for_version",
        *(f"next_{i}" for i in _LEADS),
    ]
    with (args.output_dir / "coverage.csv").open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    with (args.output_dir / "summary.json").open("x", encoding="utf-8") as f:
        json.dump(summary, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")
    print(f"Coverage only. {len(rows)} dated rows, {summary['notice_versions']} notice versions.")


if __name__ == "__main__":
    main()
