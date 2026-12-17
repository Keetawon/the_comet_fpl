"""First observed injury-flagged absence and subsequent minutes, descriptive only."""

import hashlib
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import fmean

from scripts.v31_injury_coverage import Row, _Capture, _Player
from scripts.v31_preinjury import _captures, _window
from scripts.v31_recovery import CUTOFF, THROUGH, Calendar
from scripts.v31_recovery_history import History, Match, load_history

_BANDS = ("all", "1", "2-3", "4+")


def _label(p: _Player) -> str | None:
    if p.status not in ("i", "d") or not p.news_added or not p.news:
        return None
    head = p.news.partition(" - ")[0].strip()
    if re.search(r"suspend|suspension|parent club|ineligible", p.news, re.I):
        return None
    if re.fullmatch(r"(?:[A-Za-z /'-]+ injury|Knock|Concussion)", head, re.I):
        return head
    return None


def _continuity(
    caps: list[_Capture], start: datetime, end: datetime, code: int, club: int
) -> str | None:
    for cap in caps:
        if start <= cap.stamp <= end:
            if code not in cap.roster:
                return "missing_player"
            if cap.roster[code][0] != club:
                return "changed_club"
    return None


def _result(cap: _Capture, h: History | None, code: int, club: int) -> tuple[int, Match] | str:
    if h is None:
        return "missing_history"
    if club not in h.clubs:
        return "unknown_club"
    games = h.clubs[club]
    if not games:
        return "blank"
    if len(games) != 1:
        return "double"
    fixture = games[0]
    m = h.matches.get((code, club, fixture))
    if m is None:
        return "missing_leg"
    if (
        club not in h.sides.get(fixture, ())
        or not cap.deadline <= m.kickoff < h.captured_at
        or (m.started and not m.minutes)
    ):
        return "invalid_leg"
    return fixture, m


def _preceded_by_play(
    caps: list[_Capture],
    selected: Calendar,
    history: dict[int, History],
    origin: _Capture,
    code: int,
    club: int,
) -> bool:
    """An observed preceding appearance establishes a boundary to the missed run."""
    for g in range(origin.gw - 1, 0, -1):
        cap = selected.get(g)
        if not cap or _continuity(caps, cap.stamp, origin.stamp, code, club):
            return False
        leg = _result(cap, history.get(g), code, club)
        if leg != "blank":
            return not isinstance(leg, str) and leg[1].minutes > 0
    return False


def _prior(
    row: Row,
    caps: list[_Capture],
    selected: Calendar,
    history: dict[int, History],
    origin: _Capture,
    code: int,
    club: int,
) -> str:
    """The first observed flag fixes the boundary even when the next notice changes."""
    first = origin
    for cap in reversed(caps):
        if cap.stamp > origin.stamp:
            continue
        entry = cap.roster.get(code)
        if not entry or entry[0] != club or entry[1].status not in ("i", "d"):
            break
        first = cap
    news = first.roster[code][1].news_added
    if not news or first.stamp >= first.deadline:
        return "unverified_flag"
    boundary = min(first.stamp, news)
    row["role_boundary"] = boundary.isoformat()
    earliest = selected.get(first.gw - 3)
    if earliest:
        reason = _continuity(caps, earliest.stamp, origin.stamp, code, club)
        if reason:
            return reason
    prior: Row = {}
    reason = _window(prior, code, club, first, boundary, selected, history)
    if reason == "supported":
        row["prior_starts"] = prior["starts"]
        for field in ("fixtures", "minutes", "start_flags"):
            row["prior_" + field] = "|".join(map(str, prior[field]))
    return reason


def _track(
    row: Row,
    caps: list[_Capture],
    selected: Calendar,
    history: dict[int, History],
    origin: _Capture,
    code: int,
    club: int,
) -> str:
    missed = []
    labels = []
    flags = []
    returned = 0
    prev = origin.stamp
    last_kickoff = origin.deadline
    for g in range(origin.gw, THROUGH + 1):
        cap = selected.get(g)
        if not cap:
            return "missing_gw" if g < max(selected) else "outside_window"
        broken = _continuity(caps, prev, cap.stamp, code, club)
        if broken:
            return broken
        prev = cap.stamp
        leg = _result(cap, history.get(g), code, club)
        if leg == "blank":
            continue
        if isinstance(leg, str):
            return leg
        fixture, m = leg
        if m.kickoff < last_kickoff:
            return "invalid_leg"
        last_kickoff = m.kickoff
        p = cap.roster[code][1]
        if not returned and not m.minutes:
            label = _label(p)
            if not label:
                return "unflagged_zero" if p.status == "a" else "unverified_flag"
            missed.append(fixture)
            labels.append(label)
            flags.append(p.status)
            row.update(
                missed=len(missed),
                missed_fixtures="|".join(map(str, missed)),
                missed_labels="|".join(labels),
                missed_flags="|".join(flags),
            )
            continue
        returned += 1
        tag = f"game{returned}_"
        row[tag + "fixture"] = fixture
        row[tag + "gw"] = g
        row[tag + "minutes"] = m.minutes
        row[tag + "started"] = m.started
        row[tag + "status"] = p.status
        row[tag + "kickoff"] = m.kickoff.isoformat()
        if returned == 3:
            return "complete"
    return "outside_window"


def _metrics(rows: list[Row], game: int) -> Row:
    minutes = [r[f"game{game}_minutes"] for r in rows]
    starts = sum(r[f"game{game}_started"] for r in rows)
    played = sum(m > 0 for m in minutes)
    return {
        "n": len(rows),
        "starts": starts,
        "played": played,
        "sub": played - starts,
        "sixty": sum(m >= 60 for m in minutes),
        "mean_minutes": fmean(minutes) if minutes else None,
    }


def _groups(rows: list[Row]) -> Row:
    out: Row = {}
    for band in _BANDS:
        group = [r for r in rows if band == "all" or r["duration"] == band]
        returns = [r for r in group if r["game1_minutes"] is not None]
        matched = [r for r in group if r["reason"] == "complete"]
        out[band] = {
            "players": len(group),
            "left_censored": sum(r["left_censored"] for r in group),
            "unreturned": len(group) - len(returns),
            "incomplete_after_return": len(returns) - len(matched),
            "first": _metrics(returns, 1),
            "matched": [_metrics(matched, g) for g in (1, 2, 3)],
        }
    return out


def study(daily: Path, history: Path) -> tuple[Row, list[Row]]:
    """Keep one first qualifying zero per player, even if the later path is incomplete."""
    caps, deadlines = _captures(daily, CUTOFF)
    selected = {g: c for g, c in deadlines.items() if g <= THROUGH and c.deadline <= CUTOFF}
    known = {
        g: h
        for g, h in load_history(history, as_of=CUTOFF, through_gw=THROUGH).items()
        if g <= THROUGH and h.captured_at <= CUTOFF
    }
    if not selected:
        raise ValueError("no eligible deadlines")
    rows: list[Row] = []
    seen: set[int] = set()
    unavailable: Counter[str] = Counter()
    for gw, cap in sorted(selected.items()):
        for code, (club, p) in sorted(cap.roster.items()):
            if code in seen or not _label(p) or not p.news_added:
                continue
            leg = _result(cap, known.get(gw), code, club)
            if isinstance(leg, str):
                unavailable[leg] += 1
                continue
            if leg[1].minutes:
                continue
            seen.add(code)
            row: Row = {
                "code": code,
                "club_code": club,
                "origin_gw": gw,
                "origin_fixture": leg[0],
                "origin_status": p.status,
                "origin_observed_at": cap.stamp.isoformat(),
                "origin_news_added": p.news_added.isoformat(),
                "left_censored": not _preceded_by_play(caps, selected, known, cap, code, club),
                "prior_starts": None,
                "prior_minutes": None,
                "prior_start_flags": None,
                "prior_fixtures": None,
                "role_boundary": None,
                "missed": 0,
                "missed_flags": None,
                "missed_fixtures": None,
                "missed_labels": None,
                "duration": None,
                "reason": None,
            }
            for i in (1, 2, 3):
                for field in ("gw", "fixture", "kickoff", "status", "minutes", "started"):
                    row[f"game{i}_{field}"] = None
            row["role_reason"] = _prior(row, caps, selected, known, cap, code, club)
            row["reason"] = _track(row, caps, selected, known, cap, code, club)
            n = row["missed"]
            row["duration"] = "1" if n == 1 else "2-3" if n < 4 else "4+"
            rows.append(row)
    archive = hashlib.sha256()
    for c in caps:
        archive.update(f"{c.stamp.isoformat()} {c.digest}\n".encode())
    meta: Row = {
        "scope": "descriptive_only",
        "season": "2026-27",
        "as_of": CUTOFF.isoformat(),
        "through_gw": THROUGH,
        "archive_sha256": archive.hexdigest(),
        "daily_captures": len(caps),
        "daily": {
            str(g): {
                "deadline": c.deadline.isoformat(),
                "stamp": c.stamp.isoformat(),
                "bootstrap_gzip_sha256": c.digest,
            }
            for g, c in selected.items()
        },
        "history": {
            str(g): {"stamp": h.captured_at.isoformat(), "digest": h.digest}
            for g, h in known.items()
        },
        "unresolved_origin_records": unavailable,
        "reasons": Counter(r["reason"] for r in rows),
        "role_reasons": Counter(r["role_reason"] for r in rows),
        "duration": _groups(rows),
        "preceded_by_play": _groups([r for r in rows if not r["left_censored"]]),
    }
    return meta, rows
