"""Summarize the frozen paired assist run and optionally score later final outcomes."""

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from scripts.v31_assist_followup import score, score_weeks
from scripts.v31_assist_shadow import ARMS
from scripts.v31_assist_trial import VERSION
from scripts.v31_minutes_review import read_paired_report
from scripts.v31_recovery_review import _table
from scripts.v31_return_trial import _digest

from fpl.jobs.v31_replay import Row, write_report
from fpl.validate.v3_evidence_input import unique_fields, utc_instant

TRIAL = "2def2fee3df6ff17a13f39cbf7195718a9ad982f9dd8f2724ff617def1ff94a5"
ALL = ("control", *ARMS)


def read_result(path: Path) -> Row:
    r: Row = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    if r.get("trial_sha256") != TRIAL or _digest(r) != TRIAL:
        raise ValueError("unexpected assist trial digest")
    if r["version"] != VERSION or not utc_instant(r["as_of"]) <= utc_instant(
        r["created_at"]
    ) < utc_instant(r["deadline"]):
        raise ValueError("unexpected replay or missed deadline")
    return r


def _rank(rows: list[Row]) -> None:
    for pos in {q["position"] for q in rows}:
        cohort = [q for q in rows if q["position"] == pos]
        for arm in ALL:
            for i, x in enumerate(sorted(cohort, key=lambda q: (-q[arm + "_xp"], q["code"])), 1):
                x[arm + "_rank"] = i


def tables(r: Row) -> tuple[list[Row], list[Row], Row]:
    """Reconcile raw joint counts before displaying availability-adjusted decisions."""
    n = r["settings"]["replicates"]
    by_player: dict[int, list[Row]] = defaultdict(list)
    weeks: dict[int, list[Row]] = defaultdict(list)
    raw: dict[str, Counter[str]] = defaultdict(Counter)
    teams: Counter[tuple[int, int, str]] = Counter()
    for leg in r["legs"]:
        row = {
            k: leg[k]
            for k in (
                "code",
                "name",
                "team_code",
                "position",
                "gw",
                "fixture",
                "home",
                "availability",
                "minutes",
            )
        }
        row.update(
            season=r["season"],
            team=r["teams"][str(leg["team_code"])],
            opponent=r["teams"][str(leg["opponent_code"])],
        )
        for label in ALL:
            p = leg[label]
            for key in ("xp", "assists", "p_assist", "p_return", "p_multi"):
                row[label + "_" + key] = p[key]
            if label != "control":
                row[label + "_delta"] = p["xp"] - leg["control"]["xp"]
            shift = p.get("assist_count_shift", 0)
            raw[leg["position"]][label] += leg["control"]["assist_count"] * n + shift
            teams[leg["fixture"], leg["team_code"], label] += shift
        weeks[leg["gw"]].append(row)
        by_player[leg["code"]].append(row)
    count = r["events"]["assists"] * n
    if any(teams.values()) or any(sum(x[k] for x in raw.values()) != count for k in ALL):
        raise ValueError("assist allocation failed conservation")
    shares = {pos: {k: x[k] / count for k in ALL} for pos, x in raw.items()}
    totals = []
    for group in by_player.values():
        if sorted(t["gw"] for t in group) != list(range(r["gw_from"], r["gw_to"] + 1)):
            raise ValueError("one fixture required for each player-week")
        q = {k: group[0][k] for k in ("season", "code", "name", "team", "team_code", "position")}
        q["minutes"] = math.fsum(t["minutes"] for t in group)
        for label in ALL:
            for field in ("xp", "assists", "p_assist", "p_return", "p_multi"):
                name = field[2:] + "_weeks" if field.startswith("p_") else field
                q[label + "_" + name] = math.fsum(t[label + "_" + field] for t in group)
            if label != "control":
                q[label + "_delta"] = q[label + "_xp"] - q["control_xp"]
        totals.append(q)
    _rank(totals)
    legs = []
    for _, week in sorted(weeks.items()):
        _rank(week)
        legs.extend(sorted(week, key=lambda p: (-p["control_xp"], p["code"])))
    return legs, sorted(totals, key=lambda p: (-p["control_xp"], p["code"])), shares


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trial", "parent", "output-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    inputs = ("bi", "forecast", "latest", "database")
    for name in inputs:
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    out = args.output_dir
    if out.exists():
        raise FileExistsError(out)
    r = read_result(args.trial)
    pool = read_paired_report(args.parent)
    legs, players, shares = tables(r)
    if any(getattr(args, k) for k in inputs):
        if not all(getattr(args, k) for k in inputs):
            parser.error("supply all four follow-up inputs")
        observed = score(r, pool, args.bi, args.forecast, args.latest, args.database)
    else:
        observed = {"weeks": score_weeks(r, pool, set(), {}), "trial_sha256": TRIAL}
    summary = {
        k: r[k]
        for k in (
            "trial_sha256",
            "run_id",
            "created_at",
            "as_of",
            "deadline",
            "factors",
            "prior",
            "transfers",
            "events",
            "settings",
        )
    }
    summary.update(assist_shares=shares)
    out.mkdir(exist_ok=False, parents=True)
    _table(out / "fixtures.csv", legs)
    _table(out / "players.csv", players)
    write_report(out / "observations.json", observed)
    write_report(out / "summary.json", summary)
    print(len(legs), "player-fixtures,", len(players), "players", shares)


if __name__ == "__main__":
    main()
