"""Synthetic P0 paired minute diagnostics. No live database or historical evaluation."""

import hashlib
import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from scripts.v31_minutes_review import main, review

from tests.test_dashboard_json import _rewrite_table
from tests.test_fixture_grain_transport import AS_OF, KICKOFF_1, KICKOFF_2
from tests.test_v31_deadline_inputs import CHECK, DEADLINE, SEASON, sources

type Row = dict[str, Any]


def _arm(start: int, sub: int, sixty: int, minutes: int) -> Row:
    return {
        "source": "original_bootstrap",
        "availability": 1.0,
        "counts": {
            "draws": 100,
            "available_trials": 100,
            "starts": start,
            "sub_appearances": sub,
            "sixty_plus": sixty,
            "total_minutes": minutes,
        },
        "decision": {
            "p_start": start / 100,
            "p_sub": sub / 100,
            "p_play": (start + sub) / 100,
            "p60": sixty / 100,
            "minutes": minutes / 100,
        },
    }


def _report() -> Row:
    return {
        "version": "comet_v3.1_single_forward_1",
        "status": "engineering_replay_only",
        "season": SEASON,
        "draws": 100,
        "gw_from": 1,
        "gw_to": 1,
        "as_of": AS_OF.isoformat(),
        "deadline": DEADLINE.isoformat(),
        "forecast_sha256": "a" * 64,
        "lineup_controls": {"bench_single_lineup": "paired_v3"},
        "fixtures": [{"gw": 1, "fixture": f, "home_code": 105, "away_code": 106} for f in (1, 2)],
        "weeks": [{"gw": 1, "code": 11, "team_code": 105, "fixtures": [1, 2]}],
        "legs": [
            {
                "fixture": f,
                "gw": 1,
                "code": 11,
                "team_code": 105,
                "home": True,
                "variants": {
                    "paired_v3": _arm(50, 25, 50, 4000),
                    "bench_single_lineup": _arm(75, 25, 75, 6000),
                    "hypothetical_return": _arm(100, 0, 100, 9000),
                },
            }
            for f in (1, 2)
        ],
    }


def _save(tmp_path: Path, report: Row) -> Path:
    path = tmp_path / "minutes.json"
    run_id = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
    path.write_text(json.dumps(dict(report, run_id=run_id, created_at=DEADLINE.isoformat())))
    return path


def test_pending_does_not_turn_a_missing_double_into_a_zero(tmp_path: Path) -> None:
    report = _save(tmp_path, _report())
    output = tmp_path / "pending.json"
    main(["--report", str(report), "--output", str(output)])
    result = json.loads(output.read_bytes())
    (week,) = result["weeks"]
    assert week["status"] == "pending"
    assert week["scheduled"] == 2 and week["scored"] == 0
    assert week["metrics"] is None
    assert week["mean_abs_minutes_change"] == 20
    with pytest.raises(FileExistsError):
        main(["--report", str(report), "--output", str(output)])


def _pooled(path: Path) -> Row:
    x = json.loads(path.read_bytes())
    x.pop("created_at")
    x.pop("run_id")
    x["version"] = "comet_v3.1_forward_pool_1"
    x["lineup_controls"]["pool_lineup"] = "paired_v3"
    x["forward_controls"] = {"pool_lineup": "bench_single_lineup"}
    for leg in x["legs"]:
        leg["variants"]["pool_lineup"] = _arm(50, 0, 50, 3000)
    return x


def test_pool_compares_both_original_controls_at_fixed_availability(complete: Row) -> None:
    path = complete["report"]
    _save(path.parent, _pooled(path))
    (week,) = review(**complete)["weeks"]
    assert week["mean_abs_pool_vs_xi_minutes"] == 30
    assert week["metrics"]["pool_lineup"]["start_brier"] == 0.25
    assert week["metrics"]["pool_minus_xi"]["start_brier"] == 0.1875
    assert week["metrics"]["pool_minus_v3"]["start_brier"] == 0.0
    assert week["metrics"]["change"]["start_brier"] == -0.1875


@pytest.mark.parametrize("fault", ["control", "role", "missing"])
def test_reject_mislabeled_or_missing_pool_controls(tmp_path: Path, fault: str) -> None:
    x = _pooled(_save(tmp_path, _report()))
    if fault == "control":
        x["forward_controls"]["pool_lineup"] = "timed_lineup"
    elif fault == "role":
        x["legs"][1]["variants"]["pool_lineup"]["source"] = "if_fit_after_notice"
    else:
        x["legs"][0]["variants"].pop("pool_lineup")
    with pytest.raises(ValueError, match=r"pool|availability"):
        review(_save(tmp_path, x))


def test_report_must_retain_original_digest(tmp_path: Path) -> None:
    path = _save(tmp_path, _report())
    path.write_text(path.read_text().replace('"minutes": 40.0', '"minutes": 0.0'))
    with pytest.raises(ValueError, match="digest"):
        review(path)


@pytest.mark.parametrize(
    "fault", ["duplicate", "incomplete", "unpaired", "invalid", "scenario", "horizon", "sixty"]
)
def test_reject_unpaired_or_incoherent_data(tmp_path: Path, fault: str) -> None:
    x = _report()
    arm = x["legs"][0]["variants"]["bench_single_lineup"]
    if fault == "duplicate":
        x["legs"].append(x["legs"][0])
    elif fault == "incomplete":
        x["legs"].pop()
    elif fault == "unpaired":
        arm["counts"]["available_trials"] -= 1
    elif fault == "invalid":
        arm["decision"]["p60"] = 1.5
    elif fault == "horizon":
        x["gw_to"] = 2
    elif fault == "sixty":
        # 75 simulated appearances of 60+ minutes cannot fit into 4,000 total minutes.
        arm["decision"]["minutes"] = 40
        arm["counts"]["total_minutes"] = 4000
    else:
        arm["source"] = "after_return"
    with pytest.raises(ValueError, match=r"duplicate|population|paired|minute|availability"):
        review(_save(tmp_path, x))


@pytest.fixture
def complete(tmp_path: Path) -> Row:
    return _scoring_inputs(tmp_path)


def _scoring_inputs(tmp_path: Path, fault: str = "") -> Row:
    original = sources(tmp_path, fault=fault)
    bi, forecast = original["bi"], original["history"][1]
    report = _report()
    report.update(
        version="comet_v3.1_injury_returns_1",
        forecast_sha256=hashlib.sha256(forecast.read_bytes()).hexdigest(),
    )
    outcomes = [
        {
            "season": SEASON,
            "fixture": f,
            "gw": 1,
            "code": 11,
            "points_under_rules_2026_27": 0,
            "total_points_as_recorded": 0,
            "attached_at": CHECK,
        }
        for f in (1, 2)
    ]
    _rewrite_table(bi, "fact_finalized_player_fixture_outcome", outcomes)
    _rewrite_table(
        bi,
        "fact_player_fixture_actual",
        [
            dict(
                row,
                kickoff_time=k,
                was_home=True,
                team_id=5,
                team_code=105,
                opponent_team_id=6,
                minutes=m,
                starts=s,
            )
            for row, k, m, s in zip(
                outcomes, [KICKOFF_1, KICKOFF_2], [0, 60], [None, 1], strict=True
            )
        ],
    )
    return {
        "report": _save(tmp_path, report),
        "forecast": forecast,
        "bi": bi,
        "latest": original["forecast"],
        "database": original["database"],
    }


def test_finished_but_unchecked_week_keeps_both_methods_pending(tmp_path: Path) -> None:
    (week,) = review(**_scoring_inputs(tmp_path, "unchecked"))["weeks"]
    assert week["status"] == "pending" and week["metrics"] is None


def test_unrelated_checkpoint_is_refused_before_scoring(complete: Row) -> None:
    complete["database"] = complete["report"]
    with pytest.raises(ValueError, match="checkpoint"):
        review(**complete)


def test_zero_and_sixty_scored_on_identical_legs_with_missing_start(complete: Row) -> None:
    (week,) = review(**complete)["weeks"]
    assert week["scored"] == 2 and week["measured_starts"] == 1
    assert week["status"] == "complete"
    metrics = week["metrics"]
    assert metrics["paired_v3"]["minutes_mae"] == 30
    assert metrics["bench_single_lineup"]["minutes_mae"] == 30
    assert metrics["paired_v3"]["play_brier"] == 0.3125
    assert metrics["paired_v3"]["p60_brier"] == 0.25
    assert metrics["paired_v3"]["start_brier"] == 0.25
    assert metrics["bench_single_lineup"]["start_brier"] == 0.0625
    assert metrics["change"]["start_brier"] == -0.1875
    assert metrics["change"]["p60_brier"] == 0.0625
    assert "hypothetical_return" not in metrics


def _table(complete: Row, name: str) -> list[Row]:
    return pl.read_parquet(complete["bi"] / (name + ".parquet")).to_dicts()


def test_short_appearances_in_double_do_not_combine_to_sixty(complete: Row) -> None:
    name = "fact_player_fixture_actual"
    left, right = _table(complete, name)
    _rewrite_table(
        complete["bi"], name, [dict(left, minutes=1), dict(right, minutes=59, starts=None)]
    )
    (week,) = review(**complete)["weeks"]
    assert week["metrics"]["bench_single_lineup"]["p60_brier"] == 0.5625
    assert week["metrics"]["bench_single_lineup"]["start_brier"] is None
    assert week["metrics"]["change"]["start_brier"] is None


@pytest.mark.parametrize(
    "table",
    [
        "dim_gameweek",
        "dim_fixture",
        "fact_finalized_player_fixture_outcome",
        "fact_player_fixture_actual",
    ],
)
def test_incomplete_double_cannot_score_one_leg(complete: Row, table: str) -> None:
    rows = _table(complete, table)
    if table.startswith("dim_"):
        rows[-1]["finished"] = False
    else:
        rows.pop()
    _rewrite_table(complete["bi"], table, rows)
    (week,) = review(**complete)["weeks"]
    assert week["scored"] == 0 and week["metrics"] is None


@pytest.mark.parametrize(
    ("table", "key", "bad"),
    [
        ("dim_fixture", "away_team_code", 108),
        ("dim_fixture", "gw", 2),
        ("dim_gameweek", "deadline_time", AS_OF),
        ("fact_player_fixture_actual", "team_code", 106),
        ("fact_player_fixture_actual", "was_home", False),
        ("fact_player_fixture_actual", "minutes", -1),
        ("fact_player_fixture_actual", "starts", 2),
        ("fact_finalized_player_fixture_outcome", "attached_at", AS_OF),
        ("fact_finalized_player_fixture_outcome", "points_under_rules_2026_27", None),
    ],
)
def test_wrong_schedule_or_observation_cannot_score(
    complete: Row, table: str, key: str, bad: object
) -> None:
    rows = _table(complete, table)
    rows[0][key] = bad
    _rewrite_table(complete["bi"], table, rows)
    with pytest.raises(
        ValueError, match=r"fixture|schedule|observation|outcome|disagrees|deadline"
    ):
        review(**complete)


def test_cannot_pair_a_different_original_with_same_players(complete: Row) -> None:
    complete["forecast"] = complete["forecast"].parent / "0.jsonl"
    with pytest.raises(ValueError, match="artifact_sha256"):
        review(**complete)


def test_missing_one_source_cannot_score(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="both"):
        review(_save(tmp_path, _report()), bi=tmp_path)


def test_extra_ledger_fixture_for_same_player_changes_the_population(complete: Row) -> None:
    name = "fact_finalized_player_fixture_outcome"
    ledger = _table(complete, name)
    _rewrite_table(complete["bi"], name, [*ledger, dict(ledger[0], fixture=9)])
    with pytest.raises(ValueError, match="population"):
        review(**complete)


def test_both_original_availability_weights_must_match_even_when_zero(tmp_path: Path) -> None:
    report = _report()
    for leg in report["legs"]:
        for name in ("bench_single_lineup", "paired_v3"):
            arm = _arm(0, 0, 0, 0)
            arm["counts"]["available_trials"] = 0
            arm["availability"] = 0
            leg["variants"][name] = arm
    (week,) = review(_save(tmp_path, report))["weeks"]
    assert week["mean_abs_minutes_change"] == 0
    report["legs"][1]["variants"]["paired_v3"]["availability"] = 1
    with pytest.raises(ValueError, match="availability"):
        review(_save(tmp_path, report))
