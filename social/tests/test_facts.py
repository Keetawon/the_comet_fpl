"""Two fictional clubs. Synthetic envelopes exercise the selection layer only."""

from copy import deepcopy
from datetime import timedelta

import pytest

from comet_social import facts
from comet_social.sources import instant, utc

NOW = instant("2026-12-25T10:00:00Z")
STAMP = utc(NOW - timedelta(minutes=10))
KICKOFF = utc(NOW + timedelta(hours=2))
SEASON = "2026-27"


@pytest.fixture
def inputs():
    meta = dict(season=SEASON, run_id="primary-a", as_of=STAMP, gw_from=17, gw_to=21)
    base = dict(season=SEASON, run_id="primary-a", as_of=STAMP)
    schedule = []
    forecasts = []
    players = []
    live = []
    for i in [0, 1]:
        code = 100 + i
        leg = dict(
            fixture=16, gw=17, opponent_team_code=101 - i, was_home=i == 0, kickoff_time=KICKOFF
        )
        schedule.append(dict(season=SEASON, team_code=code, fixtures=[leg]))
        forecasts.append(
            dict(
                **base,
                team_code=code,
                fixtures=[
                    dict(
                        **leg,
                        lambda_for=1 + i,
                        lambda_against=2 - i,
                        probability_clean_sheet=0,
                        environment_selector="SDP_PRIMARY",
                    )
                ],
            )
        )
        players.append(
            dict(
                **base,
                code=200 + i,
                position="FWD",
                team_code=code,
                fixtures=[dict(**leg, expected_points=6.25, expected_minutes=None)],
            )
        )
        live.append(
            dict(
                code=200 + i,
                team=1 + i,
                web_name="Alpha" if not i else "Beta",
                team_code=code,
                element_type=4,
                status="a",
                now_cost=93,
                selected_by_percent="8.1",
            )
        )
    raw = dict(
        id=16,
        event=17,
        team_h=1,
        team_a=2,
        kickoff_time=KICKOFF,
        started=False,
        finished=False,
        finished_provisional=False,
        provisional_start_time=False,
    )
    return {
        "manifest": {"runs": [meta], "generated_at": STAMP},
        "publication_status": dict(
            season=SEASON,
            latest_forecast=meta,
            forecast_rollover_required=False,
            next_fixture_gw=17,
        ),
        "summary": {
            "latest_run": dict(
                **meta, component_modes=facts.AUTOMATIC_MODES.copy(), created_at=STAMP
            )
        },
        "fixture_matrix": {
            "schedule": {
                "semantics": "current_at_export_not_forecast_vintage",
                "teams": schedule,
                "export_created_at": STAMP,
            },
            "teams": forecasts,
        },
        "official": {
            "season": SEASON,
            "captured_at": STAMP,
            "capture_id": "test",
            "hashes": {},
            "fixtures": [raw],
            "teams": [
                dict(id=1, code=100, short_name="ALP", name="Alpha Town"),
                dict(id=2, code=101, short_name="BET", name="Beta City"),
            ],
            "players": live,
        },
        "provenance": {"published_at": STAMP},
        "players": {"players": players},
        "team_actuals": {"teams": []},
        "team_provisional_actuals": {"teams": []},
        "player_actuals": {"players": []},
        "player_provisional_actuals": {"players": []},
    }


def one(inputs, policy=None):
    result = facts.matches(inputs, NOW, policy)
    assert len(result) == 1
    return result[0]


def test_fixture_leg_price_identity_and_no_inferred_projection(inputs):
    m = one(inputs)
    assert not m["blocks"]
    assert m["home"]["cs"] == 0 and m["away"]["goals"] == 2
    assert m["away"]["form"]["played"] == 0 and m["away"]["form"]["gf"] is None
    p = m["home"]["players"][0]
    assert p["xp"] == 6.25 and p["price"] == 9.3 and p["ownership"] == 8.1
    assert p["expected_minutes"] is None and not p["differential"]
    inputs["players"]["players"][0]["fixtures"][0]["expected_minutes"] = 62
    assert one(inputs)["home"]["players"][0]["differential"]
    assert not one(inputs, {"ownership_limit": 8.1})["home"]["players"][0]["differential"]


@pytest.mark.parametrize("status", ["i", "s", "u", "d", None])
def test_ineligible_players(inputs, status):
    inputs["official"]["players"][0]["status"] = status
    side = one(inputs)["home"]
    assert side["players"] == []
    if status in ("i", "s", "d"):
        assert side["alerts"][0]["availability"] == status


def test_transfer_never_shows_stale_club(inputs):
    inputs["official"]["players"][0].update(team=2, team_code=101)
    m = one(inputs)
    assert not m["home"]["players"] and m["away"]["players"][0]["code"] == 201
    assert "player_identity_200" in m["warnings"]


def test_postponed_and_rescheduled_fixture(inputs):
    f = inputs["official"]["fixtures"][0]
    f["kickoff_time"] = None
    assert one(inputs)["status"] == "postponed"
    f["kickoff_time"] = utc(NOW + timedelta(hours=6))
    m = one(inputs)
    assert "home_schedule_mismatch" in m["blocks"]
    assert m["home"]["goals"] is None and not m["home"]["players"]
    f["cancelled"] = True
    assert one(inputs)["status"] == "cancelled"


def test_delayed_scheduler_and_positive_completion(inputs):
    f = inputs["official"]["fixtures"][0]
    f["kickoff_time"] = utc(NOW - timedelta(hours=3))
    assert one(inputs)["status"] == "unknown"
    f["started"] = True
    assert one(inputs)["status"] == "started"
    f["finished"] = True
    assert one(inputs)["status"] == "finished"


def test_unconfirmed_status_is_blocked(inputs):
    del inputs["official"]["fixtures"][0]["started"]
    assert "fixture_unknown" in one(inputs)["blocks"]


def test_no_shadow_or_diagnostic_or_missing_goals(inputs):
    run = inputs["summary"]["latest_run"]
    run["component_modes"]["forecast_role"] = "shadow_incumbent"
    assert "forecast_run_unverified" in one(inputs)["blocks"]
    run["component_modes"].update(forecast_role="primary", attacking_mode="v1")
    assert "forecast_run_unverified" in one(inputs)["blocks"]
    inputs["fixture_matrix"]["teams"][0]["fixtures"][0]["lambda_for"] = None
    assert "home_missing_goals" in one(inputs)["blocks"]
    inputs["summary"]["latest_run"] = None
    assert "forecast_run_unverified" in one(inputs)["blocks"]


def test_age_policy(inputs):
    inputs["official"]["captured_at"] = utc(NOW - timedelta(minutes=91))
    assert set(one(inputs)["blocks"]) == {"official_capture_stale", "availability_stale"}
    inputs["official"]["captured_at"] = utc(NOW + timedelta(minutes=1))
    assert "availability_stale" in one(inputs)["blocks"]


def test_double_gameweek_distinct_fixture_xp(inputs):
    second = utc(NOW + timedelta(days=2))
    inputs["official"]["fixtures"].append(
        dict(inputs["official"]["fixtures"][0], id=22, kickoff_time=second)
    )
    for group in (
        inputs["fixture_matrix"]["schedule"]["teams"],
        inputs["fixture_matrix"]["teams"],
        inputs["players"]["players"],
    ):
        for rec in group:
            rec["fixtures"].append(
                dict(rec["fixtures"][0], fixture=22, kickoff_time=second, expected_points=2.2)
            )
    m = facts.matches(inputs, NOW)
    assert [r["home"]["players"][0]["xp"] for r in m] == [6.25, 2.2]
    inputs["players"]["players"][0]["fixtures"][1]["opponent_team_code"] = 404
    assert not facts.matches(inputs, NOW)[1]["home"]["players"]


def test_duplicate_official_hold(inputs):
    inputs["official"]["fixtures"] *= 2
    with pytest.raises(ValueError):
        one(inputs)


def test_published_empty_partial_and_measured_zero_windows():
    rows = [
        dict(
            fixture=i,
            provisional=False,
            goals_for=i,
            goals_against=0,
            team_xg=None if i == 0 else 0,
            team_xgc=None,
        )
        for i in range(3)
    ]
    stats = facts._window(rows)
    assert stats["played"] == 3 and stats["results"] == ["D", "W", "W"]
    assert stats["xg_n"] == 2 and stats["xg_avg"] == 0
    assert stats["xgc_n"] == 0 and stats["xgc"] is None
    assert stats["cs"] == 3


@pytest.fixture
def ended_match(inputs):
    date = utc(NOW - timedelta(days=3))
    inputs["official"]["fixtures"].append(
        dict(id=10, team_h=2, team_a=1, kickoff_time=date, event=16, finished=True)
    )
    for i in range(2):
        fact = dict(
            fixture=10,
            kickoff_time=date,
            gw=16,
            was_home=bool(i),
            opponent_team_code=101 - i,
            goals_for=1 - i,
            goals_against=i,
            team_xg=1,
            team_xgc=1,
        )
        inputs["team_actuals"]["teams"].append(
            dict(team_code=100 + i, season=SEASON, actuals=[fact])
        )
    inputs["team_provisional_actuals"] = deepcopy(inputs["team_actuals"])
    inputs["team_provisional_actuals"]["captured_at"] = STAMP
    return inputs


def test_completed_results_correct_venue_and_provisional_merge(ended_match):
    m = one(ended_match)
    assert not m["blocks"]
    assert m["home"]["away_form"]["w"] == 1 and m["home"]["home_form"]["played"] == 0
    assert m["away"]["form"]["provisional"] == 0
    bad = ended_match["team_provisional_actuals"]["teams"][0]["actuals"][0]
    bad["opponent_team_code"] = 6
    with pytest.raises(ValueError):
        one(ended_match)


@pytest.mark.parametrize("provisional", [False, True])
@pytest.mark.parametrize("home,away", [(1, 0), (0, 2), (None, 0), (1, None), (False, 1)])
def test_contradictory_official_score_blocks_both_clubs(ended_match, provisional, home, away):
    fixture = ended_match["official"]["fixtures"][-1]
    fixture.update(
        finished=not provisional,
        finished_provisional=provisional,
        team_h_score=home,
        team_a_score=away,
    )
    if provisional:
        ended_match["team_actuals"]["teams"] = []
    m = one(ended_match)
    assert set(m["blocks"]) == {"form_score_mismatch_100_10", "form_score_mismatch_101_10"}
    for side in ("home", "away"):
        assert m[side]["history"] == []
        assert all(
            m[side][key]["played"] == 0 for key in ("form", "season_form", "home_form", "away_form")
        )
    assert m["home"]["goals"] == 1 and m["away"]["goals"] == 2


@pytest.mark.parametrize("home,away", [(0, 1), (None, 1), (0, None), (None, None)])
def test_matching_or_absent_official_scores_preserve_published_form(ended_match, home, away):
    ended_match["official"]["fixtures"][-1].update(team_h_score=home, team_a_score=away)
    m = one(ended_match)
    assert not m["blocks"]
    assert m["home"]["form"]["results"] == ["W"]
    assert m["away"]["form"]["results"] == ["L"]


def test_missing_match_does_not_hide_another_score_conflict(ended_match):
    fixtures = ended_match["official"]["fixtures"]
    fixtures.append(dict(fixtures[-1], id=9, kickoff_time=utc(NOW - timedelta(days=9))))
    m = one(ended_match)
    assert not m["blocks"] and "form_coverage_100" in m["warnings"]
    fixtures[-2].update(team_h_score=1, team_a_score=0)
    m = one(ended_match)
    assert "form_coverage_100" in m["warnings"]
    assert "form_score_mismatch_100_10" in m["blocks"]
