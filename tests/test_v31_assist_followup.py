"""Synthetic, paired gameweeks for the assist allocation follow-up."""

from pathlib import Path

import pytest
from scripts.v31_assist_followup import score, score_weeks
from scripts.v31_minutes_review import POOL, Key, Row
from scripts.v31_own_goal_followup import POINTS


def _inputs() -> tuple[Row, Row, dict[Key, Row]]:
    trial: Row = {"parent_run_id": "pool", "forecast_sha256": "abc", "legs": []}
    pool: Row = {"run_id": "pool", "forecast_sha256": "abc", "legs": [], "weeks": []}
    actual: dict[Key, Row] = {}
    for gw in (16, 17):
        for c, pos in ((7, "MID"), (8, "MID"), (9, "GK")):
            ident = {"code": c, "fixture": gw * 10, "gw": gw, "team_code": 1, "home": True}
            pool["weeks"].append({"gw": gw, "code": c, "fixtures": [gw * 10], "position": pos})
            leg: Row = {**ident, "position": pos}
            for arm, p in (("control", 0.25), ("xa", 0.5), ("minutes_prior", 0.75)):
                prob = {7: p, 8: 1 - p, 9: 0.0}[c]
                leg[arm] = {
                    "pmf": [1 - prob, 0, prob],
                    "xp": 2 * prob,
                    "assists": 1.25 * prob,
                    "p_assist": prob,
                    "p_return": prob,
                    "p_multi": 0.25 * prob,
                }
            trial["legs"].append(leg)
            pool["legs"].append({**ident, "variants": {POOL: {"decision": leg["control"].copy()}}})
            actual[gw * 10, c] = {
                POINTS: {7: 5, 8: -1, 9: 0}[c],
                "minutes": 90 if c != 9 else 0,
                "goals_scored": 0,
                "assists": 2 if c == 7 else 0,
            }
    return trial, pool, actual


def test_distinct_arm_probabilities_signed_tails_and_tied_ranks() -> None:
    trial, pool, actual = _inputs()
    first, pending = score_weeks(trial, pool, {16}, actual)
    assert first["scored"] == 3
    assert first["by_position"]["GK"]["control"]["spearman"] is None
    mid = first["by_position"]["MID"]
    assert mid["below_support"] == mid["above_support"] == 1
    assert mid["control"]["mae"] == 3.5
    assert mid["control"]["mean_signed_error"] == 1
    assert mid["control"]["bounded_crps"] == 1.125
    assert mid["control"]["crps"] == 3.125
    assert mid["control"]["assist"]["events"] == 1
    assert mid["control"]["assist"]["observed"] == 0.5
    assert mid["control"]["assist"]["brier"] == 0.5625
    assert mid["xa"]["assist"]["brier"] == 0.25
    assert mid["minutes_prior"]["assist"]["brier"] == 0.0625
    assert mid["minutes_prior"]["multi"]["brier"] == 0.33203125
    assert mid["minutes_prior"]["return"]["brier"] == 0.0625
    assert mid["control"]["spearman"] == pytest.approx(-1)
    assert mid["xa"]["spearman"] is None
    assert mid["minutes_prior"]["spearman"] == pytest.approx(1)
    assert pending["status"] == "pending"
    assert "all" not in pending


def test_goal_only_is_a_return_but_never_an_assist() -> None:
    trial, pool, actual = _inputs()
    actual[160, 7].update(goals_scored=1, assists=0)
    metrics = score_weeks(trial, pool, {16}, actual)[0]["all"]["control"]
    assert metrics["assist"]["events"] == 0
    assert metrics["return"]["events"] == 1
    assert metrics["multi"]["events"] == 0


@pytest.mark.parametrize("field", [POINTS, "assists", "goals_scored"])
def test_incomplete_nonappearance_withholds_whole_gameweek(field: str) -> None:
    trial, pool, actual = _inputs()
    del actual[160, 9][field]
    first, later = score_weeks(trial, pool, {16, 17}, actual)
    assert first["status"] == "pending"
    assert first["scored"] == 0
    assert "all" not in first
    assert "by_position" not in first
    assert later["scored"] == 3


@pytest.mark.parametrize("change", ["position", "xp", "support", "omission", "negative"])
def test_reject_misaligned_or_invalid_inputs(change: str) -> None:
    trial, pool, actual = _inputs()
    leg = trial["legs"][0]
    if change == "position":
        leg["position"] = "DEF"
    elif change == "xp":
        leg["control"]["xp"] = 0
    elif change == "support":
        leg["minutes_prior"]["pmf"] = [1.0]
    elif change == "omission":
        trial["legs"].pop()
    else:
        actual[160, 9]["assists"] = -1
    with pytest.raises(ValueError, match=r"control|population|invalid"):
        score_weeks(trial, pool, {16}, actual)


def test_missing_player_counts_as_missing_points_and_returns() -> None:
    trial, pool, actual = _inputs()
    del actual[160, 8]
    w = score_weeks(trial, pool, {16}, actual)[0]
    assert w["status"] == "pending"
    assert w["checked"] is True
    assert w["missing_returns"] == 1
    assert w["missing_points"] == 1


def test_assist_probability_cannot_exceed_combined_return_probability() -> None:
    trial, pool, actual = _inputs()
    trial["legs"][0]["xa"]["p_assist"] = 0.8
    with pytest.raises(ValueError, match="probability"):
        score_weeks(trial, pool, {16}, actual)


def test_only_a_retained_checkpoint_may_be_scored() -> None:
    with pytest.raises(ValueError, match="retained"):
        score({}, {}, Path("bi"), Path("f"), Path("a"), Path("live.duckdb"))
