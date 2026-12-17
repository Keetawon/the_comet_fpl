"""Raw starting roles before an observed injury flag. For local V3.1 scenarios only."""

import hashlib
import json
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

from scripts.v31_injury_coverage import Row, _Capture, _Player, _read, _Source
from scripts.v31_recovery_history import History, load_history

from fpl.validate.v3_evidence_input import unique_fields
from fpl.validate.v3_fixture_availability import _LONDON, _notice


def _captures(daily: Path, cutoff: datetime) -> tuple[list[_Capture], dict[int, _Capture]]:
    """Verify all archived observations, including flags between successive deadlines."""
    folders = sorted(
        {
            p.parent
            for pattern in ("manifest.json", "bootstrap-static.json.gz", "SHA256SUMS")
            for p in daily.glob("*/*/" + pattern)
            if datetime.strptime(p.parent.name, "%Y-%m-%dT%H%M%SZ").replace(tzinfo=UTC) <= cutoff
        }
    )
    caps = [_read(folder) for folder in folders]
    if not caps or any(c.stamp > cutoff for c in caps):
        raise ValueError("no valid daily archive at cutoff")
    if any(
        a.stamp >= b.stamp
        or b.gw < a.gw
        or (b.gw == a.gw and b.deadline != a.deadline)
        or (b.gw > a.gw and (a.deadline > b.stamp or a.deadline >= b.deadline))
        for a, b in pairwise(caps)
    ):
        raise ValueError("inconsistent archived deadline sequence")
    return caps, {c.gw: c for c in caps if c.stamp < c.deadline}


def _current(
    bootstrap: bytes, cutoff: datetime, latest: _Capture
) -> tuple[int, dict[int, tuple[int, _Player]]]:
    src = _Source.model_validate(
        json.loads(bootstrap, object_pairs_hook=unique_fields), strict=True
    )
    clubs = {t.id: t.code for t in src.teams}
    upcoming = [e for e in src.events if e.is_next]
    if (
        len(clubs) != len(src.teams)
        or len(set(clubs.values())) != len(clubs)
        or len({p.code for p in src.elements}) != len(src.elements)
        or any(p.team not in clubs for p in src.elements)
        or len({e.id for e in src.events}) != len(src.events)
        or len(upcoming) != 1
        or upcoming[0].deadline_time <= cutoff
        or not 1 <= upcoming[0].id <= 38
    ):
        raise ValueError("ambiguous bootstrap identities or next deadline")
    if any(p.news_added and p.news_added > cutoff for p in src.elements):
        raise ValueError("future bootstrap news timestamp")
    event = upcoming[0]
    if (event.id == latest.gw and event.deadline_time != latest.deadline) or (
        event.id > latest.gw and latest.deadline > cutoff
    ):
        raise ValueError("bootstrap and daily deadline disagree")
    return upcoming[0].id, {
        p.code: (clubs[p.team], p) for p in src.elements if p.element_type in (1, 2, 3, 4)
    }


def _window(
    row: Row,
    code: int,
    club: int,
    first: _Capture,
    boundary: datetime,
    selected: dict[int, _Capture],
    history: dict[int, History],
) -> str:
    """Use three successive prior weeks. A late finalization cannot move the window."""
    if first.gw <= 3:
        return "short_history"
    starts = []
    minutes = []
    fixtures = []
    for gw in range(first.gw - 3, first.gw):
        cap = selected.get(gw)
        if cap is None:
            return "missing_gw"
        entry = cap.roster.get(code)
        if entry is None:
            return "missing_player"
        if entry[0] != club:
            return "changed_club"
        p = entry[1]
        if (
            cap.stamp >= boundary
            or p.status != "a"
            or p.chance_of_playing_next_round not in (None, 100)
        ):
            return "unverified_spell"
        h = history.get(gw)
        if h is None:
            return "missing_history"
        if h.captured_at >= boundary:
            return "late_history"
        games = h.clubs.get(club, ())
        if len(games) != 1:
            return "not_single_fixture"
        f = games[0]
        leg = h.matches.get((code, club, f))
        if leg is None:
            return "missing_leg"
        if not cap.deadline <= leg.kickoff < h.captured_at or (leg.started and not leg.minutes):
            return "invalid_leg"
        fixtures.append(f)
        minutes.append(leg.minutes)
        starts.append(int(leg.started))
    row.update(starts=sum(starts), start_flags=starts, minutes=minutes, fixtures=fixtures)
    return "supported"


def _role(
    row: Row,
    code: int,
    gw: int,
    current: dict[int, tuple[int, _Player]],
    cutoff: datetime,
    caps: list[_Capture],
    selected: dict[int, _Capture],
    history: dict[int, History],
) -> str:
    if code not in current:
        return "missing_player"
    club, p = current[code]
    row.update(club_code=club)
    day = _notice(p, 2026)
    if (
        p.status != "i"
        or p.chance_of_playing_next_round != 0
        or not p.news_added
        or not day
        or day < cutoff.astimezone(_LONDON).date()
    ):
        return "unverified_notice"
    latest = caps[-1]
    if not 0 <= gw - latest.gw <= 1:
        return "missing_gw"
    first = None
    boundary = None
    last_gw = gw
    for cap in reversed(caps):
        entry = cap.roster.get(code)
        if entry is None:
            return "missing_player"
        if entry[0] != club:
            return "changed_club"
        player = entry[1]
        if player.status not in {"i", "d"}:
            if boundary is None or cap.stamp >= boundary:
                return "unverified_spell"
            break
        if last_gw - cap.gw > 1:
            return "missing_gw"
        if not player.news_added:
            return "unverified_notice"
        if cap is latest and player.news_added != p.news_added:
            return "unverified_news_gap"
        first = cap
        boundary = min(cap.stamp, player.news_added)
        last_gw = cap.gw
    if first is None or boundary is None or first.stamp >= first.deadline:
        return "unverified_spell"
    # The first observed signal fixes the boundary. A later revision to the same
    # uninterrupted sequence of flags cannot move the window forward.
    row.update(
        flag_gw=first.gw, boundary=boundary.isoformat(), first_observed=first.stamp.isoformat()
    )
    # A transfer or missing registry row between deadline captures breaks identity,
    # even if the original club appears again by the next deadline.
    anchor = selected.get(first.gw - 3)
    if anchor is not None:
        for cap in caps:
            if anchor.stamp <= cap.stamp < first.stamp:
                if code not in cap.roster:
                    return "missing_player"
                if cap.roster[code][0] != club:
                    return "changed_club"
    return _window(row, code, club, first, boundary, selected, history)


def evidence(
    daily: Path, history: Path, *, as_of: datetime, bootstrap: bytes, codes: set[int]
) -> dict[str, Any]:
    """Pass the verified original bootstrap and its actual UTC knowledge time as as_of."""
    if as_of.utcoffset() is None:
        raise ValueError("cutoff needs timezone")
    cutoff = as_of.astimezone(UTC)
    if not datetime(2026, 7, 1, tzinfo=UTC) <= cutoff < datetime(2027, 7, 1, tzinfo=UTC):
        raise ValueError("expected 2026-27 season")
    if any(type(c) is not int or c <= 0 for c in codes):
        raise ValueError("expected positive permanent player codes")
    caps, selected = _captures(daily, cutoff)
    gw, current = _current(bootstrap, cutoff, caps[-1])
    known = load_history(history, as_of=cutoff, through_gw=gw - 1)
    players = {}
    for code in sorted(codes):
        row: Row = {
            "club_code": None,
            "starts": None,
            "start_flags": None,
            "minutes": None,
            "fixtures": None,
            "flag_gw": None,
            "boundary": None,
            "first_observed": None,
        }
        row["reason"] = _role(row, code, gw, current, cutoff, caps, selected, known)
        players[str(code)] = row
    return {
        "season": "2026-27",
        "players": players,
        "bootstrap_gw": gw,
        "bootstrap_known_at": cutoff.isoformat(),
        "bootstrap_sha256": hashlib.sha256(bootstrap).hexdigest(),
        "source_gap_seconds": (cutoff - caps[-1].stamp).total_seconds(),
        "continuity": (
            "Observed flags only. Matching news timestamps across the gap cannot establish "
            "medical continuity."
        ),
        "daily": [
            {
                "gw": c.gw,
                "captured_at": c.stamp.isoformat(),
                "deadline": c.deadline.isoformat(),
                "bootstrap_gzip_sha256": c.digest,
            }
            for c in caps
        ],
        "history": {
            str(g): {"captured_at": h.captured_at.isoformat(), "digest": h.digest}
            for g, h in known.items()
        },
    }
