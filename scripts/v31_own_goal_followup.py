"""Score a sealed single-fixture own-goal comparison on complete, checked weeks."""

from pathlib import Path
from statistics import fmean

from scripts.v31_minutes_review import POOL, Key, Row, _outcomes

from fpl.validate.metrics import crps

type Pairs = list[tuple[Row, Row]]
POINTS = "points_under_rules_2026_27"


def _calibration(pairs: Pairs, arm: str, field: str, threshold: int) -> Row:
    # Full and credit change the same scorer events. Liability only affects points.
    probabilities = [(leg["control"] if arm == "control" else leg)[field] for leg, _ in pairs]
    events = [v["goals_scored"] + v["assists"] >= threshold for _, v in pairs]
    return {
        "events": sum(events),
        "observed": fmean(events),
        "predicted": fmean(probabilities),
        "brier": fmean((p - y) ** 2 for p, y in zip(probabilities, events, strict=True)),
    }


def _metrics(pairs: Pairs, returns: bool) -> Row:
    points = [v[POINTS] for _, v in pairs]
    caps = [len(leg["control"]["pmf"]) - 1 for leg, _ in pairs]
    bounded = [min(max(0, y), cap) for y, cap in zip(points, caps, strict=True)]
    # Outside support each subsequent threshold contributes exactly one to CRPS.
    tail = fmean(abs(y - b) for y, b in zip(points, bounded, strict=True))
    result: Row = {
        "players": len(pairs),
        "mean_actual": fmean(points),
        "mean_bounded_actual": fmean(bounded),
        "below_support": sum(y < 0 for y in points),
        "above_support": sum(y > b for y, b in zip(points, bounded, strict=True)),
    }
    for arm in ("control", "credit", "full"):
        errors = [v[POINTS] - leg[arm]["xp"] for leg, v in pairs]
        bounded_score = fmean(
            crps(tuple(leg[arm]["pmf"]), y) for (leg, _), y in zip(pairs, bounded, strict=True)
        )
        result[arm] = {
            "mae": fmean(map(abs, errors)),
            "mean_signed_error": fmean(errors),
            "crps": bounded_score + tail,
            "bounded_crps": bounded_score,
            "return": _calibration(pairs, arm, "p_return", 1) if returns else None,
            "multi": _calibration(pairs, arm, "p_multi", 2) if returns else None,
        }
    return result


def _week(gw: int, legs: list[Row], checked: bool, actual: dict[Key, Row]) -> Row:
    result: Row = {
        "gw": gw,
        "expected": len(legs),
        "checked": checked,
        "status": "pending",
        "scored": 0,
        "return_status": "pending",
    }
    if not checked:
        return result
    pairs: Pairs = []
    missing_returns = 0
    for leg in legs:
        v = actual.get((leg["fixture"], leg["code"]))
        if v is None or v.get(POINTS) is None:
            continue
        if type(v[POINTS]) is not int:
            raise ValueError("invalid signed points")
        stats = v.get("goals_scored"), v.get("assists")
        if any(x is not None and (type(x) is not int or x < 0) for x in stats):
            raise ValueError("invalid attacking return")
        missing_returns += int(None in stats)
        pairs.append((leg, v))
    result["missing_points"] = len(legs) - len(pairs)
    if result["missing_points"]:
        return result
    positions = sorted({leg["position"] for leg in legs})
    result.update(
        status="complete",
        scored=len(pairs),
        missing_returns=missing_returns,
        return_status="pending" if missing_returns else "complete",
        all=_metrics(pairs, not missing_returns),
        by_position={
            pos: _metrics([p for p in pairs if p[0]["position"] == pos], not missing_returns)
            for pos in positions
        },
    )
    return result


def score_weeks(trial: Row, pool: Row, complete: set[int], actual: dict[Key, Row]) -> list[Row]:
    """Pure comparison of already verified inputs, retaining every original player."""
    if (
        trial["parent_run_id"] != pool["run_id"]
        or not pool.get("forecast_sha256")
        or trial.get("forecast_sha256") != pool["forecast_sha256"]
    ):
        raise ValueError("wrong control run")
    # The sealed trial is single-fixture only. Never average legs of a double.
    legs = {(x["fixture"], x["code"]): x for x in trial["legs"]}
    original = {(x["fixture"], x["code"]): x for x in pool["legs"]}
    if (
        not legs
        or len(legs) != len(trial["legs"])
        or len(original) != len(pool["legs"])
        or legs.keys() != original.keys()
    ):
        raise ValueError("trial population differs from control")
    weekly: dict[int, list[Row]] = {}
    for w in pool["weeks"]:
        if len(w["fixtures"]) != 1:
            raise ValueError("single-fixture population required")
        key = w["fixtures"][0], w["code"]
        leg = legs.pop(key, None)
        if leg is None:
            raise ValueError("duplicate or missing weekly population")
        base = original[key]["variants"][POOL]["decision"]
        if (
            leg["position"] != w["position"]
            or leg["gw"] != w["gw"]
            or any(leg[k] != original[key][k] for k in ("gw", "team_code", "home"))
            or any(leg["control"][k] != base[k] for k in ("xp", "pmf"))
            or any(len(leg[arm]["pmf"]) != len(base["pmf"]) for arm in ("credit", "full"))
        ):
            raise ValueError("trial differs from control identity, support or predictions")
        weekly.setdefault(w["gw"], []).append(leg)
    if legs:
        raise ValueError("extra trial population")
    return [_week(gw, weekly[gw], gw in complete, actual) for gw in sorted(weekly)]


def score(trial: Row, pool: Row, bi: Path, forecast: Path, latest: Path, database: Path) -> Row:
    """Use only later verified BI and the retained checkpoint registered to its anchor."""
    if database.resolve().name != "forecast-source.duckdb":
        raise ValueError("require a later retained forecast-source.duckdb copy")
    evidence, complete, actual = _outcomes(pool, bi, forecast, latest, database)
    return {
        **evidence,
        "trial_sha256": trial["trial_sha256"],
        "parent_run_id": pool["run_id"],
        "forecast_sha256": pool["forecast_sha256"],
        "interpretation": (
            "Signed error is 2026/27 replay points minus xP. CRPS includes signed tails. "
            "Bounded CRPS clips only the observation to the original support. "
            "Return means a goal or assist. Multi means two or more combined."
        ),
        "weeks": score_weeks(trial, pool, complete, actual),
    }
