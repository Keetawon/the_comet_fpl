"""Official scorer credits must stay separate from future attack estimates."""

from copy import deepcopy

import pytest
from scripts.v31_attack_review import player_tables, read_trial, reconcile

_KO = "2026-11-10T15:00:00+00:00"
_SIDES = [
    {
        "fixture": 7,
        "gw": 10,
        "home": True,
        "team_code": 4,
        "opponent_code": 3,
        "kickoff_time": _KO,
        "team_goals": 1,
        "player_goals": 0,
        "assists": 1,
        "opponent_own_goals": 1,
    },
    {
        "fixture": 7,
        "gw": 10,
        "home": False,
        "team_code": 3,
        "opponent_code": 4,
        "kickoff_time": _KO,
        "team_goals": 2,
        "player_goals": 2,
        "assists": 1,
        "opponent_own_goals": 0,
    },
]
_GAME = {
    "fixture": 7,
    "gw": 10,
    "home_code": 4,
    "away_code": 3,
    "kickoff_time": _KO,
    "team_h_score": 1,
    "team_a_score": 2,
    "finished": True,
    "sides": [
        {"side": "home", "team_code": 4, "baseline_goals": 0},
        {"side": "away", "team_code": 3, "baseline_goals": 1},
    ],
}


def test_scoreboard_own_goal_can_still_have_assist():
    rows = reconcile(_SIDES, [_GAME], 0.88, 0.66)
    assert rows[0]["assists"] == 1 and rows[0]["player_goals"] == 0
    assert rows[0]["assist_budget"] == pytest.approx(0.88)
    assert rows[1]["assist_budget"] == pytest.approx(1.54)
    assert _SIDES[0].get("assist_budget") is None


@pytest.mark.parametrize(
    ("k", "v"),
    [
        ("fixture", 8),
        ("gw", 13),
        ("home_code", 9),
        ("team_a_score", 3),
        ("kickoff_time", "2026-11-10T15:01:00Z"),
        ("finished", False),
    ],
)
def test_reject_changed_penalty_source(k, v):
    with pytest.raises(ValueError, match=r"missing scoreline|penalty evidence"):
        reconcile(_SIDES, [{**_GAME, k: v}], 0.88, 0.66)


@pytest.mark.parametrize("n", [None, 1, True, -1])
def test_unmeasured_or_impossible_penalty_is_never_zero_filled(n):
    game = deepcopy(_GAME)
    game["sides"][0]["baseline_goals"] = n
    with pytest.raises(ValueError, match="penalty evidence"):
        reconcile(_SIDES, [game], 0.88, 0.66)


def test_duplicate_or_partial_evidence():
    for games in ([], [_GAME, _GAME], [{**_GAME, "sides": _GAME["sides"][:1]}]):
        with pytest.raises(ValueError, match=r"missing scoreline|penalty side|penalty evidence"):
            reconcile(_SIDES, games, 0.88, 0.66)


def test_horizon_uses_expected_matches_instead_of_a_probability():
    leg = {
        "team_code": 1,
        "opponent_code": 2,
        "home": True,
        "code": 42,
        "name": "Example",
        "position": "MID",
        "availability": 0.75,
        "xp": 5,
        "minutes": 60,
        "decision": {
            "p_return": 0.6,
            "p_multi": 0.2,
            "p_goal": 0.4,
            "p_assist": 0.3,
            "goals": 0.5,
            "penalty_goals": 0.1,
            "assists": 0.35,
            "attack_points": 3.55,
        },
    }
    r = {
        "season": "2026-27",
        "teams": {"1": "ABC", "2": "XYZ"},
        "gw_from": 16,
        "gw_to": 17,
        "legs": [{**leg, "fixture": k + 100, "gw": k} for k in (16, 17)],
    }
    legs, totals = player_tables(r)
    assert legs[0]["p_return"] == 0.6
    assert totals[0]["return_weeks"] == pytest.approx(1.2)
    assert totals[0]["attack_points"] == pytest.approx(7.10)
    assert totals[0]["xp"] == 10
    r["legs"][1] = r["legs"][0]
    with pytest.raises(ValueError, match="one player leg"):
        player_tables(r)


def test_altered_trial_rejected(tmp_path):
    p = tmp_path / "r.json"
    p.write_text('{"trial_sha256":"123"}')
    with pytest.raises(ValueError, match="digest"):
        read_trial(p)


def test_matchups_use_mirrored_score_grid_and_preserve_player_probabilities():
    from scripts.v31_attack_review import matchups
    from scripts.v31_minutes_review import POOL

    grid = [[0.0] * 11 for _ in range(11)]
    grid[0][0], grid[3][1], grid[1][10] = 0.2, 0.7, 0.1
    evidence = {
        "fixture": 100,
        "gw": 16,
        "season": "2026-27",
        "home_code": 1,
        "away_code": 2,
        "version": "3.1",
        "engine": "football_engine_v3",
        "joint_grid": grid,
        "p_home_win": 0.7,
        "p_away_win": 0.1,
        "p_draw": 0.2,
        "tail_from": 10,
    }
    parent = {"fixtures": [{"fixture": 100, "variants": {POOL: {"score_evidence": evidence}}}]}
    legs = [
        {
            "season": "2026-27",
            "fixture": 100,
            "gw": 16,
            "code": k,
            "team_code": k,
            "opponent_code": 3 - k,
            "home": k == 1,
            "team": str(k),
            "opponent": str(3 - k),
            "name": "P" + str(k),
            "p_return": 0.25,
            "p_multi": 0.08,
        }
        for k in (1, 2)
    ]
    home, away = matchups(parent, legs)
    assert home["p_score_three"] == 0.7 and away["p_score_three"] == 0.1
    assert home["p_win"] == 0.7 and away["p_avoid_defeat"] == pytest.approx(0.3)
    assert home["p_score"] == away["p_score"] == pytest.approx(0.8)
    assert home["p_cs"] == away["p_cs"] == 0.2
    assert away["p_return"] == 0.25
    legs[0]["home"] = False
    with pytest.raises(ValueError, match="side"):
        matchups(parent, legs)
