"""Read a sealed V3.1 return trial. Keep conditional projections and observations separate."""

import argparse
import json
import math
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

from scripts.v31_recovery_review import _table
from scripts.v31_return_followup import follow_up
from scripts.v31_return_trial import read_trial

from fpl.jobs.v31_replay import Row, write_report
from fpl.validate.v3_evidence_input import utc_instant
from fpl.validate.v3_fixture_availability import _LONDON

_METRICS = {
    "minutes": "minutes",
    "p_start": "starts",
    "p_sub": "subs",
    "p_play": "appearances",
    "p60": "games_60_plus",
    "xp": "xp",
}
_ARMS = ("original", "after", "inclusive", "role")


def tables(trial: Row) -> tuple[list[Row], list[Row]]:
    """Return per-leg conditional estimates and later conditional-scenario totals."""
    profiles = trial["preinjury"]["players"]
    weeks = {(w["gw"], w["code"]): w for w in trial["weeks"]}
    expected = {
        (f, c)
        for (g, c), w in weeks.items()
        if g > trial["gw_from"] and str(c) in profiles
        for f in w["fixtures"]
    }
    changes: dict[str, list[list[int]]] = {"on_date": [], "role": []}
    sums: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    by_code: dict[int, Row] = {}
    fixtures = []
    for leg in trial["legs"]:
        c, g, f = leg["code"], leg["gw"], leg["fixture"]
        if str(c) not in profiles or g <= trial["gw_from"]:
            continue
        if (f, c) not in expected or (g, c) not in weeks or f not in weeks[g, c]["fixtures"]:
            raise ValueError("unexpected trial fixture")
        expected.remove((f, c))
        p = profiles[str(c)]
        week = weeks[g, c]
        audit = leg["audit"]
        day = utc_instant(audit["kickoff"]).astimezone(_LONDON).date()
        listed = date.fromisoformat(week["audit"]["notice_date"])
        offset = (day - listed).days
        if (
            day.isoformat() != audit["league_date"]
            or leg["team_code"] != p["club_code"]
            or audit["date_relation"]
            != ("before" if offset < 0 else "on" if offset == 0 else "after")
        ):
            raise ValueError("trial notice or identity changed")
        if offset == 0:
            changes["on_date"].append([f, c])
        if offset >= 0 and p["reason"] == "supported":
            changes["role"].append([f, c])
        identity = {
            "player": week["name"],
            "code": c,
            "club": trial["teams"][str(leg["team_code"])],
            "position": week["position"],
            "advisory_day": listed.isoformat(),
            "role_evidence": p["reason"],
            "prior_starts": p["starts"],
            "prior_minutes": " / ".join(map(str, p["minutes"]))
            if p["minutes"] is not None
            else None,
        }
        if by_code.setdefault(c, identity) != identity:
            raise ValueError("trial changed a player or advisory date")
        row = {
            **identity,
            "gw": g,
            "fixture": f,
            "venue": "H" if leg["home"] else "A",
            "opponent": trial["teams"][str(audit["opponent_code"])],
            "uk_date": day.isoformat(),
            "offset_days": offset,
        }
        for name in _ARMS:
            arm = leg["variants"][name]
            active = name != "original" and (offset > 0 or (offset == 0 and name != "after"))
            values = arm["conditional"]
            if (
                arm["availability"] != float(active)
                or (values is not None) != active
                or arm["counts"]["available_trials"] != (trial["draws"] if active else 0)
            ):
                raise ValueError("trial conditional support mismatch")
            row[name + "_trials"] = arm["counts"]["available_trials"]
            for metric, total in _METRICS.items():
                measured = values[metric] if active else None
                if arm["decision"][metric] != (measured if active else 0):
                    raise ValueError("trial decision does not match activation")
                row[name + "_" + metric] = measured
                sums[c][name + "_" + total].append(arm["decision"][metric])
        fixtures.append(row)
    if expected or any(sorted(changes[k]) != trial["interventions"][k] for k in changes):
        raise ValueError("incomplete trial or role changes")
    players = [
        {**by_code[c], **{k: math.fsum(v) for k, v in values.items()}} for c, values in sums.items()
    ]
    return (
        sorted(fixtures, key=lambda r: (r["gw"], r["uk_date"], r["player"], r["fixture"])),
        sorted(players, key=lambda r: r["player"]),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("trial", "daily", "history", "output-dir"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    out = args.output_dir
    if out.exists():
        raise FileExistsError(out)
    trial = read_trial(args.trial)
    legs, players = tables(trial)
    observations = follow_up(trial, args.daily, args.history, as_of=datetime.now(UTC))
    observations["trial_sha256"] = trial["trial_sha256"]
    if {(r["fixture"], r["code"]) for r in observations["rows"]} != {
        (r["fixture"], r["code"]) for r in legs
    }:
        raise ValueError("trial and observation cohorts differ")
    out.mkdir(parents=True, exist_ok=False)
    _table(out / "fixtures.csv", legs)
    _table(out / "players.csv", players)
    _table(out / "follow-up.csv", observations["rows"])
    write_report(out / "observations.json", observations)
    print(len(legs), "fixtures", len(players), "players", json.dumps(observations["counts"]))


if __name__ == "__main__":
    main()
