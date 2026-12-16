"""Synthetic final outcomes. These fixtures never enter a ledger."""

import math
from copy import deepcopy

import pytest

from fpl.validate.v31_matchup_scores import FinalFixture, FinalPlayer, score_matchups

_WEEK = {"season": "2026-27", "gw": 17, "fixture": 77, "final": True}
_MATCH = FinalFixture(**_WEEK, home_code=12, away_code=13, home_goals=3, away_goals=1)
_GK = FinalPlayer(**_WEEK, code=1, team_code=12, points=-1)
_MID = FinalPlayer(**_WEEK, code=2, team_code=13, points=12)


def _variant(grid):
    return {name: deepcopy(grid) for name in ("v3", "paired_v3", "venue", "matchup", "exposure")}


def _report():
    grid = [[0.0] * 11 for _ in range(11)]
    grid[3][1] = grid[0][0] = 0.5
    return {
        "season": "2026-27",
        "gw": 17,
        "research": True,
        "fixtures": [
            {
                "fixture": 77,
                "home_code": 12,
                "away_code": 13,
                "variants": _variant({"joint_grid": grid}),
            }
        ],
        "players": [
            {
                "fixture": 77,
                "code": p.code,
                "team_code": p.team_code,
                "position": pos,
                "variants": _variant({"decision_pmf": [0.8] + [0.0] * 9 + [0.2]}),
            }
            for p, pos in [(_GK, "GK"), (_MID, "MID")]
        ],
    }


def test_scores_both_sides_and_uses_real_points_outside_support():
    report = _report()
    report["players"][0]["variants"]["exposure"]["decision_pmf"] = [1.0] + [0.0] * 10
    result = score_matchups(report, [_MATCH], [_MID, _GK])
    baseline = result["variants"]["v3"]
    team = baseline["team"]
    assert team["joint_log"] == pytest.approx(math.log(2))
    assert team["goals_3_brier"] == 0.125
    assert team["margin_3_brier"] == 0.0
    assert team["nonloss_brier"] == 0.125
    assert team["clean_sheet_brier"] == 0.25
    assert team["wdl_brier"] == 0.5
    assert team["goal_rps"] == 0.5
    assert baseline["by_position"]["GK"]["crps"] == pytest.approx(1 + 10 * 0.2**2)
    assert baseline["by_position"]["MID"]["crps"] == pytest.approx(2 + 10 * 0.8**2)
    assert baseline["players"]["crps"] == pytest.approx(4.9)
    assert baseline["players"]["mae"] == pytest.approx(6.5)
    assert baseline["players"]["haul_brier"] == pytest.approx(0.34)
    assert result["variants"]["exposure"]["by_position"]["GK"]["crps"] == 1.0


def test_top_codes_only_the_joint_cell_and_scores_all_legs():
    report = _report()
    for variant in report["fixtures"][0]["variants"].values():
        variant["joint_grid"][10][1] = variant["joint_grid"][3][1]
        variant["joint_grid"][3][1] = 0.0
    second = _report()
    for kind in ("fixtures", "players"):
        report[kind].extend({**r, "fixture": 78} for r in second[kind])
    scores = score_matchups(
        report,
        [_MATCH.model_copy(update={"home_goals": 12}), _MATCH.model_copy(update={"fixture": 78})],
        [_GK, _MID, *(p.model_copy(update={"fixture": 78}) for p in [_GK, _MID])],
    )
    assert scores["fixtures"] == 2
    assert scores["players"] == 4
    assert scores["variants"]["venue"]["team"]["joint_log"] == pytest.approx(math.log(2))


@pytest.mark.parametrize(
    ("fixtures", "players"),
    [
        ([_MATCH, _MATCH], [_GK, _MID]),
        ([_MATCH], [_GK]),
        ([_MATCH], [_GK, _GK, _MID]),
        ([_MATCH.model_copy(update={"final": False})], [_GK, _MID]),
        ([_MATCH.model_copy(update={"gw": 18})], [_GK, _MID]),
        ([_MATCH.model_copy(update={"home_code": 13, "away_code": 12})], [_GK, _MID]),
        ([_MATCH], [_GK.model_copy(update={"team_code": 13}), _MID]),
        ([_MATCH], [_GK.model_copy(update={"final": False}), _MID]),
        ([_MATCH], [_GK.model_copy(update={"season": "2025-26"}), _MID]),
    ],
)
def test_rejects_incomplete_unpaired_or_misaligned_outcomes(fixtures, players):
    with pytest.raises(ValueError, match=r"outcomes|inconsistent"):
        score_matchups(_report(), fixtures, players)


@pytest.mark.parametrize("value", [True, -0.1, math.nan, math.inf, 0.8])
def test_bad_grid_is_rejected_across_the_report(value):
    report = _report()
    report["fixtures"][0]["variants"]["venue"]["joint_grid"][0][0] = value
    with pytest.raises(ValueError, match=r"joint_grid|sum to one"):
        score_matchups(report, [_MATCH], [_GK, _MID])


def test_partial_reports_malformed_pmfs_and_cross_club_players_fail_closed():
    report = _report()
    report["players"].append(report["players"][0])
    with pytest.raises(ValueError, match="duplicate"):
        score_matchups(report, [_MATCH], [_GK, _MID])
    report = _report()
    report["players"][0]["variants"]["exposure"]["decision_pmf"] = [0.1] * 9
    with pytest.raises(ValueError, match="inconsistent player"):
        score_matchups(report, [_MATCH], [_GK, _MID])
    report = _report()
    report["players"][0]["team_code"] = 99
    with pytest.raises(ValueError, match="inconsistent player"):
        score_matchups(report, [_MATCH], [_GK.model_copy(update={"team_code": 99}), _MID])
    report = _report()
    del report["players"][0]["variants"]["matchup"]
    with pytest.raises(ValueError, match="inconsistent player"):
        score_matchups(report, [_MATCH], [_GK, _MID])


def test_same_length_bad_pmf_and_different_exposure_grid_fail_closed():
    report = _report()
    report["players"][1]["variants"]["matchup"]["decision_pmf"][0] = 0.1
    with pytest.raises(ValueError, match="sum to one"):
        score_matchups(report, [_MATCH], [_GK, _MID])
    report = _report()
    grid = report["fixtures"][0]["variants"]["exposure"]["joint_grid"]
    grid[0][0], grid[3][1] = 0.8, 0.2
    with pytest.raises(ValueError, match="inconsistent fixture"):
        score_matchups(report, [_MATCH], [_GK, _MID])


def test_outcomes_revalidate_even_if_caller_bypassed_strict_construction():
    with pytest.raises(ValueError, match="bool_type"):
        score_matchups(_report(), [_MATCH.model_copy(update={"final": 1})], [_GK, _MID])
