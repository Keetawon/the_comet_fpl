"""Link the earlier descriptive cohort to later scenarios without altering any trials."""

import csv
import json
from copy import deepcopy

import pytest

from tests.test_v31_injury_coverage import _capture
from tests.test_v31_recovery import _day
from tests.test_v31_return_review import _report


def _pool():
    report = _report()
    report.update(version="comet_v3.1_forward_pool_1", draws=100, gw_from=16, gw_to=17)
    for row in [*report["legs"], *report["weeks"]]:
        row["gw"] += 11
    for leg in report["legs"]:
        for k, arm in list(leg["variants"].items()):
            if not k.startswith("bench_single_lineup"):
                continue
            v = deepcopy(arm)
            v["source"] = arm["source"].replace("bench_single_lineup", "pool_lineup")
            v["counts"].update(
                draws=100, starts=50, sub_appearances=30, sixty_plus=40, total_minutes=4200
            )
            leg["variants"][k.replace("bench_single_lineup", "pool_lineup")] = v
    return report


def test_later_cases_exclude_own_history_and_keep_legs_separate():
    from scripts.v31_recovery_review import cases

    history = [
        {
            "code": c,
            "band": "days_1_7",
            "minutes": m,
            "started": bool(m),
            "sub": False,
            "sixty": bool(m),
            "listed": True,
            "at_previous_minutes": None,
        }
        for c, m in [(100, 90), (200, 0)]
    ]
    report = _pool()
    saved = deepcopy(report)
    rows = cases(report, history)
    assert saved == report
    assert [(r["gw"], r["fixture"]) for r in rows] == [(17, 61), (17, 62)]
    for row in rows:
        assert row["reference_n"] == 1
        assert row["reference_played"] == 0
        assert row["if_fit_p_play"] == 0.8
        assert row["if_fit_minutes"] == 42
        assert row["scenario"] == "joint"
        assert row["if_fit_trials"] == 100
        assert "xp" not in row
    assert cases(report, [])[0]["reference_played"] is None


@pytest.mark.parametrize(
    "defect", ["draws", "cutoff", "time", "day", "counts", "conditional", "version"]
)
def test_mismatched_replays_rejected(defect):
    from scripts.v31_recovery_review import cases

    r = _pool()
    leg = r["legs"][2]
    arm = leg["variants"]["pool_lineup_if_fit_after_notice"]
    if defect == "draws":
        r["draws"] = 99
    elif defect == "cutoff":
        r["as_of"] = "2026-12-11T00:00:00Z"
    elif defect == "time":
        leg["audit"]["kickoff"] = "2026-12-27T14:00:00Z"
    elif defect == "day":
        leg["audit"]["date_relation"] = "same_day"
    elif defect == "counts":
        arm["counts"]["starts"] = 1
    elif defect == "conditional":
        arm["conditional"]["p_start"] = 0.3
    elif defect == "version":
        r["version"] = "comet_v3.1_injury_returns_1"
    with pytest.raises(ValueError, match=r"trial|later GW|mismatch|counts|conditional|return"):
        cases(r, [])


def test_no_eligible_trial_does_not_mean_zero_minutes():
    from scripts.v31_recovery_review import cases

    r = _pool()
    r["scenarios"] = {"if_fit_after_notice": [[62, 100]]}
    for w in r["weeks"]:
        if w["code"] == 100:
            w["audit"]["notice_date"] = "2026-12-26"
    leg = r["legs"][2]
    leg["audit"]["date_relation"] = "on"
    for k in ("pool_lineup", "bench_single_lineup", "timed_lineup"):
        leg["variants"][k + "_if_fit_after_notice"] = leg["variants"][k]
    rows = cases(r, [])
    assert rows[0]["band"] == "same_day"
    assert rows[0]["if_fit_trials"] == 0
    assert rows[0]["if_fit_minutes"] is None
    assert rows[1]["if_fit_minutes"] == 42


def test_descriptive_export_retains_censoring_and_wont_overwrite(tmp_path):
    from scripts.v31_recovery_review import main

    _day(tmp_path, 3, 1, [(2, 2, 12, 14)], until="10 Aug")
    _capture(tmp_path, 9, 2, 10, status="a", chance=None, stamp=None)
    _capture(tmp_path, 14, 3, 15, status="a", chance=None, stamp=None)
    out = tmp_path / "result"
    history = tmp_path / "history"
    history.mkdir()
    args = ["--daily", str(tmp_path), "--history", str(history), "--output-dir", str(out)]
    main(args)
    s = json.loads((out / "summary.json").read_bytes())
    assert s["bands"]["days_1_7"]["played"]["rate"] is None
    assert s["bands"]["days_1_7"]["listed"]["count"] == 1
    with (out / "observations.csv").open(encoding="utf-8-sig", newline="") as f:
        assert next(csv.DictReader(f))["reason"] == "no_final_history"
    assert not (out / "cases.csv").exists()
    with pytest.raises(FileExistsError):
        main(args)
