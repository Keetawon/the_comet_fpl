"""Observe a frozen injury replay using later FPL flags and finalized player-fixtures only."""

from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

from scripts.v31_injury_coverage import Row, select_deadlines
from scripts.v31_recovery import _attach, band
from scripts.v31_recovery_history import load_history

from fpl.validate.v3_evidence_input import utc_instant
from fpl.validate.v3_fixture_availability import _LONDON


def _targets(report: Row) -> list[Row]:
    """Materialize all later legs using only the validated replay's original notice."""
    origin = report["gw_from"]
    fixtures = {game["fixture"]: game for game in report["fixtures"]}
    notices = {
        w["code"]: date.fromisoformat(w["audit"]["notice_date"])
        for w in report["weeks"]
        if w["gw"] == origin and report["injury_screen"].get(str(w["code"])) == "included"
    }
    targets = []
    for leg in report["legs"]:
        code, gw, fixture = leg["code"], leg["gw"], leg["fixture"]
        if code not in notices or gw <= origin:
            continue
        game = fixtures[fixture]
        kickoff = utc_instant(leg["audit"]["kickoff"])
        offset = (kickoff.astimezone(_LONDON).date() - notices[code]).days
        targets.append(
            {
                "code": code,
                "club": leg["team_code"],
                "fixture": fixture,
                "gw": gw,
                "origin_gw": origin,
                "home_code": game["home_code"],
                "away_code": game["away_code"],
                "kickoff": kickoff.isoformat(),
                "advisory_day": notices[code].isoformat(),
                "offset": offset,
                "band": band(offset),
                "target_observed_at": None,
                "status": None,
                "chance": None,
                "listed": None,
                "played": None,
                "started": None,
                "sub": None,
                "sixty": None,
                "minutes": None,
            }
        )
    return sorted(targets, key=lambda r: (r["gw"], r["kickoff"], r["fixture"], r["code"]))


def follow_up(report: Row, daily: Path, history: Path, *, as_of: datetime) -> Row:
    """Attach observations to new rows. The caller validates the replay digest and roster."""
    origin, last = report["gw_from"], report["gw_to"]
    source = utc_instant(report["as_of"])
    created = utc_instant(report["created_at"])
    deadline = utc_instant(report["deadline"])
    if (
        report["season"] != "2026-27"
        or as_of.utcoffset() is None
        or not source <= created < deadline
        or created > as_of
    ):
        raise ValueError("invalid replay season or time")
    rows = _targets(report)
    selected, archive = select_deadlines(daily, as_of=as_of)
    opening = selected.get(origin)
    if opening and opening.deadline != deadline:
        raise ValueError("opening deadline changed")
    later = {g: c for g, c in selected.items() if origin < g <= last}
    if any(c.stamp < deadline for c in later.values()):
        raise ValueError("target flag predates the opening deadline")
    if opening and opening.stamp >= source:
        later[origin] = opening
    known = load_history(history, as_of=as_of, through_gw=last)
    for row in rows:
        # A transfer after the forecast but before its own deadline also breaks the spell.
        if origin in later:
            entry = later[origin].roster.get(row["code"])
            if entry is None or entry[0] != row["club"]:
                row["reason"] = "missing_player" if entry is None else "changed_club"
                continue
        # Use the same checks as the descriptive cohort, without a workload benchmark.
        row["previous_minutes"] = None
        reason = _attach(row, selected, known) if selected else "outside_window"
        del row["previous_minutes"]
        row.pop("at_previous_minutes", None)
        if reason == "observed":
            row["played"] = row["minutes"] > 0
        if reason == "outside_window" and row["gw"] in known:
            reason = "missing_gw"
        row["reason"] = "pending" if reason in ("no_final_history", "outside_window") else reason
    return {
        "scope": "observations_only",
        "season": report["season"],
        "run_id": report["run_id"],
        "replay_created_at": created.isoformat(),
        "as_of": as_of.astimezone(UTC).isoformat(),
        "archive": archive,
        "daily": {
            str(g): {
                "stamp": c.stamp.isoformat(),
                "deadline": c.deadline.isoformat(),
                "bootstrap_gzip_sha256": c.digest,
            }
            for g, c in later.items()
        },
        "history": {
            str(g): {"stamp": h.captured_at.isoformat(), "digest": h.digest}
            for g, h in known.items()
            if g > origin
        },
        "counts": Counter(r["reason"] for r in rows),
        "rows": rows,
    }
