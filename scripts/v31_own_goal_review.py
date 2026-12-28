"""Export paired player impacts and separate historical assist counts, offline."""

import argparse
import ast
import hashlib
import json
import math
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from scripts.v31_forward_assists import report as forward_report
from scripts.v31_minutes_review import read_paired_report
from scripts.v31_own_goal_prior import _rows
from scripts.v31_own_goal_trial import VERSION
from scripts.v31_recovery_review import _table
from scripts.v31_return_trial import _digest

from fpl.jobs.v31_replay import Row, write_report
from fpl.validate.v3_evidence_input import unique_fields, utc_instant

TRIAL = "5410c5206555997f3578fcf6af8d61d0ed4c7a17177e5cf24224970bf009e16e"
ARMS = ("control", "credit", "full")


def read_result(path: Path) -> Row:
    r: Row = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    if r.get("trial_sha256") != TRIAL or _digest(r) != TRIAL:
        raise ValueError("trial digest mismatch")
    if r["version"] != VERSION or not utc_instant(r["as_of"]) <= utc_instant(
        r["created_at"]
    ) < utc_instant(r["deadline"]):
        raise ValueError("unexpected replay or deadline")
    return r


def historical(fixtures: bytes, players: bytes) -> Row:
    """Reconcile every credited assist before reading the archived positional share."""
    counts: Counter[int] = Counter()
    seen = set()
    for g in _rows(fixtures):
        if g["finished"] != "True" or g["id"] in seen:
            raise ValueError("incomplete or duplicate match")
        seen.add(g["id"])
        (stats,) = [x for x in ast.literal_eval(g["stats"]) if x["identifier"] == "assists"]
        for event in stats["h"] + stats["a"]:
            if type(event["value"]) is not int or event["value"] <= 0:
                raise ValueError("invalid assists")
            counts[event["element"]] += event["value"]
    total = counts.total()
    forward = 0
    xa = Decimal(0)
    forward_xa = Decimal(0)
    roster = set()
    for p in _rows(players):
        code = int(p["id"])
        a = int(p["assists"])
        if a != counts.pop(code, 0) or code in roster:
            raise ValueError("archived assists disagree with fixtures")
        roster.add(code)
        if p["element_type"] == "5" and not a:
            continue
        if p["element_type"] not in ("1", "2", "3", "4") or not p["expected_assists"]:
            raise ValueError("missing position or expected assists")
        v = Decimal(p["expected_assists"])
        if not v.is_finite() or v < 0:
            raise ValueError("invalid xA")
        xa += v
        if p["element_type"] == "4":
            forward += a
            forward_xa += v
    if counts or not total or not xa:
        raise ValueError("unmatched or missing assists")
    return {
        "assists": forward,
        "league_assists": total,
        "xa": float(forward_xa),
        "league_xa": float(xa),
    }


def seasons(r: Row, folder: Path, assist: Row) -> list[Row]:
    tables = []
    digest = hashlib.sha256()
    for season in sorted(r["prior"]["seasons"]):
        f, p = [
            (folder / season / name).read_bytes() for name in ("fixtures.csv", "players_raw.csv")
        ]
        for raw in (f, p):
            digest.update(hashlib.sha256(raw).digest())
        tables.append(
            {
                "season": season,
                "fixtures": r["prior"]["seasons"][season]["fixtures"],
                **historical(f, p),
            }
        )
    if digest.hexdigest() != r["prior"]["sha256"]:
        raise ValueError("historical source digest mismatch")
    tables.append(
        {
            "season": r["season"] + " GW1-15",
            "fixtures": 150,
            **{k: assist["summary"][k] for k in ("assists", "league_assists", "xa", "league_xa")},
        }
    )
    for row in tables:
        row.update(
            assist_share=row["assists"] / row["league_assists"],
            xa_share=row["xa"] / row["league_xa"],
        )
    return tables


def rankings(rows: list[Row]) -> None:
    for pos in {p["position"] for p in rows}:
        subset = [r for r in rows if r["position"] == pos]
        for k in ARMS:
            for rank, p in enumerate(sorted(subset, key=lambda p: (-p[k], p["code"])), 1):
                p[k + "_rank"] = rank


def tables(r: Row) -> tuple[list[Row], list[Row]]:
    by_gw: dict[int, list[Row]] = defaultdict(list)
    players: dict[int, list[Row]] = defaultdict(list)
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
            **{k: leg[k]["xp"] for k in ARMS},
            credit_delta=leg["credit"]["xp"] - leg["control"]["xp"],
            liability_delta=leg["full"]["xp"] - leg["credit"]["xp"],
            full_delta=leg["full"]["xp"] - leg["control"]["xp"],
            bonus_delta=leg["full"]["bonus_shift"],
            unbounded_delta=leg["full"]["unbounded_shift"],
            p_return=leg["control"]["p_return"],
            new_p_return=leg["p_return"],
            p_multi=leg["control"]["p_multi"],
            new_p_multi=leg["p_multi"],
            goals=leg["control"]["goals"],
            new_goals=leg["goals"],
            assists=leg["control"]["assists"],
            own_goals=leg["own_goals"],
        )
        by_gw[row["gw"]].append(row)
        players[row["code"]].append(row)
    fixtures = []
    for _, group in sorted(by_gw.items()):
        rankings(group)
        fixtures.extend(sorted(group, key=lambda p: (-p["control"], p["code"])))
    totals = []
    for group in players.values():
        if len(group) != len(by_gw) or {x["gw"] for x in group} != by_gw.keys():
            raise ValueError("expected one verified fixture per week")
        q = {k: group[0][k] for k in ("season", "code", "name", "team", "team_code", "position")}
        for k in (
            *ARMS,
            "minutes",
            "credit_delta",
            "liability_delta",
            "full_delta",
            "bonus_delta",
            "unbounded_delta",
            "goals",
            "new_goals",
            "assists",
            "own_goals",
        ):
            q[k] = math.fsum(x[k] for x in group)
        for k in ("p_return", "p_multi", "new_p_return", "new_p_multi"):
            q[k.replace("p_", "") + "_weeks"] = math.fsum(x[k] for x in group)
        totals.append(q)
    rankings(totals)
    return fixtures, sorted(totals, key=lambda x: (-x["control"], x["code"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trial", "archive", "history", "penalties", "output-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    extra = ("parent", "bi", "forecast", "latest", "database")
    for name in extra:
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    out = args.output_dir
    if out.exists():
        raise FileExistsError(out)
    r = read_result(args.trial)
    h = forward_report(args.history, args.penalties)
    comparisons = seasons(r, args.archive, h)
    legs, players = tables(r)
    observed: Row = {"status": "outcomes_not_supplied", "weeks": sorted({x["gw"] for x in legs})}
    if any(getattr(args, k) for k in extra):
        if not all(getattr(args, k) for k in extra):
            parser.error("supply all five follow-up inputs")
        from scripts.v31_own_goal_followup import score

        pool = read_paired_report(args.parent)
        if pool["run_id"] != r["parent_run_id"]:
            raise ValueError("unexpected parent for follow-up")
        observed = score(r, pool, args.bi, args.forecast, args.latest, args.database)
    out.mkdir(exist_ok=False, parents=True)
    for key, rows in (
        ("players", players),
        ("fixtures", legs),
        ("forward-assists", h["cases"]),
        ("forwards", h["by_player"]),
        ("seasons", comparisons),
    ):
        _table(out / (key + ".csv"), rows)
    write_report(out / "assists.json", h)
    write_report(out / "observations.json", {"trial_sha256": TRIAL, "review": observed})
    print(len(legs), "player-fixtures,", len(players), "players,", len(h["cases"]), "assist rows")


if __name__ == "__main__":
    main()
