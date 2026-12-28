"""Review V3.1 minutes on matching finalized player-fixtures, for local diagnostics only."""

import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import fmean
from typing import Any

import polars as pl

from fpl.jobs.v31_replay import write_report
from fpl.publish import dashboard_json as dashboard
from fpl.publish.v31_deadline_inputs import SEASON, _events, _Export, _original, _read_snapshots
from fpl.publish.v31_player_decisions import _match
from fpl.validate.v3_evidence_input import unique_fields, utc_instant

type Row = dict[str, Any]
type Key = tuple[int, int]  # fixture, permanent player code
BASE, XI = "paired_v3", "bench_single_lineup"
POOL = "pool_lineup"
POOL_VERSION = "comet_v3.1_forward_pool_1"


def _number(value: object, maximum: float) -> bool:
    return (type(value) is int or type(value) is float) and 0 <= value <= maximum


def _pair(leg: Row, draws: int, *, pooled: bool = False) -> None:
    base = leg["variants"][BASE]
    methods = (BASE, XI, POOL) if pooled else (BASE, XI)
    if any(k not in leg["variants"] for k in methods):
        raise ValueError("missing paired lineup or pool control")
    for method in methods:
        arm = leg["variants"][method]
        counts = arm["counts"]
        n = counts["available_trials"]
        p = arm["availability"]
        if (
            arm["source"] != "original_bootstrap"
            or not _number(p, 1)
            or p != base["availability"]
            or n != base["counts"]["available_trials"]
            or counts["draws"] != draws
            or type(n) is not int
            or not 0 <= n <= draws
            or (n == 0) != (p == 0)
            or (p == 1 and n != draws)
        ):
            raise ValueError("unpaired availability")
        totals = {
            "p_start": counts["starts"],
            "p_sub": counts["sub_appearances"],
            "p60": counts["sixty_plus"],
            "minutes": counts["total_minutes"],
        }
        totals["p_play"] = totals["p_start"] + totals["p_sub"]
        short = totals["p_play"] - totals["p60"]
        if (
            not 0 <= totals["p60"] <= totals["p_play"] <= n
            or not short + 60 * totals["p60"]
            <= totals["minutes"]
            <= 59 * short + 90 * totals["p60"]
        ):
            raise ValueError("invalid minute counts")
        for field, count in totals.items():
            value = arm["decision"][field]
            if (
                type(count) is not int
                or count < 0
                or not _number(value, 90 if field == "minutes" else 1)
                or not math.isclose(value, p * count / n if n else 0, abs_tol=1e-12, rel_tol=0)
            ):
                raise ValueError("minute prediction disagrees with recorded counts")


def read_paired_report(path: Path) -> Row:
    """Check the recorded replay digest, original controls and scheduled player-fixtures."""
    r: Row = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
    body = {k: v for k, v in r.items() if k not in ("run_id", "created_at")}
    raw = json.dumps(body, sort_keys=True, allow_nan=False).encode()
    if hashlib.sha256(raw).hexdigest() != r["run_id"]:
        raise ValueError("replay digest mismatch")
    pooled = r["version"] == POOL_VERSION
    if pooled and (
        r["lineup_controls"].get(POOL) != BASE or r.get("forward_controls", {}).get(POOL) != XI
    ):
        raise ValueError("unpaired forward pool controls")
    if (
        r["version"]
        not in ("comet_v3.1_single_forward_1", "comet_v3.1_injury_returns_1", POOL_VERSION)
        or r["season"] != SEASON
        or r["status"] != "engineering_replay_only"
        or r["lineup_controls"].get(XI) != BASE
        or type(r["draws"]) is not int
        or r["draws"] < 1
        or not utc_instant(r["as_of"]) <= utc_instant(r["created_at"]) <= utc_instant(r["deadline"])
    ):
        raise ValueError("expected an on-time V3.1 paired engineering report")
    games = {f["fixture"]: f for f in r["fixtures"]}
    weeks = {(w["gw"], w["code"]): w for w in r["weeks"]}
    if not games or not weeks or len(games) != len(r["fixtures"]) or len(weeks) != len(r["weeks"]):
        raise ValueError("empty or duplicate replay population")
    roster = {code for _, code in weeks}
    horizon = {gw for gw, _ in weeks}
    if (
        min(horizon) != r["gw_from"]
        or max(horizon) != r["gw_to"]
        or len(horizon) != r["gw_to"] - r["gw_from"] + 1
        or len(weeks) != len(roster) * len(horizon)
    ):
        raise ValueError("inconsistent weekly replay population")
    expected = {}
    for (gw, code), w in weeks.items():
        club = w["team_code"]
        schedule = {
            f: g["home_code"] == club
            for f, g in games.items()
            if g["gw"] == gw and club in (g["home_code"], g["away_code"])
        }
        if sorted(schedule) != sorted(w["fixtures"]):
            raise ValueError("weekly fixture population mismatch")
        expected.update({(f, code): (gw, club, home) for f, home in schedule.items()})
    for leg in r["legs"]:
        key = leg["fixture"], leg["code"]
        identity = leg["gw"], leg["team_code"], leg["home"]
        if type(leg["home"]) is not bool or expected.pop(key, None) != identity:
            raise ValueError("duplicate or inconsistent paired fixture")
        _pair(leg, r["draws"], pooled=pooled)
    if expected or {leg["fixture"] for leg in r["legs"]} != games.keys():
        raise ValueError("incomplete replay population")
    return r


def _outcomes(
    r: Row, bi: Path, forecast: Path, latest: Path, database: Path
) -> tuple[Row, set[int], dict[Key, Row]]:
    export = _Export(bi, dashboard._read_source_manifest(bi))
    stamp = utc_instant(export.source["created_at"])
    runs = dashboard._unique_rows(export.season("dim_forecast_run"), ("run_id",), subject="runs")
    registered = {v["run_id"]: v for v in runs}
    rid, a = _original(forecast, registered)
    run = registered[rid]
    _match(
        run,
        artifact_sha256=r["forecast_sha256"],
        as_of=utc_instant(r["as_of"]),
        gw_from=r["gw_from"],
        gw_to=r["gw_to"],
        monte_carlo_draws=r["draws"],
    )
    if not run["as_of"] <= run["created_at"] <= utc_instant(r["deadline"]) < stamp:
        raise ValueError("invalid forecast or export registration time")

    games = {f["fixture"]: f for f in r["fixtures"]}
    refs = {(p.fixture, p.code): p for p in a.player_fixture_rows}
    weights = {(p.gw, p.code): p.availability_multiplier for p in a.rows}
    if refs.keys() != {(leg["fixture"], leg["code"]) for leg in r["legs"]} or (
        weights.keys() != {(w["gw"], w["code"]) for w in r["weeks"]}
    ):
        raise ValueError("replay population disagrees with original")
    for leg in r["legs"]:
        p = refs[leg["fixture"], leg["code"]]
        _match(leg, gw=p.gw, team_code=p.team_code, home=p.was_home)
        _match(leg["variants"][BASE], availability=weights[p.gw, p.code])

    def rows(name: str, *keys: str) -> list[Row]:
        df = export.season(name).filter(pl.col("gw").is_between(r["gw_from"], r["gw_to"]))
        return dashboard._unique_rows(df, keys, subject=name)

    calendar = {g["fixture"]: g for g in rows("dim_fixture", "fixture")}
    if calendar.keys() != games.keys() or {s.fixture for s in a.team_fixture_rows} != games.keys():
        raise ValueError("fixture schedule changed")
    for f, g in games.items():
        _match(
            calendar[f], gw=g["gw"], home_team_code=g["home_code"], away_team_code=g["away_code"]
        )
    for s in a.team_fixture_rows:
        g = calendar[s.fixture]
        side, other = ("home", "away") if s.was_home else ("away", "home")
        _match(
            g,
            gw=s.gw,
            kickoff_time=s.kickoff_time,
            **{
                f"{side}_team_code": s.team_code,
                f"{side}_team_id": s.team_id,
                f"{other}_team_id": s.opponent_team_id,
            },
        )
    # BI lacks FPL's data_checked flag. Read a later registered capture and apply
    # the same two-source finality checks as the deadline monitor.
    aid, anchor = _original(latest, registered)
    clock = anchor.manifest.live_inputs.bootstrap_known_at
    if (
        not utc_instant(r["deadline"])
        < clock
        <= anchor.manifest.as_of
        <= registered[aid]["created_at"]
        <= stamp
    ):
        raise ValueError("invalid later snapshot time")
    teams = export.season("dim_team_season")
    clubs = dict(teams.select("team_id", "team_code").iter_rows())
    if len(clubs) != teams.height or len(set(clubs.values())) != len(clubs):
        raise ValueError("ambiguous clubs")
    snapshots = _read_snapshots(database, {rid: a, aid: anchor}, aid, clubs)
    events = _events(export, snapshots[aid], clubs, clock)
    if any(
        s.events[r["gw_from"]].deadline_time != utc_instant(r["deadline"])
        for s in snapshots.values()
    ):
        raise ValueError("deadline changed")
    complete = {gw for gw, event in events.items() if event.complete}

    ledger = {
        (v["fixture"], v["code"]): v
        for v in rows("fact_finalized_player_fixture_outcome", "fixture", "code")
    }
    if any((v["gw"], v["code"]) in weights for key, v in ledger.items() if key not in refs):
        raise ValueError("finalized fixture population changed for a forecast player")
    actual = {}
    for v in rows("fact_player_fixture_actual", "fixture", "code"):
        key = v["fixture"], v["code"]
        if key not in refs or key not in ledger:
            continue
        p = refs[key]
        entry = ledger[key]
        _match(
            v,
            gw=p.gw,
            team_id=p.team_id,
            team_code=p.team_code,
            was_home=p.was_home,
            opponent_team_id=p.opponent_team_id,
            kickoff_time=p.kickoff_time,
        )
        _match(
            entry,
            gw=p.gw,
            points_under_rules_2026_27=v["points_under_rules_2026_27"],
            total_points_as_recorded=v["total_points_as_recorded"],
        )
        if not utc_instant(r["deadline"]) < p.kickoff_time < entry["attached_at"] <= stamp:
            raise ValueError("invalid outcome attachment time")
        m, s = v["minutes"], v["starts"]
        if (
            type(m) is not int
            or not 0 <= m <= 90
            or (s is not None and (type(s) is not int or s not in (0, 1)))
        ):
            raise ValueError("invalid minute observation")
        actual[key] = v
    evidence = {
        "export_sha256": export.source["content_sha256"],
        "latest_run_id": aid,
        "latest_bootstrap_known_at": clock.isoformat(),
    }
    return evidence, complete, actual


def _week(
    gw: int, legs: list[Row], complete: set[int], actual: dict[Key, Row], *, pooled: bool = False
) -> Row:
    result: Row = {
        "gw": gw,
        "scheduled": len(legs),
        "scored": 0,
        "measured_starts": 0,
        "status": "pending" if legs else "blank",
        "metrics": None,
        "mean_abs_minutes_change": fmean(
            abs(
                leg["variants"][XI]["decision"]["minutes"]
                - leg["variants"][BASE]["decision"]["minutes"]
            )
            for leg in legs
        )
        if legs
        else None,
    }
    if pooled:
        result["mean_abs_pool_vs_xi_minutes"] = (
            fmean(
                abs(
                    leg["variants"][POOL]["decision"]["minutes"]
                    - leg["variants"][XI]["decision"]["minutes"]
                )
                for leg in legs
            )
            if legs
            else None
        )
    if gw not in complete or not legs:
        return result
    pairs = [
        (leg, actual[leg["fixture"], leg["code"]])
        for leg in legs
        if (leg["fixture"], leg["code"]) in actual
    ]
    if len(pairs) != len(legs):
        result.update(status="incomplete", missing=len(legs) - len(pairs))
        return result
    measured = sum(v["starts"] is not None for _, v in pairs)
    metrics = {}
    for arm in (BASE, XI, POOL) if pooled else (BASE, XI):
        data = [(leg["variants"][arm]["decision"], v) for leg, v in pairs]
        metrics[arm] = {
            "minutes_mae": fmean(abs(p["minutes"] - v["minutes"]) for p, v in data),
            "play_brier": fmean((p["p_play"] - (v["minutes"] > 0)) ** 2 for p, v in data),
            "p60_brier": fmean((p["p60"] - (v["minutes"] >= 60)) ** 2 for p, v in data),
            "start_brier": fmean(
                (p["p_start"] - v["starts"]) ** 2 for p, v in data if v["starts"] is not None
            )
            if measured
            else None,
        }
    contrasts = {"change": (XI, BASE)}
    if pooled:
        contrasts.update(pool_minus_xi=(POOL, XI), pool_minus_v3=(POOL, BASE))
    for label, (trial, control) in contrasts.items():
        metrics[label] = {}
        for key, original in metrics[control].items():
            candidate = metrics[trial][key]
            metrics[label][key] = (
                candidate - original if candidate is not None and original is not None else None
            )
    result.update(status="complete", scored=len(pairs), measured_starts=measured, metrics=metrics)
    return result


def review(
    report: Path,
    *,
    bi: Path | None = None,
    forecast: Path | None = None,
    latest: Path | None = None,
    database: Path | None = None,
) -> Row:
    r = read_paired_report(report)
    if bi and forecast and latest and database:
        evidence, complete, actual = _outcomes(r, bi, forecast, latest, database)
    elif any((bi, forecast, latest, database)):
        raise ValueError("provide --bi, --database and both --forecast and --latest to score")
    else:
        evidence, complete, actual = {"export_sha256": None}, set(), {}
    return {
        "status": "engineering_diagnostic_only",
        "season": r["season"],
        "replay_run_id": r["run_id"],
        "forecast_sha256": r["forecast_sha256"],
        **evidence,
        "interpretation": (
            "Change is lineup minus paired V3. Negative differences favour the lineup. "
            "A single replay cannot establish improvement."
        ),
        "weeks": [
            _week(
                gw,
                [leg for leg in r["legs"] if leg["gw"] == gw],
                complete,
                actual,
                pooled=r["version"] == POOL_VERSION,
            )
            for gw in sorted({w["gw"] for w in r["weeks"]})
        ],
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--bi", type=Path)
    parser.add_argument("--forecast", type=Path)
    parser.add_argument("--latest", type=Path)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    result = review(
        args.report, bi=args.bi, forecast=args.forecast, latest=args.latest, database=args.database
    )
    if args.output:
        write_report(args.output, result)
    else:
        print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
