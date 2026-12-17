"""Descriptive V3.1 injury follow-up. No fitting, scoring or changes to forecasts."""

import gzip
import json
from collections import Counter
from datetime import UTC, date, datetime
from math import sqrt
from pathlib import Path
from statistics import NormalDist, fmean, median

from pydantic import TypeAdapter
from scripts.v31_injury_coverage import Row, _Capture, _Player, _verified, select_deadlines
from scripts.v31_recovery_history import History

from fpl.publish.v31_matchup_sources import _Game
from fpl.validate.v3_evidence_input import unique_fields
from fpl.validate.v3_fixture_availability import _LONDON, _notice

CUTOFF = datetime(2026, 12, 11, 22, 53, 19, tzinfo=UTC)
THROUGH = 14
BANDS = ("before", "same_day", "days_1_7", "days_8_14", "days_15_plus")
_Z = NormalDist().inv_cdf(0.975)
type Calendar = dict[int, _Capture]


def band(days: int) -> str:
    if days < 0:
        return "before"
    if days == 0:
        return "same_day"
    if days <= 7:
        return "days_1_7"
    return "days_8_14" if days <= 14 else "days_15_plus"


def _listed(p: _Player) -> bool | None:
    if p.status == "a":
        return True if p.chance_of_playing_next_round in (None, 100) else None
    return False if p.status in {"i", "d", "s", "u", "n"} else None


def _schedule(cap: _Capture) -> tuple[list[_Game], str]:
    raw, digest = _verified(cap.folder, "fixtures.json.gz")
    manifest = json.loads(
        (cap.folder / "manifest.json").read_bytes(), object_pairs_hook=unique_fields
    )
    games = TypeAdapter(list[_Game]).validate_python(
        json.loads(gzip.decompress(raw), object_pairs_hook=unique_fields), strict=True
    )
    if (
        type(manifest["fixtures"]) is not int
        or manifest["fixtures"] != len(games)
        or len({g.id for g in games}) != len(games)
        or any(
            g.team_h not in cap.clubs or g.team_a not in cap.clubs or g.team_a == g.team_h
            for g in games
        )
    ):
        raise ValueError("invalid fixture identities or count")
    future = [g for g in games if g.event is not None and cap.gw < g.event <= cap.gw + 4]
    if any(g.finished or (g.kickoff_time and g.kickoff_time <= cap.deadline) for g in future):
        raise ValueError("impossible future fixture")
    return future, digest


def _reference(
    selected: Calendar, history: dict[int, History], start: int, code: int, club: int
) -> int | None:
    first = selected[start]
    news = first.roster[code][1].news_added
    if news is None:
        return None
    minutes = []
    for gw in range(start - 3, start):
        cap, h = selected.get(gw), history.get(gw)
        if cap is None or h is None or h.captured_at >= first.stamp or h.captured_at > news:
            return None
        entry = cap.roster.get(code)
        fixtures = h.clubs.get(club, ())
        if not entry or entry[0] != club or not _listed(entry[1]) or len(fixtures) != 1:
            return None
        match = h.matches.get((code, club, fixtures[0]))
        if not match or not cap.deadline <= match.kickoff < h.captured_at:
            return None
        minutes.append(match.minutes)
    return int(median(minutes)) or None


def _anchors(selected: Calendar) -> list[tuple[int, _Capture, int, int, date]]:
    """One anchor per uninterrupted i/d spell. Use only evidence through that capture."""
    spells: dict[tuple[int, int], tuple[int, int, bool]] = {}
    anchors = []
    for gw, cap in selected.items():
        for code, (club, p) in sorted(cap.roster.items()):
            if p.status not in {"i", "d"}:
                continue
            start, last, used = spells.get((code, club), (gw, gw - 1, False))
            if last != gw - 1:
                start, used = gw, False
            day = _notice(p, 2026)
            if (
                not used
                and p.status == "i"
                and p.chance_of_playing_next_round == 0
                and p.news_added
                and day
                and day >= cap.stamp.astimezone(_LONDON).date()
            ):
                anchors.append((start, cap, code, club, day))
                used = True
            spells[code, club] = (start, gw, used)
    return anchors


def _targets(selected: Calendar, info: Row) -> list[Row]:
    """Freeze the cohort, order, and time bands before accessing labels."""
    anchors = _anchors(selected)
    info.update(anchors=len(anchors), duplicates=0, unscheduled=0)
    schedules: dict[int, list[_Game]] = {}
    seen: set[tuple[int, str]] = set()
    rows: list[Row] = []
    for start, cap, code, club, day in anchors:
        if cap.gw not in schedules:
            schedules[cap.gw], digest = _schedule(cap)
            info["daily"][cap.gw]["fixtures_gzip_sha256"] = digest
        games = [g for g in schedules[cap.gw] if club in (cap.clubs[g.team_h], cap.clubs[g.team_a])]
        info["unscheduled"] += sum(g.kickoff_time is None for g in games)
        for kickoff, fixture, gw, home, away in sorted(
            (g.kickoff_time, g.id, g.event, cap.clubs[g.team_h], cap.clubs[g.team_a])
            for g in games
            if g.kickoff_time is not None
        ):
            offset = (kickoff.astimezone(_LONDON).date() - day).days
            key = code, band(offset)
            if key in seen:
                info["duplicates"] += 1
                continue
            seen.add(key)
            rows.append(
                {
                    "code": code,
                    "club": club,
                    "spell_gw": start,
                    "origin_gw": cap.gw,
                    "observed_at": cap.stamp.isoformat(),
                    "advisory_day": day.isoformat(),
                    "gw": gw,
                    "fixture": fixture,
                    "home_code": home,
                    "away_code": away,
                    "kickoff": kickoff.isoformat(),
                    "offset": offset,
                    "band": band(offset),
                    "target_observed_at": None,
                    "status": None,
                    "chance": None,
                    "listed": None,
                    "reason": None,
                    "previous_minutes": None,
                    "minutes": None,
                    "started": None,
                    "sub": None,
                    "sixty": None,
                    "at_previous_minutes": None,
                }
            )
    return rows


def _attach(row: Row, selected: Calendar, history: dict[int, History]) -> str:
    code, club, target = row["code"], row["club"], row["gw"]
    if target > max(selected):
        return "outside_window"
    for gw in range(row["origin_gw"] + 1, target + 1):
        if gw not in selected:
            return "missing_gw"
        entry = selected[gw].roster.get(code)
        if not entry:
            return "missing_player"
        if entry[0] != club:
            return "changed_club"
    cap = selected[target]
    p = cap.roster[code][1]
    row.update(
        target_observed_at=cap.stamp.isoformat(),
        status=p.status,
        chance=p.chance_of_playing_next_round,
        listed=_listed(p),
    )
    h = history.get(target)
    if h is None:
        return "no_final_history"
    fixture = row["fixture"]
    if fixture not in h.clubs.get(club, ()) or h.sides.get(fixture) != (
        row["home_code"],
        row["away_code"],
    ):
        return "schedule_changed"
    match = h.matches.get((code, club, fixture))
    if match is None:
        return "missing_result"
    if match.kickoff != datetime.fromisoformat(row["kickoff"]):
        return "schedule_changed"
    if not cap.deadline <= match.kickoff < h.captured_at:
        raise ValueError("invalid outcome timing")
    reference = row["previous_minutes"]
    row.update(
        minutes=match.minutes,
        started=match.started,
        sub=not match.started and match.minutes > 0,
        sixty=match.minutes >= 60,
        at_previous_minutes=match.minutes >= reference if reference else None,
    )
    return "observed"


def follow_up(
    daily: Path, history: dict[int, History], *, as_of: datetime, through_gw: int
) -> tuple[Row, list[Row]]:
    captures, info = select_deadlines(daily, as_of=as_of)
    selected = {g: c for g, c in captures.items() if g <= through_gw}
    known = {g: h for g, h in history.items() if g <= through_gw and h.captured_at <= as_of}
    if not selected:
        raise ValueError("no completed deadlines")
    info.update(
        as_of=as_of.isoformat(),
        through_gw=through_gw,
        daily={
            g: {
                "stamp": c.stamp.isoformat(),
                "deadline": c.deadline.isoformat(),
                "bootstrap_gzip_sha256": c.digest,
            }
            for g, c in selected.items()
        },
        history={
            g: {"stamp": h.captured_at.isoformat(), "digest": h.digest} for g, h in known.items()
        },
    )
    rows = _targets(selected, info)
    for row in rows:
        row["previous_minutes"] = _reference(
            selected, known, row["spell_gw"], row["code"], row["club"]
        )
        row["reason"] = _attach(row, selected, known)
    info["follow_up"] = Counter(r["reason"] for r in rows)
    return info, rows


def _rate(values: list[bool]) -> Row:
    n, k = len(values), sum(values)
    if not n:
        return {"n": 0, "count": 0, "rate": None, "low": None, "high": None}
    p = k / n
    center = (k + _Z**2 / 2) / (n + _Z**2)
    half = _Z * sqrt(k * (1 - p) + _Z**2 / 4) / (n + _Z**2)
    return {
        "n": n,
        "count": k,
        "rate": p,
        "low": max(0, center - half),
        "high": min(1, center + half),
    }


def rates(rows: list[Row], *, exclude_code: int | None = None) -> Row:
    group = [r for r in rows if r["code"] != exclude_code]
    if len(group) != len({r["code"] for r in group}):
        raise ValueError("expected one observation per player in a single time band")
    measured = [r for r in group if r["minutes"] is not None]
    summary: Row = {
        "players": len(group),
        "listed": _rate([r["listed"] for r in group if r["listed"] is not None]),
        "played_while_flagged": sum(r["minutes"] > 0 and r["listed"] is False for r in measured),
    }
    for suffix, sample in (("", measured), ("_when_listed", [r for r in measured if r["listed"]])):
        summary["played" + suffix] = _rate([r["minutes"] > 0 for r in sample])
        for field in ("started", "sub", "sixty", "at_previous_minutes"):
            summary[field + suffix] = _rate([r[field] for r in sample if r[field] is not None])
        summary["mean_minutes" + suffix] = fmean(r["minutes"] for r in sample) if sample else None
    return summary
