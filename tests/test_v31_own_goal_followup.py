"""Synthetic follow-up checks. No forecasts, database or real outcomes."""

import pytest
from scripts.v31_minutes_review import POOL, Key, Row
from scripts.v31_own_goal_followup import score_weeks


def _inputs() -> tuple[Row, Row, dict[Key, Row]]:
    pool: Row = {"run_id": "parent", "forecast_sha256": "abc", "legs": [], "weeks": []}
    trial: Row = {"parent_run_id": "parent", "forecast_sha256": "abc", "legs": []}
    actual: dict[Key, Row] = {}
    for gw in (16, 17):
        for code, pos in ((7, "MID"), (8, "GK")):
            f = gw * 10
            identity = {"gw": gw, "code": code, "team_code": 4, "fixture": f, "home": True}
            pool["weeks"].append({"gw": gw, "code": code, "position": pos, "fixtures": [f]})
            base = {"xp": 1.0, "pmf": [0.5, 0, 0.5]} if code == 7 else {"xp": 0, "pmf": [1, 0, 0]}
            pool["legs"].append(dict(**identity, variants={POOL: {"decision": base}}))
            trial["legs"].append(
                dict(
                    **identity,
                    position=pos,
                    control=dict(**base, p_return=0.5, p_multi=0.25),
                    credit={"xp": 1, "pmf": [0, 1, 0]} if code == 7 else base.copy(),
                    full={"xp": 0, "pmf": [1, 0, 0]},
                    p_return=0.25,
                    p_multi=0.125,
                )
            )
            actual[f, code] = {
                "minutes": 90 if code == 7 else 0,
                "points_under_rules_2026_27": -2 if code == 7 else 0,
                "total_points_as_recorded": 11,
                "goals_scored": 0,
                "assists": 0,
            }
    return trial, pool, actual


def test_signed_crps_and_errors_preserve_negative_points_and_nonappearances() -> None:
    trial, pool, actual = _inputs()
    first, later = score_weeks(trial, pool, {16}, actual)
    assert first["status"] == "complete"
    assert first["scored"] == 2
    result = first["all"]
    assert result["below_support"] == 1
    assert result["control"]["mae"] == 1.5
    assert result["control"]["mean_signed_error"] == -1.5
    assert result["control"]["crps"] == 1.25
    assert result["control"]["bounded_crps"] == 0.25
    assert result["credit"]["crps"] == 1.5
    assert result["full"]["crps"] == 1.0
    assert first["by_position"]["GK"]["control"]["mae"] == 0
    assert first["by_position"]["MID"]["full"]["mean_signed_error"] == -2
    assert later["status"] == "pending"
    assert later["scored"] == 0
    assert "all" not in later


def test_above_cap_preserves_signed_tail_and_shared_return_calibration() -> None:
    trial, pool, actual = _inputs()
    actual[160, 7].update(points_under_rules_2026_27=5, goals_scored=1, assists=1)
    week = score_weeks(trial, pool, {16}, actual)[0]
    mid = week["by_position"]["MID"]
    assert mid["above_support"] == 1
    assert mid["control"]["mean_signed_error"] == 4
    assert mid["control"]["crps"] == 3.5
    assert mid["control"]["bounded_crps"] == 0.5
    assert mid["control"]["return"]["observed"] == 1
    assert mid["control"]["multi"]["brier"] == 0.5625
    assert mid["credit"]["return"]["predicted"] == 0.25
    assert mid["credit"]["multi"] == mid["full"]["multi"]


@pytest.mark.parametrize("missing", ["row", "points"])
def test_week_pending_if_even_one_nonappearance_is_missing(missing: str) -> None:
    trial, pool, actual = _inputs()
    if missing == "row":
        del actual[160, 8]
    else:
        actual[160, 8]["points_under_rules_2026_27"] = None
    first, later = score_weeks(trial, pool, {16, 17}, actual)
    assert first["status"] == "pending"
    assert first["missing_points"] == 1
    assert first["scored"] == 0
    assert "by_position" not in first
    assert later["scored"] == 2


def test_missing_assist_withholds_calibration_but_keeps_verified_points() -> None:
    trial, pool, actual = _inputs()
    del actual[160, 7]["assists"]
    week = score_weeks(trial, pool, {16}, actual)[0]
    assert week["scored"] == 2
    assert week["return_status"] == "pending"
    assert week["all"]["credit"]["return"] is None
    assert week["by_position"]["GK"]["full"]["multi"] is None


@pytest.mark.parametrize(
    "change", ["duplicate", "omitted", "position", "team", "control", "double"]
)
def test_never_score_a_changed_cohort_or_control(change: str) -> None:
    trial, pool, actual = _inputs()
    leg = trial["legs"][0]
    if change == "duplicate":
        trial["legs"].append(leg)
    elif change == "omitted":
        trial["legs"].pop()
    elif change == "position":
        leg["position"] = "FWD"
    elif change == "team":
        leg["team_code"] = 6
    elif change == "control":
        leg["control"]["xp"] = 0
    else:
        pool["weeks"][0]["fixtures"].append(161)
    with pytest.raises(ValueError, match=r"control|population"):
        score_weeks(trial, pool, {16}, actual)


@pytest.mark.parametrize("field", ["goals_scored", "assists", "points_under_rules_2026_27"])
def test_boolean_cannot_be_an_integer_result(field: str) -> None:
    trial, pool, actual = _inputs()
    actual[160, 7][field] = False
    with pytest.raises(ValueError, match="invalid"):
        score_weeks(trial, pool, {16}, actual)


def test_reject_duplicate_control_leg() -> None:
    trial, pool, actual = _inputs()
    pool["legs"].append(pool["legs"][0])
    with pytest.raises(ValueError, match="population"):
        score_weeks(trial, pool, {16}, actual)


def test_reject_unidentified_forecasts() -> None:
    trial, pool, actual = _inputs()
    del trial["forecast_sha256"], pool["forecast_sha256"]
    with pytest.raises(ValueError, match="control run"):
        score_weeks(trial, pool, {16}, actual)
