"""Decision summaries must preserve the source and distinguish unsupported estimates."""

from copy import deepcopy

import pytest


def _report():
    def case(a, xp, minutes, source="original_bootstrap"):
        return {
            "source": source,
            "availability": a,
            "counts": {"available_trials": int(a * 100)},
            "conditional": {
                "xp": xp,
                "minutes": minutes,
                "p_start": 0.5,
                "p_sub": 0.3,
                "p60": 0.4,
                "p_play": 0.8,
            }
            if a
            else None,
            "decision": {
                "xp": a * xp,
                "minutes": a * minutes,
                "p60": 0.4 * a,
                "p_start": 0.5 * a,
                "p_play": 0.8 * a,
                "p_sub": 0.3 * a,
            },
        }

    trials = []
    roster = []
    for g, fixture in [(5, 50), (6, 61), (6, 62)]:
        for code in (100, 101):
            flag = 0 if code == 100 else 0.5
            control = case(flag, 6, 70)
            variants = {
                "v3": case(flag, 4, 56),
                "paired_v3": case(flag, 5, 60),
                "timed_lineup": case(flag, 5, 60),
                "bench_single_lineup": control,
            }
            for label, active in (
                ("if_fit_after_notice", g == 6),
                ("if_fit_one_later", fixture == 62),
            ):
                val = control
                if active:
                    if code == 100:
                        val = case(1, 3, 42, "bench_single_lineup_" + label)
                    else:
                        val = case(0.5, 4, 48)
                variants["bench_single_lineup_" + label] = val
                variants["timed_lineup_" + label] = val if active else variants["timed_lineup"]
            trials.append(
                {
                    "gw": g,
                    "code": code,
                    "fixture": fixture,
                    "team_code": 1,
                    "home": True,
                    "audit": {
                        "league_date": "2026-12-27" if fixture == 62 else "2026-12-26",
                        "kickoff": "2026-12-27T14:00:00Z"
                        if fixture == 62
                        else "2026-12-26T14:00:00Z",
                        "opponent_code": 2,
                        "date_relation": "after",
                    },
                    "variants": variants,
                }
            )
            if fixture != 62:
                roster.append(
                    {
                        "gw": g,
                        "code": code,
                        "team_code": 1,
                        "position": "MID",
                        "name": "T" + str(code),
                        "fixtures": [50] if g == 5 else [61, 62],
                        "audit": {
                            "availability_status": "d" if flag else "i",
                            "notice_date": None if flag else "2026-12-24",
                            "notice_kind": None if flag else "injury",
                        },
                    }
                )
    return {
        "weeks": roster,
        "legs": trials,
        "gw_from": 5,
        "gw_to": 6,
        "teams": {"1": "AAA", "2": "BBB"},
        "injury_screen": {"100": "included"},
        "version": "comet_v3.1_injury_returns_1",
        "run_id": "example",
        "season": "2026-27",
        "as_of": "2026-12-17T01:00:00Z",
        "injury_return": "all",
        "scenarios": {
            "if_fit_after_notice": [[61, 100], [62, 100]],
            "if_fit_one_later": [[62, 100]],
        },
    }


def test_later_summary_keeps_doubles_and_excludes_opening_gw():
    from scripts import v31_return_review as review

    orig = _report()
    rows, legs = review.summarize(orig)
    assert len(legs) == 6
    a, b = sorted(rows, key=lambda r: r["code"])
    assert a["later_fixtures"] == 2
    assert a["baseline_xp"] == 0
    assert a["conditional_xp"] is None
    assert a["early_xp"] == 6
    assert a["late_minutes"] == 42
    assert a["early_starts"] == 1
    assert b["baseline_xp"] == 6
    assert b["conditional_xp"] == 12
    assert b["early_xp"] == 4
    assert b["late_xp"] == 5
    assert b["early_minutes"] == 48
    assert b["early_fixtures_changed"] == 0


def test_isolate_the_forward_rules_effect_from_the_players_return():
    from scripts import v31_return_review as review

    _, teammate = sorted(review.summarize(_report())[0], key=lambda r: r["code"])
    # Over two legs the teammate drops from 70 to 48 minutes. The prior XI
    # dropped from 60 to 48. Only the extra ten depend on the forward rules.
    assert teammate["early_delta_minutes"] == -22
    assert teammate["early_prior_xi_delta_minutes"] == -12
    assert teammate["early_forward_rule_delta_minutes"] == -10
    assert teammate["late_forward_rule_delta_minutes"] == -5
    assert teammate["early_forward_rule_delta_xp"] == -1


def test_pool_return_has_its_own_control_and_isolates_interaction_in_a_double():
    from scripts import v31_return_review as review

    data = _report()
    data["version"] = "comet_v3.1_forward_pool_1"
    for leg in data["legs"]:
        for name, arm in list(leg["variants"].items()):
            if name.startswith("bench_single_lineup"):
                pool = deepcopy(arm)
                pool["source"] = arm["source"].replace("bench_single_lineup", "pool_lineup")
                if leg["code"] == 101 and leg["gw"] == 6:
                    pool["decision"]["minutes"] = 31 if name == "bench_single_lineup" else 29
                leg["variants"][name.replace("bench_single_lineup", "pool_lineup")] = pool
    _, teammate = sorted(review.summarize(data)[0], key=lambda r: r["code"])
    assert teammate["pool_baseline_minutes"] == 62
    assert teammate["pool_early_minutes"] == 58
    assert teammate["pool_early_delta_minutes"] == -4
    assert teammate["early_delta_minutes"] == -22
    assert teammate["early_pool_interaction_minutes"] == 18
    data["legs"][0]["variants"]["pool_lineup_if_fit_after_notice"]["availability"] = 1
    with pytest.raises(ValueError, match="pool"):
        review.summarize(data)


def test_unused_return_window_keeps_original_lineup_not_an_unavailable_value():
    from scripts import v31_return_review as review

    data = _report()
    data["scenarios"].pop("if_fit_one_later")
    for leg in data["legs"]:
        leg["variants"].pop("bench_single_lineup_if_fit_one_later")
    data["scenarios"]["if_fit_after_notice"] = [[62, 100]]
    for leg in data["legs"]:
        if leg["fixture"] == 61:
            leg["variants"]["timed_lineup_if_fit_after_notice"] = leg["variants"]["timed_lineup"]
            leg["variants"]["bench_single_lineup_if_fit_after_notice"] = leg["variants"][
                "bench_single_lineup"
            ]
            leg["audit"]["date_relation"] = "on"
    rows, _ = review.summarize(data)
    assert all(r["late_xp"] == r["baseline_xp"] for r in rows)


@pytest.mark.parametrize("fault", ["drift", "missing_leg", "opening", "mislabel", "late_only"])
def test_review_fails_closed_on_inconsistent_control_or_return(fault):
    from scripts import v31_return_review as review

    data = deepcopy(_report())
    if fault == "drift":
        data["legs"][0]["variants"]["bench_single_lineup_if_fit_after_notice"] = data["legs"][-2][
            "variants"
        ]["bench_single_lineup_if_fit_after_notice"]
    elif fault == "missing_leg":
        data["legs"].pop()
    elif fault == "opening":
        data["scenarios"]["if_fit_after_notice"].append([50, 100])
    elif fault == "mislabel":
        data["legs"][2]["variants"]["bench_single_lineup_if_fit_after_notice"]["source"] = (
            "original_bootstrap"
        )
    else:
        data["scenarios"]["if_fit_one_later"].append([61, 100])
    with pytest.raises(ValueError, match=r"return|control|scenario"):
        review.summarize(data)
