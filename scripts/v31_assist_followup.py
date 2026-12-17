"""Check the sealed V3.1 assist allocation trial on later verified gameweeks."""

from pathlib import Path
from statistics import fmean

from scripts.v31_minutes_review import Key, Row, _outcomes
from scripts.v31_own_goal_followup import POINTS, Pairs
from scripts.v31_own_goal_followup import score_weeks as _point_weeks

from fpl.validate.metrics import spearman_within_groups

# The existing paired scorer names its two point-distribution slots credit and full.
# Pass only points through it. Here the two alternatives have distinct return probabilities.
_SLOTS = {"control": "control", "credit": "xa", "full": "minutes_prior"}


def _complete_group(group: Row, pairs: Pairs) -> None:
    targets = [v[POINTS] for _, v in pairs]
    assists = [v["assists"] for _, v in pairs]
    returns = [v["goals_scored"] + v["assists"] for _, v in pairs]
    group["mean_actual_assists"] = fmean(assists)
    for slot, arm in _SLOTS.items():
        metrics = group.pop(slot)
        forecasts = [leg[arm] for leg, _ in pairs]
        xp = [p["xp"] for p in forecasts]
        metrics["spearman"] = (
            spearman_within_groups(xp, targets, ["group"] * len(xp))
            if len(set(xp)) > 1 and len(set(targets)) > 1
            else None
        )
        metrics["mean_predicted_assists"] = fmean(p["assists"] for p in forecasts)
        for label, counts, threshold in (
            ("assist", assists, 1),
            ("return", returns, 1),
            ("multi", returns, 2),
        ):
            predictions = [p["p_" + label] for p in forecasts]
            events = [n >= threshold for n in counts]
            metrics[label] = {
                "events": sum(events),
                "observed": fmean(events),
                "predicted": fmean(predictions),
                "brier": fmean((p - y) ** 2 for p, y in zip(predictions, events, strict=True)),
            }
        group[arm] = metrics


def score_weeks(trial: Row, pool: Row, complete: set[int], actual: dict[Key, Row]) -> list[Row]:
    """Score every original player or withhold the entire week."""
    by_gw: dict[int, Pairs] = {}
    projected = []
    points = {}
    missing: dict[int, int] = {}
    for leg in trial["legs"]:
        for arm in _SLOTS.values():
            p = leg[arm]
            if not (
                0 <= p["p_assist"] <= p["p_return"] + 1e-12 <= 1 + 2e-12
                and 0 <= p["p_multi"] <= p["p_return"] + 1e-12
            ):
                raise ValueError("invalid assist or return probability")
        projected.append({**leg, "credit": leg["xa"], "full": leg["minutes_prior"]})
        gw = leg["gw"]
        if gw not in complete:
            continue
        key = leg["fixture"], leg["code"]
        v = actual.get(key, {})
        counts = v.get("goals_scored"), v.get("assists")
        if any(n is not None and (type(n) is not int or n < 0) for n in counts):
            raise ValueError("invalid assist or goal count")
        if None in counts:
            missing[gw] = missing.get(gw, 0) + 1
        points[key] = {POINTS: v.get(POINTS)}
        by_gw.setdefault(gw, []).append((leg, v))

    weeks = _point_weeks({**trial, "legs": projected}, pool, complete - missing.keys(), points)
    for w in weeks:
        gw = w["gw"]
        if gw in missing:
            w.update(
                checked=True,
                missing_returns=missing[gw],
                missing_points=sum(v.get(POINTS) is None for _, v in by_gw[gw]),
            )
        if w["status"] != "complete":
            continue
        pairs = by_gw[gw]
        w.update(return_status="complete", missing_returns=0)
        _complete_group(w["all"], pairs)
        for pos, group in w["by_position"].items():
            _complete_group(group, [pair for pair in pairs if pair[0]["position"] == pos])
    return weeks


def score(trial: Row, pool: Row, bi: Path, forecast: Path, latest: Path, database: Path) -> Row:
    """Use checked BI, the original forecast and the later registered checkpoint."""
    if database.resolve().name != "forecast-source.duckdb":
        raise ValueError("require a later retained forecast-source.duckdb copy")
    evidence, complete, actual = _outcomes(pool, bi, forecast, latest, database)
    return {
        **evidence,
        "trial_sha256": trial["trial_sha256"],
        "parent_run_id": pool["run_id"],
        "forecast_sha256": pool["forecast_sha256"],
        "interpretation": (
            "Signed error is 2026/27 replay points minus xP. CRPS retains out-of-range "
            "points. Bounded CRPS clips observations. Assist is at least one, return is a "
            "goal or assist and multi is two or more combined. Spearman ranks xP against "
            "signed points within each group and is null when either ranking is constant."
        ),
        "weeks": score_weeks(trial, pool, complete, actual),
    }
