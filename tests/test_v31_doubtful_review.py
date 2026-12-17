"""Doubtful-zero reporting keeps unsupported estimates and scenarios distinct."""

import pytest
from scripts.v31_doubtful_review import tables


def _leg(f, g, active):
    def arm(xp):
        values = {"xp": xp, "p_start": 0.5, "p_sub": 0.2, "p_play": 0.7, "p60": 0.45, "minutes": 48}
        return {
            "availability": float(active),
            "counts": {"available_trials": 100 if active else 0},
            "conditional": values if active else None,
            "decision": {k: v if active else 0 for k, v in values.items()},
        }

    return {
        "fixture": f,
        "gw": g,
        "code": 1,
        "home": True,
        "team_code": 4,
        "audit": {"opponent_code": 5, "league_date": "2026-12-23" if active else "2026-12-19"},
        "variants": {
            k: arm(i) for i, k in enumerate(("inclusive", "weight", "absence", "full", "role"), 1)
        },
    }


def _sample():
    entries = [_leg(9, 16, False), _leg(10, 17, False), _leg(11, 17, True), _leg(12, 18, True)]
    return {
        "legs": entries,
        "gw_from": 16,
        "draws": 100,
        "teams": {"4": "ABC", "5": "DEF"},
        "weeks": [
            {
                "gw": g,
                "code": 1,
                "name": "Test",
                "fixtures": fs,
                "audit": {"notice_date": "2026-12-23"},
            }
            for g, fs in [(16, [9]), (17, [10, 11]), (18, [12]), (19, [])]
        ],
        "evidence": {"players": {"1": {"reason": "linked", "fixtures": [6], "club_code": 4}}},
        "linked_legs": [[11, 1], [12, 1]],
    }


def test_totals_include_zeros_and_exclude_opening_week():
    fixtures, totals = tables(_sample())
    assert len(fixtures) == 3
    assert fixtures[0]["inclusive_p_start"] is None
    assert fixtures[1]["absence_xp"] == 3
    assert totals[0]["absence_xp"] == 6
    assert totals[0]["inclusive_starts"] == 1
    assert totals[0]["role_xp"] == 10


@pytest.mark.parametrize(
    "issue", ["duplicate", "missing", "unknown", "trial_count", "opening", "club", "flag"]
)
def test_inconsistent_tables_stop(issue):
    r = _sample()
    if issue == "duplicate":
        r["legs"].append(r["legs"][-1])
    if issue == "missing":
        r["legs"].pop()
    if issue == "unknown":
        r["linked_legs"].pop()
    if issue == "trial_count":
        r["legs"][-1]["variants"]["weight"]["counts"]["available_trials"] = 1
    if issue == "opening":
        r["linked_legs"].append([9, 1])
    if issue == "club":
        r["legs"][-1]["team_code"] = 5
    if issue == "flag":
        r["legs"][1]["variants"]["full"]["availability"] = 1.0
    with pytest.raises(ValueError, match="trial"):
        tables(r)
