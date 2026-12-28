"""Select public facts at one observed cutoff. Never compute forecasts from primitives."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, cast

from .sources import Json, instant, utc

POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
AUTOMATIC_MODES = {
    "forecast_role": "primary",
    "football_environment.primary": "sdp_v2",
    "attacking_mode": "v3",
    "assists_mode": "coupled",
    "appearance_mode": "rostered_decay",
    "appearance.prior_rule": "min5_apps_v1",
    "player_components.model": "comet_v3_full_engine",
    "football_environment.team_engine": "comet_v3_football_engine_with_incumbent_fallback",
}


def _positive(value: Any) -> bool:
    return type(value) is int and value > 0


def _number(value: Any, low: float = 0, high: float = math.inf) -> float | None:
    if type(value) in (float, int) and math.isfinite(value) and low <= value <= high:
        return cast(float, value)
    return None


def _unique(rows: list[Json], key: str) -> dict[int, Json]:
    index = {row[key]: row for row in rows}
    if len(index) != len(rows) or not all(map(_positive, index)):
        raise ValueError(f"Duplicate or invalid {key}")
    return index


def _fresh(stamp: str | None, now: datetime, minutes: float) -> bool:
    try:
        return stamp is not None and timedelta(0) <= now - instant(stamp) <= timedelta(
            minutes=minutes
        )
    except (ValueError, TypeError):
        return False


def _same(one: str | None, other: str | None) -> bool:
    return bool(one and other and instant(one) == instant(other))


def _verify_run(data: Json, now: datetime, policy: Json, blocks: list[str]) -> Json:
    summary = data["summary"].get("latest_run") or {}
    status = data["publication_status"]
    manifest = data["manifest"]
    mode = summary.get("component_modes") or {}
    latest = status.get("latest_forecast") or {}
    rows = [r for r in manifest["runs"] if r["run_id"] == summary.get("run_id")]
    season = data["official"]["season"]
    if (
        len(rows) != 1
        or status.get("season") != season
        or summary.get("season") != season
        or rows[0].get("season") != season
        or status.get("forecast_rollover_required") is not False
        or not _positive(summary.get("gw_from"))
        or not _positive(summary.get("gw_to"))
        or any(
            not _same(x.get("as_of"), summary.get("as_of"))
            or any(x.get(k) != summary.get(k) for k in ("run_id", "gw_from", "gw_to"))
            for x in (latest, rows[0])
        )
        or any(mode.get(k) != v for k, v in AUTOMATIC_MODES.items())
        or not summary.get("run_id")
        or summary["run_id"].startswith("DEMO")
    ):
        blocks.append("forecast_run_unverified")
    if (
        not _fresh(summary.get("as_of"), now, policy.get("max_forecast_hours", 168) * 60)
        or not _fresh(summary.get("created_at"), now, policy.get("max_forecast_hours", 168) * 60)
        or instant(summary["created_at"]) < instant(summary["as_of"])
    ):
        blocks.append("forecast_stale")
    schedule = data["fixture_matrix"]["schedule"]
    if schedule.get("semantics") != "current_at_export_not_forecast_vintage" or any(
        not _fresh(s, now, policy.get("max_export_hours", 168) * 60)
        for s in (
            data["provenance"]["published_at"],
            manifest.get("generated_at"),
            schedule.get("export_created_at"),
        )
    ):
        blocks.append("dashboard_stale")
    return summary


def _leg(row: Json, fixture: Json, opponent: int, home: bool) -> bool:
    return (
        row["fixture"] == fixture["id"]
        and row["gw"] == fixture["event"]
        and row["was_home"] is home
        and row["opponent_team_code"] == opponent
        and _same(row.get("kickoff_time"), fixture["kickoff_time"])
    )


def _status(f: Json, now: datetime) -> str:
    if f.get("cancelled") is True:
        return "cancelled"
    if f.get("finished") is True:
        return "finished"
    if f.get("started") is True or f.get("finished_provisional") is True:
        return "started"
    if f.get("kickoff_time") is None or f.get("event") is None:
        return "postponed"
    if (
        not _positive(f["event"])
        or f["event"] > 38
        or instant(f["kickoff_time"]) <= now
        or any(
            f.get(k) is not False
            for k in ("started", "finished", "finished_provisional", "provisional_start_time")
        )
    ):
        return "unknown"
    return "scheduled"


def _observations(data: Json, kind: str, season: str, now: datetime) -> dict[int, list[Json]]:
    """Merge ended matches by identity, preferring finalized facts only on exact agreement."""
    key = "code" if kind == "player" else "team_code"
    grouped: dict[int, dict[int, Json]] = defaultdict(dict)
    for status in ("provisional", "finalized"):
        source = data[kind + ("_actuals" if status == "finalized" else "_provisional_actuals")]
        selected = [row for row in source[kind + "s"] if row["season"] == season]
        whenever = (
            source.get("captured_at")
            if status == "provisional"
            else data["manifest"]["generated_at"]
        )
        for code, row in _unique(selected, key).items():
            for fid, leg in _unique(row["actuals"], "fixture").items():
                if not whenever or not instant(leg["kickoff_time"]) < instant(whenever) <= now:
                    raise ValueError("Unverified observation chronology")
                prev = grouped[code].get(fid)
                if prev and (
                    any(
                        prev.get(k) != leg.get(k)
                        for k in ("team_code", "was_home", "opponent_team_code", "gw")
                    )
                    or not _same(prev["kickoff_time"], leg["kickoff_time"])
                ):
                    raise ValueError("Observed match identity changed")
                grouped[code][fid] = dict(leg, provisional=status == "provisional")
    return {
        code: sorted(index.values(), key=lambda x: (instant(x["kickoff_time"]), x["fixture"]))
        for code, index in grouped.items()
    }


def _window(rows: list[Json]) -> Json:
    n = len(rows)
    results = [
        (
            "W"
            if r["goals_for"] > r["goals_against"]
            else "L"
            if r["goals_for"] < r["goals_against"]
            else "D"
        )
        for r in rows
    ]
    out: Json = {
        "played": n,
        "results": results,
        "provisional": sum(r["provisional"] for r in rows),
        "fixtures": [r["fixture"] for r in rows],
        "w": results.count("W") if n else None,
        "l": results.count("L") if n else None,
        "d": results.count("D") if n else None,
        "cs": sum(r["goals_against"] == 0 for r in rows) if n else None,
    }
    for field, label in (
        ("goals_for", "gf"),
        ("goals_against", "ga"),
        ("team_xg", "xg"),
        ("team_xgc", "xgc"),
    ):
        values = [v for r in rows if (v := _number(r.get(field))) is not None]
        out[label + "_n"] = len(values)
        out[label] = sum(values) if values else None
        out[label + "_avg"] = sum(values) / len(values) if values else None
    return out


def _team_form(
    code: int,
    observed: dict[int, list[Json]],
    official: dict[int, Json],
    clubs: dict[int, Json],
    target: Json,
    now: datetime,
    warnings: list[str],
    blocks: list[str],
) -> Json:
    rows = [
        r
        for r in observed.get(code, [])
        if r["fixture"] != target["id"]
        and target["kickoff_time"]
        and instant(r["kickoff_time"]) < instant(target["kickoff_time"])
    ]
    # Do not call an older window "last five" if the dashboard missed a completed match.
    expected = {
        f["id"]
        for f in official.values()
        if f.get("kickoff_time")
        and target["kickoff_time"]
        and code in (clubs[f["team_h"]]["code"], clubs[f["team_a"]]["code"])
        and instant(f["kickoff_time"]) < min(now, instant(target["kickoff_time"]))
        and (f.get("finished") or f.get("finished_provisional"))
    }
    seen = {r["fixture"] for r in rows}
    valid = expected == seen
    if not valid:
        warnings.append(f"form_coverage_{code}")
    for r in rows:
        if r["fixture"] not in expected:
            continue
        f = official[r["fixture"]]
        home = clubs[f["team_h"]]["code"] == code
        other = clubs[f["team_a" if home else "team_h"]]["code"]
        reciprocal = [x for x in observed.get(other, []) if x["fixture"] == f["id"]]
        if (
            not _leg(r, f, other, home)
            or len(reciprocal) != 1
            or not _leg(reciprocal[0], f, code, not home)
            or any(
                type(r[k]) is not int or r[k] < 0 or r[k] != reciprocal[0][v]
                for k, v in (("goals_for", "goals_against"), ("goals_against", "goals_for"))
            )
        ):
            if f"form_identity_{code}" not in warnings:
                warnings.append(f"form_identity_{code}")
            valid = False
            continue
        # The official score can veto a contradictory result, never supply a
        # missing one. Compare each reported field from the historical venue.
        scores = (r["goals_for"], r["goals_against"])
        home_score, away_score = scores if home else scores[::-1]
        if any(
            actual is not None and (type(actual) is not int or actual != published)
            for actual, published in (
                (f.get("team_h_score"), home_score),
                (f.get("team_a_score"), away_score),
            )
        ):
            blocks.append(f"form_score_mismatch_{code}_{f['id']}")
            valid = False
            break
    if not valid:
        rows = []
    return {
        "form": _window(rows[-5:]),
        "season_form": _window(rows),
        "home_form": _window([r for r in rows if r["was_home"]][-5:]),
        "away_form": _window([r for r in rows if not r["was_home"]][-5:]),
        "history": [
            {
                k: r.get(k)
                for k in (
                    "fixture",
                    "gw",
                    "opponent_team_code",
                    "kickoff_time",
                    "goals_for",
                    "goals_against",
                    "was_home",
                    "provisional",
                )
            }
            for r in rows
        ],
    }


def _rest(data: Json, p: Json, f: Json, leg: Json, now: datetime, policy: Json) -> Json | None:
    rest = data.get("rest_summary") or {}
    if (
        rest.get("season") != p["season"]
        or rest.get("semantics") != "descriptive_observed_rest_not_forecast"
        or not _fresh(rest.get("as_of"), now, policy.get("max_rest_hours", 72) * 60)
    ):
        return None
    eligible = [r for r in rest["players"] if r["code"] == p["code"]]
    if len(eligible) != 1 or eligible[0]["team_code"] != p["team_code"]:
        return None
    r = eligible[0]
    nxt = r.get("next_fixture") or {}
    last = r.get("last_appearance") or {}
    if (
        nxt.get("fixture_id") != f["id"]
        or nxt.get("gw") != f["event"]
        or nxt.get("was_home") != leg["was_home"]
        or not _same(nxt.get("kickoff"), f["kickoff_time"])
        or not last.get("kickoff")
        or instant(last["kickoff"]) >= instant(rest["as_of"])
        or last.get("observed_team_code") != p["team_code"]
        or r.get("coverage_complete") is not True
        or r.get("verdict") == "unknown"
        or r.get("international_window_overlap")
        or _number(r.get("rest_hours")) is None
    ):
        return None
    return {
        "gap_hours": r["rest_hours"],
        "last_kickoff": last["kickoff"],
        "competition": last.get("competition_name"),
        "nominal_minutes": last.get("nominal_minutes"),
        "as_of": rest["as_of"],
    }


def _player_history(rows: list[Json], team: Json, f: Json, code: int) -> list[Json]:
    matches = {r["fixture"]: r for r in team["history"]}
    usable = []
    # Keep the current club stint only. An absence in the match ledger interrupts a streak.
    for r in reversed(rows):
        if r["team_code"] != code:
            break
        if r["fixture"] == f["id"] or instant(r["kickoff_time"]) >= instant(f["kickoff_time"]):
            continue
        match = matches.get(r["fixture"])
        if (
            not match
            or not _same(r["kickoff_time"], match["kickoff_time"])
            or r["was_home"] != match["was_home"]
            or r["opponent_team_code"] != match["opponent_team_code"]
            or r["gw"] != match["gw"]
        ):
            return []
        if _number(r.get("minutes")) is None:
            break
        usable.append(r)
    if not usable or [r["fixture"] for r in usable] != list(reversed(matches))[: len(usable)]:
        return []
    return [r for r in reversed(usable) if r["minutes"] > 0]


def _recent(rows: list[Json]) -> Json:
    selected = rows[-5:]
    result: Json = {
        "appearances": len(selected),
        "provisional": sum(r["provisional"] for r in selected),
    }
    for k in (
        "minutes",
        "goals_scored",
        "assists",
        "expected_goals",
        "expected_assists",
        "saves",
        "defensive_contribution",
        "points_under_rules_2026_27",
        "total_points_as_recorded",
    ):
        measured = [
            v
            for r in selected
            if (v := _number(r.get(k), -100 if "points" in k else 0)) is not None
        ]
        result[k] = sum(measured) if measured and len(measured) == len(selected) else None
    return result


def _candidates(
    ctx: Json,
    side: Json,
    f: Json,
    home: bool,
    opponent: int,
    now: datetime,
    policy: Json,
    warnings: list[str],
) -> None:
    eligible = []
    alerts = []
    code = side["team_code"]
    for p in ctx["rosters"].get(code, []):
        live = ctx["current"].get(p["code"])
        if (
            not live
            or live["team"] not in ctx["clubs"]
            or ctx["clubs"][live["team"]]["code"] != code
            or live.get("team_code", code) != code
            or POSITIONS.get(live["element_type"]) != p["position"]
        ):
            warnings.append(f"player_identity_{p['code']}")
            continue
        legs = [leg for leg in p["fixtures"] if leg["fixture"] == f["id"]]
        if (
            len(legs) != 1
            or not _same(p["as_of"], ctx["run"]["as_of"])
            or not _leg(legs[0], f, opponent, home)
        ):
            continue
        leg = legs[0]
        xp = _number(leg.get("expected_points"), -100)
        if xp is None or not live.get("web_name"):
            continue
        status = live.get("status")
        chance = live.get(
            "chance_of_playing_this_round"
            if f["event"] == ctx["current_gw"]
            else "chance_of_playing_next_round"
        )
        if (
            status != "a"
            or (chance is not None and chance != 100)
            or live.get("removed") is True
            or live.get("can_select") is False
        ):
            if status in {"d", "i", "s"}:
                reported = live.get("news_added")
                alerts.append(
                    {
                        "code": p["code"],
                        "name": live["web_name"],
                        "availability": status,
                        "reported": live.get("news"),
                        "news_added": utc(reported)
                        if _fresh(
                            reported,
                            now,
                            policy.get("max_news_hours", 168) * 60,
                        )
                        and instant(reported) <= instant(ctx["captured"])
                        else None,
                        "captured_at": ctx["captured"],
                    }
                )
            continue
        try:
            ownership = _number(float(live["selected_by_percent"]), 0, 100)
        except (TypeError, ValueError, KeyError):
            ownership = None
        price = _number(live.get("now_cost"))
        appearances = _player_history(ctx["player_obs"].get(p["code"], []), side, f, code)
        expected = _number(leg.get("expected_minutes"), 0, 120)
        differential = (
            ownership is not None
            and ownership < policy.get("ownership_limit", 10)
            and expected is not None
            and expected >= policy.get("min_expected_minutes", 45)
            and xp >= policy.get("min_xp", 3)
        )
        eligible.append(
            {
                "code": p["code"],
                "team_code": code,
                "name": live["web_name"],
                "position": p["position"],
                "xp": xp,
                "price": price / 10 if price is not None else None,
                "ownership": ownership,
                "availability": status,
                "expected_minutes": expected,
                "differential": differential,
                "recent": _recent(appearances),
                "appearances": appearances,
                "penalties_order": live.get("penalties_order"),
                "direct_freekicks_order": live.get("direct_freekicks_order"),
                "corners_order": live.get("corners_and_indirect_freekicks_order"),
                "rest": _rest(ctx["data"], p, f, leg, now, policy),
            }
        )
    eligible.sort(
        key=lambda p: (
            p["expected_minutes"] is not None
            and p["expected_minutes"] < policy.get("min_expected_minutes", 45),
            -p["xp"],
            p["code"],
        )
    )
    side["players"] = eligible[:3]
    side["candidates"] = eligible[:12]
    side["alerts"] = sorted(alerts, key=lambda a: a["news_added"] or "", reverse=True)


def _news(data: Json, code: int, gw: int | None, now: datetime, policy: Json) -> list[Json]:
    news = data.get("news") or {}
    age_minutes = policy.get("max_news_hours", 168) * 60
    if not _fresh(news.get("generated_at"), now, age_minutes):
        return []
    if news.get("roundup") and news["roundup"].get("gw") != gw:
        return []
    sources = {s.get("source_id") for s in news["sources"] if s.get("status") == "ok"}
    eligible = []
    for r in news["stories"]:
        if (
            r.get("team_code") != code
            or r.get("season") != data["official"]["season"]
            or r.get("player_code") is not None
            or r.get("category") not in {"injury", "suspension", "press_conference", "squad"}
            or r.get("source_id") not in sources
            or r.get("rendering") != "ai_summary"
            or not _fresh(r.get("published_at"), now, age_minutes)
            or not _fresh(r.get("known_at"), now, age_minutes)
            or not r.get("summarized_at")
            or not instant(r["published_at"])
            <= instant(r["known_at"])
            <= instant(r["summarized_at"])
            <= instant(news["generated_at"])
            or not r.get("summary", {}).get("th")
        ):
            continue
        eligible.append(
            {
                "id": r["id"],
                "published_at": utc(r["published_at"]),
                "source": r["source_name"],
                "category": r["category"],
                # A published, translated report is background for human review.
                # Do not convert its prose into an automatic assertion.
                "known_at": utc(r["known_at"]),
                "source_id": r["source_id"],
            }
        )
    return sorted(eligible, key=lambda r: r["published_at"], reverse=True)[:2]


def refresh_insights(match: Json) -> None:
    from .insights import detect

    match["insight_options"] = detect(match)
    match["insights"] = match["insight_options"][:3]


def matches(data: Json, now: datetime, policy: Json | None = None) -> list[Json]:
    """Discover from official IDs even when the model is unavailable. No invented values."""
    policy = policy or {}
    now = instant(now)
    official = data["official"]
    season = official["season"]
    captured = utc(official["captured_at"])
    clubs = _unique(official["teams"], "id")
    _unique(official["teams"], "code")
    fixtures = _unique(official["fixtures"], "id")
    current = _unique(official["players"], "code")
    blocks: list[str] = []
    if not _fresh(captured, now, policy.get("max_official_minutes", 90)):
        blocks.append("official_capture_stale")
    available = _fresh(captured, now, policy.get("max_availability_minutes", 90))
    if not available:
        blocks.append("availability_stale")
    run = _verify_run(data, now, policy, blocks)
    matrix = data["fixture_matrix"]

    def same_run(rows: list[Json]) -> list[Json]:
        return [r for r in rows if r["season"] == season and r["run_id"] == run.get("run_id")]

    teams = _unique(same_run(matrix["teams"]), "team_code")
    schedule = _unique(
        [t for t in matrix["schedule"]["teams"] if t["season"] == season], "team_code"
    )
    rosters: dict[int, list[Json]] = defaultdict(list)
    for p in _unique(same_run(data["players"]["players"]), "code").values():
        if p["position"] in POSITIONS.values():
            rosters[p["team_code"]].append(p)
    team_obs = _observations(data, "team", season, now)
    context = {
        "run": run,
        "data": data,
        "clubs": clubs,
        "current": current,
        "captured": captured,
        "rosters": rosters,
        "current_gw": official.get("current_gw"),
        "player_obs": _observations(data, "player", season, now),
    }
    results = []
    counts = {
        label: Counter(leg["fixture"] for t in records.values() for leg in t["fixtures"])
        for label, records in (("schedule", schedule), ("forecast", teams))
    }
    for fid, f in fixtures.items():
        kickoff = f.get("kickoff_time")
        if kickoff and not -timedelta(hours=policy.get("past_hours", 48)) <= instant(
            kickoff
        ) - now <= timedelta(hours=policy.get("horizon_hours", 168)):
            continue
        if f["team_h"] == f["team_a"]:
            raise ValueError("Invalid opponent")
        status = _status(f, now)
        errors = blocks.copy()
        warnings = data.get("warnings", []).copy()
        if status != "scheduled":
            errors.append(f"fixture_{status}")
        if f.get("event") != run.get("gw_from"):
            errors.append("wrong_forecast_week")
        match: Json = {
            "season": season,
            "fixture": fid,
            "gw": f.get("event"),
            "kickoff_time": utc(kickoff) if kickoff else None,
            "status": status,
            "run_id": run.get("run_id"),
            "as_of": run.get("as_of"),
            "updated_at": utc(data["manifest"]["generated_at"]),
            "official_at": captured,
            "blocks": errors,
            "warnings": warnings,
            "info": ["development_forecast", "projected_minutes_unavailable"] if run else [],
            "provenance": {
                **data["provenance"],
                "official_id": official["capture_id"],
                "official_at": captured,
                "official_hashes": official["hashes"],
                "schedule_exported_at": matrix["schedule"]["export_created_at"],
            },
        }
        for home, side in ((True, "home"), (False, "away")):
            raw = clubs[f["team_h" if home else "team_a"]]
            code = raw["code"]
            opponent = clubs[f["team_a" if home else "team_h"]]["code"]
            team = teams.get(code, {})
            out: Json = {
                "team_code": code,
                "name": raw["name"],
                "short_name": raw["short_name"],
                "goals": None,
                "cs": None,
                "players": [],
                "candidates": [],
                "alerts": [],
                "news": _news(data, code, f.get("event"), now, policy),
                "official_fdr": _number(
                    f.get("team_h_difficulty" if home else "team_a_difficulty"), 1, 5
                ),
            }
            match[side] = out
            out.update(_team_form(code, team_obs, fixtures, clubs, f, now, warnings, errors))
            for label, source in (("schedule", schedule.get(code, {})), ("forecast", team)):
                legs = [leg for leg in source.get("fixtures", []) if leg["fixture"] == fid]
                if (
                    counts[label][fid] != 2
                    or len(legs) != 1
                    or not _leg(legs[0], f, opponent, home)
                ):
                    errors.append(f"{side}_{label}_mismatch")
                    break
            else:
                if not _same(team["as_of"], run["as_of"]):
                    errors.append(f"{side}_cutoff")
                    continue
                leg = legs[0]
                out["goals"] = _number(leg.get("lambda_for"))
                out["goals_against"] = _number(leg.get("lambda_against"))
                out["attack_ease_index"] = _number(leg.get("attack_ease_index"))
                out["defence_ease_index"] = _number(leg.get("defence_ease_index"))
                out["cs"] = _number(leg.get("probability_clean_sheet"), 0, 1)
                out["environment_selector"] = leg.get("environment_selector")
                out["league_average"] = leg.get("stage_a_league_average_team")
                if out["goals"] is None:
                    errors.append(f"{side}_missing_goals")
                if out["cs"] is None:
                    warnings.append(f"{side}_missing_clean_sheet")
                if out["environment_selector"] != "SDP_PRIMARY" or out["league_average"]:
                    warnings.append(f"{side}_fallback")
                if available and status == "scheduled" and f.get("event") == run.get("gw_from"):
                    _candidates(context, out, f, home, opponent, now, policy, warnings)
        refresh_insights(match)
        results.append(match)
    return sorted(results, key=lambda r: (r["kickoff_time"] or "z", r["fixture"]))
