"""Preserve all players, including zeroes, at each comparison horizon."""

import pytest
from scripts.v31_assist_review import read_result, tables


def _trial():
    legs = []
    for gw in (16, 17):
        for code in (1, 2):
            control = {
                "xp": 1.0,
                "assists": 0.5,
                "p_assist": 0.4,
                "p_return": 0.7,
                "p_multi": 0.1,
                "assist_count": 4,
            }
            move = 1 if code == 1 else -1
            alt = {**control, "xp": 1 + move * 0.01, "assist_count_shift": move}
            legs.append(
                {
                    "gw": gw,
                    "code": code,
                    "name": str(code),
                    "team_code": 1,
                    "opponent_code": 2,
                    "position": "FWD",
                    "fixture": gw * 10,
                    "home": True,
                    "availability": 1.0,
                    "minutes": 72.0,
                    "control": control,
                    "xa": alt,
                    "minutes_prior": {**alt, "xp": 1 - move * 0.01},
                }
            )
    return {
        "season": "2026-27",
        "gw_from": 16,
        "gw_to": 17,
        "teams": {"1": "ONE", "2": "TWO"},
        "legs": legs,
        "events": {"assists": 16},
        "settings": {"replicates": 8},
    }


def test_ties_totals_and_joint_shares():
    legs, totals, shares = tables(_trial())
    assert len(legs) == 4
    assert totals[0]["control_rank"] == 1 and totals[0]["minutes_prior_rank"] == 2
    assert totals[0]["xa_return_weeks"] == 1.4
    assert totals[0]["xa_xp"] == pytest.approx(2.02)
    assert shares["FWD"]["xa"] == shares["FWD"]["control"] == 1


def test_reject_double_or_incomplete_player_weeks():
    r = _trial()
    r["legs"][2]["gw"] = 16
    with pytest.raises(ValueError, match="week"):
        tables(r)


def test_reject_altered_trial(tmp_path):
    p = tmp_path / "trial.json"
    p.write_text('{"trial_sha256":"changed"}')
    with pytest.raises(ValueError, match="digest"):
        read_result(p)
