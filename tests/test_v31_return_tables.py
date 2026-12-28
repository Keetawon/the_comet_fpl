"""Protect interpretation of on-day cases, blanks and joint changes."""

import pytest
from scripts.v31_return_tables import tables


def _case():
    def leg(fixture, relation):
        offset = {"before": -1, "on": 0, "after": 1}[relation]
        day = f"2026-12-{25 + offset}"
        variants = {}
        for name in ("original", "after", "inclusive", "role"):
            active = name != "original" and (offset > 0 or (offset == 0 and name != "after"))
            delta = 1 if active and name == "role" else 0
            values = {
                "minutes": 30 + delta,
                "p_start": 0.3,
                "p_play": 0.5,
                "p60": 0.2,
                "p_sub": 0.2,
                "xp": 2 + delta,
            }
            variants[name] = {
                "decision": {k: v * active for k, v in values.items()},
                "availability": float(active),
                "counts": {"available_trials": 100 if active else 0},
                "conditional": values if active else None,
            }
        return {
            "fixture": fixture,
            "gw": 17,
            "code": 7,
            "team_code": 1,
            "home": True,
            "audit": {
                "league_date": day,
                "date_relation": relation,
                "opponent_code": 2,
                "kickoff": day + "T10:00:00Z",
            },
            "variants": variants,
        }

    return {
        "gw_from": 16,
        "teams": {"1": "AAA", "2": "BBB"},
        "draws": 100,
        "preinjury": {
            "players": {
                "7": {
                    "reason": "supported",
                    "starts": 2,
                    "minutes": [78, 70, 22],
                    "club_code": 1,
                    "fixtures": [1, 2, 3],
                }
            }
        },
        "weeks": [
            {
                "gw": 17,
                "code": 7,
                "name": "Seven",
                "position": "MID",
                "audit": {"notice_date": "2026-12-25"},
                "fixtures": [22, 23],
            }
        ],
        "interventions": {"on_date": [[22, 7]], "role": [[22, 7], [23, 7]]},
        "legs": [leg(22, "on"), leg(23, "after")],
    }


def test_support_and_totals_are_per_fixture():
    legs, players = tables(_case())
    assert [leg["fixture"] for leg in legs] == [22, 23]
    assert legs[0]["after_minutes"] is None
    assert legs[0]["role_minutes"] == 31
    assert legs[1]["after_minutes"] == 30
    assert legs[1]["role_p_start"] == 0.3
    assert players[0]["after_xp"] == 2
    assert players[0]["inclusive_xp"] == 4
    assert players[0]["role_xp"] == 6
    assert players[0]["role_starts"] == pytest.approx(0.6)


@pytest.mark.parametrize("issue", ["day", "unsupported", "missing", "double", "trials", "opening"])
def test_inconsistent_legs_fail_closed(issue):
    r = _case()
    if issue == "day":
        r["legs"][0]["audit"]["league_date"] = "2026-12-24"
    if issue == "unsupported":
        r["preinjury"]["players"]["7"]["reason"] = "missing_gw"
    if issue == "missing":
        r["legs"].pop()
    if issue == "double":
        r["legs"].append(r["legs"][0])
    if issue == "trials":
        r["legs"][0]["variants"]["role"]["counts"]["available_trials"] = 0
    if issue == "opening":
        r["interventions"]["on_date"].append([1, 7])
    with pytest.raises(ValueError, match="trial"):
        tables(r)
