"""Reconcile historical scoring credits separately from the sealed future simulation."""

import argparse
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

from scripts.v31_attack_history import audit
from scripts.v31_attack_trial import PARENT, VERSION
from scripts.v31_minutes_review import POOL, read_paired_report
from scripts.v31_recovery_review import _table
from scripts.v31_return_trial import _digest

from fpl.artifacts.v3_score_evidence import ScoreEvidence
from fpl.config import config_dir
from fpl.jobs.v31_replay import Row, write_report
from fpl.models.v3_production_adapter import load_v3_engine_config
from fpl.validate.v3_evidence_input import unique_fields, utc_instant
from fpl.validate.v3_penalty_audit import audit_penalties

RUN = "f1bef2f34196f14f83f7d701b1fa6b8a87893e2204c1db1b4222602c18fb5e9d"


def read_trial(path: Path) -> Row:
    r: Row = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    if r.get("trial_sha256") != _digest(r):
        raise ValueError("attack trial digest mismatch")
    body = {k: v for k, v in r.items() if k not in ("created_at", "run_id", "trial_sha256")}
    raw = json.dumps(body, allow_nan=False, sort_keys=True).encode()
    if (
        hashlib.sha256(raw).hexdigest() != RUN
        or r["run_id"] != RUN
        or r["version"] != VERSION
        or r["parent_run_id"] != PARENT
        or not utc_instant(r["as_of"]) <= utc_instant(r["created_at"]) < utc_instant(r["deadline"])
    ):
        raise ValueError("unexpected GW16 replay")
    return r


def reconcile(sides: list[Row], games: list[Row], other: float, penalty: float) -> list[Row]:
    """Hold observed scores and penalty totals fixed. Do not identify penalty takers."""
    index = {}
    for g in games:
        if g["finished"] is not True or sorted(s["side"] for s in g["sides"]) != ["away", "home"]:
            raise ValueError("incomplete final penalty evidence")
        for s in g["sides"]:
            key = g["fixture"], s["side"] == "home"
            if key in index:
                raise ValueError("repeated penalty side")
            index[key] = g, s
    result = []
    for row in sides:
        home = row["home"]
        key = row["fixture"], home
        if key not in index:
            raise ValueError("missing scoreline")
        g, s = index.pop(key)
        p = s["baseline_goals"]
        if (
            s["team_code"] != row["team_code"]
            or g["gw"] != row["gw"]
            or g["home_code" if home else "away_code"] != row["team_code"]
            or g["away_code" if home else "home_code"] != row["opponent_code"]
            or g["team_h_score" if home else "team_a_score"] != row["team_goals"]
            or utc_instant(g["kickoff_time"]) != utc_instant(row["kickoff_time"])
            or type(p) is not int
            or not 0 <= p <= row["player_goals"]
        ):
            raise ValueError("penalty evidence differs from final match")
        result.append(
            {
                **row,
                "penalty_goals": p,
                "assist_budget": (row["team_goals"] - p) * other + p * penalty,
            }
        )
    if index:
        raise ValueError("extra penalty evidence")
    return result


def player_tables(r: Row) -> tuple[list[Row], list[Row]]:
    teams = r["teams"]
    by_player: dict[int, list[Row]] = defaultdict(list)
    legs = []
    for x in r["legs"]:
        leg = {
            k: x[k]
            for k in (
                "code",
                "name",
                "position",
                "team_code",
                "gw",
                "fixture",
                "home",
                "opponent_code",
                "availability",
                "minutes",
                "xp",
            )
        }
        leg.update(
            season=r["season"],
            team=teams[str(x["team_code"])],
            opponent=teams[str(x["opponent_code"])],
            **x["decision"],
        )
        legs.append(leg)
        by_player[leg["code"]].append(leg)
    players = []
    for group in by_player.values():
        if (
            sorted(x["gw"] for x in group) != list(range(r["gw_from"], r["gw_to"] + 1))
            or len({(x["position"], x["team_code"]) for x in group}) != 1
        ):
            raise ValueError("expected one player leg per GW on this schedule")
        row = {k: group[0][k] for k in ("season", "code", "name", "team_code", "team", "position")}
        for k in ("minutes", "xp", "goals", "penalty_goals", "assists", "attack_points"):
            row[k] = math.fsum(x[k] for x in group)
        row.update(
            return_weeks=math.fsum(x["p_return"] for x in group),
            multi_weeks=math.fsum(x["p_multi"] for x in group),
        )
        players.append(row)
    return sorted(legs, key=lambda x: (x["gw"], -x["p_return"], x["code"])), sorted(
        players, key=lambda x: (-x["xp"], x["code"])
    )


def summarize(history: Row, games: Row, r: Row) -> tuple[Row, list[Row]]:
    if history["season"] != r["season"] or any(
        games[k] != r[k] for k in ("season", "as_of", "forecast_sha256", "database_sha256")
    ):
        raise ValueError("mismatched forecast or historical sources")
    config_sha256 = r["config_sha256"]
    if not isinstance(config_sha256, str):
        raise ValueError("missing V3 engine config SHA-256")
    config, _ = load_v3_engine_config(config_dir(), expected_sha256=config_sha256)
    params = config.player_hyperparameters
    sides = reconcile(
        history["sides"],
        games["fixtures"],
        params.open_play_assist_prob,
        params.pen_assist_prob,
    )
    budgets = {}
    for name, venue in (("home", True), ("away", False), ("all", None)):
        group = [x for x in sides if venue is None or x["home"] == venue]
        budgets[name] = {
            k: sum(x[k] for x in group)
            for k in (
                "team_goals",
                "opponent_own_goals",
                "player_goals",
                "penalty_goals",
                "assists",
            )
        }
        budgets[name]["assist_budget"] = math.fsum(x["assist_budget"] for x in group)
    positions = {}
    for position, obs in history["by_position"].items():
        pos = "GK" if position == "GKP" else position
        cohort = [x for x in r["legs"] if x["position"] == pos]
        if not cohort:
            raise ValueError("missing replay position")
        positions[pos] = {
            "observed": obs,
            "draw_totals": {
                k: sum(x["counts"][k] for x in cohort)
                for k in (
                    "goals",
                    "assists",
                    "penalty_goals",
                    "penalty_assists",
                    "one_plus",
                    "two_plus",
                )
            },
            "expected_minutes": math.fsum(x["minutes"] for x in cohort),
        }
    totals = {
        k: sum(x[k] for x in r["sides"])
        for k in (
            "team_goals",
            "uncovered",
            "player_goals",
            "penalty_goals",
            "assists",
            "penalty_assists",
        )
    }
    for k in ("player_goals", "assists", "penalty_goals", "penalty_assists"):
        if (
            sum(x["draw_totals"]["goals" if k == "player_goals" else k] for x in positions.values())
            != totals[k]
        ):
            raise ValueError("position credit coverage mismatch")
    summary = {
        k: r[k]
        for k in (
            "season",
            "trial_sha256",
            "run_id",
            "created_at",
            "as_of",
            "deadline",
            "forecast_sha256",
            "database_sha256",
            "config_sha256",
            "draws",
        )
    }
    summary.update(
        history={k: v for k, v in history.items() if k not in ("by_position", "sides")},
        positions=positions,
        draw_totals=totals,
        observed_scorelines=budgets,
        penalty_source=games["summary"],
        more_assists_than_scorers=sum(x["assists"] > x["player_goals"] for x in sides),
        assisted_own_goal_only=[
            x["fixture"] for x in sides if x["player_goals"] == 0 and x["assists"] > 0
        ],
        interpretation="Separate periods. No forecast errors or estimated accuracy improvement.",
    )
    return summary, sides


def matchups(parent: Row, legs: list[Row]) -> list[Row]:
    """Use each replay grid once. Keep individual and team events separate."""
    groups: dict[tuple[int, int], list[Row]] = defaultdict(list)
    for leg in legs:
        groups[leg["fixture"], leg["team_code"]].append(leg)
    rows = []
    for game in parent["fixtures"]:
        grid = ScoreEvidence.model_validate(game["variants"][POOL]["score_evidence"])
        for home in (True, False):
            club, opp = (
                (grid.home_code, grid.away_code) if home else (grid.away_code, grid.home_code)
            )
            group = groups.pop((game["fixture"], club), [])
            if (
                not group
                or grid.fixture != game["fixture"]
                or any(
                    r["home"] is not home
                    or r["opponent_code"] != opp
                    or r["gw"] != grid.gw
                    or r["season"] != grid.season
                    for r in group
                )
            ):
                raise ValueError("score grid and player side differ")
            first = min(group, key=lambda x: (-x["p_return"], x["code"]))
            matrix = grid.joint_grid if home else tuple(zip(*grid.joint_grid, strict=True))
            win = grid.p_home_win if home else grid.p_away_win
            row = {
                k: first[k]
                for k in (
                    "season",
                    "gw",
                    "fixture",
                    "home",
                    "team_code",
                    "team",
                    "opponent_code",
                    "opponent",
                )
            }
            row.update(
                p_win=win,
                p_draw=grid.p_draw,
                p_avoid_defeat=win + grid.p_draw,
                p_score=math.fsum(map(math.fsum, matrix[1:])),
                p_score_three=math.fsum(map(math.fsum, matrix[3:])),
                p_cs=math.fsum(x[0] for x in matrix),
                player=first["name"],
                code=first["code"],
                p_return=first["p_return"],
                p_multi=first["p_multi"],
            )
            rows.append(row)
    if groups:
        raise ValueError("missing team side")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("trial", "parent", "forecast", "database", "history", "output-dir"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    out = args.output_dir
    if out.exists():
        raise FileExistsError(out)
    r = read_trial(args.trial)
    parent = read_paired_report(args.parent)
    if parent["run_id"] != r["parent_run_id"]:
        raise ValueError("unexpected forward pool")
    history = audit(args.history)
    games = audit_penalties(args.forecast.read_bytes(), args.database)
    summary, sides = summarize(history, games, r)
    legs, players = player_tables(r)
    games_by_side = matchups(parent, legs)
    out.mkdir(parents=True, exist_ok=False)
    _table(out / "matchups.csv", games_by_side)
    _table(out / "history.csv", sides)
    _table(out / "draw-totals.csv", r["sides"])
    _table(out / "fixtures.csv", legs)
    _table(out / "players.csv", players)
    write_report(out / "summary.json", summary)
    print(len(sides), "past team sides,", len(legs), "future legs,", len(players), "players")


if __name__ == "__main__":
    main()
