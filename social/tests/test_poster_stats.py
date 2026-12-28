"""Synthetic partial windows and one historical replay of actual normalized evidence."""

from copy import deepcopy

import pytest

from comet_social import demo
from comet_social.poster_stats import comparison, recent_form


@pytest.fixture
def fixture():
    return next(m for m in demo.sample() if m["fixture"] == 168)


def test_form_uses_only_recent_team_matches_in_chronological_order():
    m = next(m for m in demo.sample() if m["fixture"] == 164)
    original = deepcopy(m)
    assert recent_form(m["home"], 164) == ("D", "L", "D", "L", "L")
    assert recent_form(m["away"], 164) == ("L", "L", "W", "D", "D")
    assert m == original
    m["away"]["form"]["xg_n"] = 4
    assert comparison(m) is None and recent_form(m["away"], 164) == tuple("LLWDD")
    del m["away"]["form"]["results"]
    assert recent_form(m["away"], 164) == ()
    del m["home"]["form"]
    assert recent_form(m["home"], 164) == ()


def test_short_season_form_keeps_actual_count_without_padding_or_guessing():
    team = {
        "form": dict(played=2, provisional=1, fixtures=[9, 3], results=["D", "L"]),
        "history": [
            dict(fixture=9, provisional=False),
            dict(fixture=3, provisional=True, goals_for=0, goals_against=1),
        ],
    }
    assert recent_form(team, 10) == ("D", "L")
    del team["history"]
    assert recent_form(team, 10) == ("D", "L")
    assert recent_form({"form": {"played": 0, "results": []}}, 10) == ()


@pytest.mark.parametrize(
    "patch",
    [
        {"results": "LLWLL"},
        {"results": ["L", "W"]},
        {"results": ["L", "L", "W", "L", "?"]},
        {"results": ["W", "L", "L", "L", "L"]},
        {"w": 2},
        {"d": False},
        {"provisional": 1},
        {"fixtures": [118, 129, 137, 144, 168]},
        {"fixtures": [118, 129, 137, 144, 144]},
        {"fixtures": [118, 129, 137, 151, 144]},
    ],
)
def test_form_rejects_invalid_or_misordered_results(fixture, patch):
    fixture["home"]["form"].update(patch)
    with pytest.raises(ValueError):
        recent_form(fixture["home"], 168)


def test_form_rejects_out_of_order_score_history(fixture):
    team = fixture["home"]
    team["history"][-1]["kickoff_time"] = team["history"][-3]["kickoff_time"]
    with pytest.raises(ValueError, match="chronological"):
        recent_form(team, 168)


def test_uses_published_measured_averages_not_forecasts(fixture):
    original = deepcopy(fixture)
    c = comparison(fixture)
    assert c.home.played == c.away.played == 5
    assert c.home.xg == pytest.approx(11.72 / 5)
    assert c.home.xgc == pytest.approx(8.63 / 5)
    assert c.away.xg == pytest.approx(8.90 / 5)
    assert c.away.xgc == pytest.approx(7.79 / 5)
    assert not c.provisional and not c.provisional_label
    assert c.label == "เฉลี่ยต่อเกม • 5 นัดหลังในลีก"
    assert fixture == original
    fixture["home"].update(goals=9, goals_against=0, cs=1)
    assert comparison(fixture) == c


def test_short_season_measured_zero_and_provisional_count(fixture):
    h = fixture["home"]
    h["history"] = h["history"][-2:]
    h["history"][-1]["provisional"] = True
    h["form"] = dict(
        fixtures=[r["fixture"] for r in h["history"]],
        played=2,
        provisional=1,
        xg=0,
        xg_avg=0,
        xg_n=2,
        xgc=3.8,
        xgc_avg=1.9,
        xgc_n=2,
    )
    c = comparison(fixture)
    assert c.home.xg == 0 and c.home.xgc == 1.9
    assert c.home.played == 2 and c.away.played == 5
    assert "MUN 2 นัด" in c.label and "NFO 5 นัด" in c.label
    assert c.provisional == c.home.provisional == 1
    assert c.provisional_label == "รวมผลเบื้องต้น • MUN 1 นัด"


@pytest.mark.parametrize(
    "patch",
    [
        {"xg_n": 4},
        {"xgc_n": 4},
        {"xg_avg": None},
        {"xgc": None},
        {"fixtures": None},
        {"provisional": None},
        {"played": 0},
    ],
)
def test_incomplete_windows_are_omitted_as_one_comparison(fixture, patch):
    fixture["away"]["form"].update(patch)
    assert comparison(fixture) is None
    # A complete season or venue-specific window is no substitute for the intended window.
    del fixture["away"]["form"]
    assert comparison(fixture) is None


@pytest.mark.parametrize(
    "patch",
    [
        {"xg_n": 6},
        {"xgc_n": False},
        {"xg_avg": 11.72},
        {"xgc_avg": float("nan")},
        {"xg": float("inf")},
        {"xgc": -1},
        {"played": True},
        {"played": 6},
        {"provisional": 6},
        {"provisional": 1},
        {"fixtures": [10, 11, 12, 13, 13]},
        {"fixtures": [10, 11, 12, 13, 168]},
        {"fixtures": [10, 11, 12, 13, 14]},
    ],
)
def test_contradictory_claims_fail_before_display(fixture, patch):
    fixture["home"]["form"].update(patch)
    with pytest.raises(ValueError):
        comparison(fixture)
