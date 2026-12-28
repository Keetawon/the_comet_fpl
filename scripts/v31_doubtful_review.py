"""Export conditional lineup changes and separate historical and prospective observations."""

import argparse
import math
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

from scripts.v31_doubtful_trial import METHODS, read_result
from scripts.v31_recovery_path import study
from scripts.v31_recovery_review import _table
from scripts.v31_return_followup import follow_up

from fpl.jobs.v31_replay import Row, write_report

_METRICS = {
    "minutes": "minutes",
    "xp": "xp",
    "p_start": "starts",
    "p_sub": "subs",
    "p_play": "appearances",
    "p60": "games_60_plus",
}
_ARMS = ("inclusive", *METHODS, "role")


def tables(trial: Row) -> tuple[list[Row], list[Row]]:
    players = trial["evidence"]["players"]
    weeks = {(w["gw"], w["code"]): w for w in trial["weeks"]}
    expected = {
        (g, f, c)
        for (g, c), w in weeks.items()
        if g > trial["gw_from"] and str(c) in players
        for f in w["fixtures"]
    }
    linked = []
    fixtures = []
    sums: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    persons: dict[int, Row] = {}
    for leg in trial["legs"]:
        g, f, c = leg["gw"], leg["fixture"], leg["code"]
        if str(c) not in players or g <= trial["gw_from"]:
            continue
        if (g, f, c) not in expected:
            raise ValueError("unexpected trial fixture")
        expected.remove((g, f, c))
        p = players[str(c)]
        if p["club_code"] != leg["team_code"]:
            raise ValueError("trial club mismatch")
        week = weeks[g, c]
        day = week["audit"]["notice_date"]
        match = leg["audit"]["league_date"]
        active = date.fromisoformat(match) >= date.fromisoformat(day)
        if active and p["reason"] == "linked":
            linked.append([f, c])
        identity = {
            "player": week["name"],
            "code": c,
            "club": trial["teams"][str(leg["team_code"])],
            "advisory_day": day,
            "evidence": p["reason"],
            "doubtful_fixtures": "|".join(map(str, p["fixtures"])),
        }
        if persons.setdefault(c, identity) != identity:
            raise ValueError("trial identity changed")
        row = {
            **identity,
            "gw": g,
            "fixture": f,
            "date": match,
            "venue": "H" if leg["home"] else "A",
            "opponent": trial["teams"][str(leg["audit"]["opponent_code"])],
            "if_available_trials": trial["draws"] if active else 0,
        }
        for label in _ARMS:
            arm = leg["variants"][label]
            cond = arm["conditional"]
            if (
                arm["availability"] != float(active)
                or active != (cond is not None)
                or arm["counts"]["available_trials"] != row["if_available_trials"]
            ):
                raise ValueError("trial availability mismatch")
            for metric, total in _METRICS.items():
                value = cond[metric] if active else None
                row[label + "_" + metric] = value
                if arm["decision"][metric] != (value if active else 0):
                    raise ValueError("trial totals mismatch")
                sums[c][label + "_" + total].append(arm["decision"][metric])
        fixtures.append(row)
    if expected or sorted(linked) != trial["linked_legs"]:
        raise ValueError("incomplete trial interventions")
    totals = [
        {**persons[c], **{k: math.fsum(v) for k, v in fields.items()}} for c, fields in sums.items()
    ]
    return (
        sorted(fixtures, key=lambda r: (r["gw"], r["date"], r["fixture"], r["code"])),
        sorted(totals, key=lambda r: r["player"]),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("trial", "daily", "history", "output-dir"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    out = args.output_dir
    if out.exists():
        raise FileExistsError(out)
    trial = read_result(args.trial)
    legs, players = tables(trial)
    observations = follow_up(trial, args.daily, args.history, as_of=datetime.now(UTC))
    observations["trial_sha256"] = trial["trial_sha256"]
    if {(r["fixture"], r["code"]) for r in observations["rows"]} != {
        (r["fixture"], r["code"]) for r in legs
    }:
        raise ValueError("trial and observation cohorts differ")
    summary, paths = study(args.daily, args.history)
    out.mkdir(parents=True, exist_ok=False)
    _table(out / "fixtures.csv", legs)
    _table(out / "players.csv", players)
    _table(out / "follow-up.csv", observations["rows"])
    write_report(out / "observations.json", observations)
    write_report(out / "duration.json", summary)
    _table(out / "paths.csv", paths)
    write_report(out / "evidence.json", trial["evidence"])
    print(
        len(legs),
        "fixtures",
        len(players),
        "players",
        len(paths),
        "historical paths",
        observations["counts"],
    )


if __name__ == "__main__":
    main()
