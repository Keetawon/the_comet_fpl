"""Synthetic locked and preview decisions, independent of any retained matches."""

import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from fpl.artifacts.prospective_points import ForecastTeamFixtureRow
from fpl.publish.v31_deadline_inputs import DeadlineInputs, load_deadline_inputs
from fpl.publish.v31_deadline_monitor import deadline_monitor, validate_monitor
from tests.test_v31_deadline_inputs import sources

type Data = dict[str, Any]
ENGINE = "football_engine_v3"


@pytest.fixture(scope="module")
def sample(tmp_path_factory: pytest.TempPathFactory) -> tuple[DeadlineInputs, Data]:
    options = sources(tmp_path_factory.mktemp("monitor"), fault="late")
    return load_deadline_inputs(**options), options["dashboard_manifest"]


@pytest.fixture
def data(sample: tuple[DeadlineInputs, Data]) -> DeadlineInputs:
    x = sample[0]
    first, second = x.origins
    return replace(
        x,
        origins=(replace(first, engines={1: ENGINE, 2: ENGINE}), second),
        players={
            **x.players,
            (11, 2): replace(x.players[11, 1], kickoff_time=x.teams[5, 2].kickoff_time, points=1),
        },
    )


def first_lead(data: DeadlineInputs) -> Data:
    lead: Data = deadline_monitor(data)["origins"][0]["leads"][0]
    return lead


def test_partial_double_never_scores(
    sample: tuple[DeadlineInputs, Data], data: DeadlineInputs
) -> None:
    report = deadline_monitor(sample[0])
    assert report["primary_count"] == 4 and report["excluded_late"] == 1
    assert report["excluded_shadow"] == 1 and len(report["origins"]) == 2
    first, preview = report["origins"]
    assert first["eligible_count"] == 2 and first["status"] == "locked"
    (lead,) = first["leads"]
    assert lead["players"]["missing"] == 1 and lead["players"]["scored"] == 0
    assert lead["errors"]["raw_mae"] is None and first["captain"]["points"] is None
    assert lead["engines"]["unknown"] == 4 and lead["goal_crps"] is None
    assert first["horizons"] == []
    assert preview["status"] == "preview" and preview["captain"]["code"] is None
    assert preview["leads"][0]["players"]["blank"] == 1
    assert report["appearance_calibration"] is report["minutes_60_calibration"] is None
    validate_monitor(json.loads(json.dumps(report)), sample[1])
    complete = first_lead(data)
    assert complete["players"]["scored"] == 1
    assert complete["errors"] == pytest.approx(
        {"raw_bias": -2.1, "adjusted_bias": -2.1, "raw_mae": 2.1, "adjusted_mae": 2.1}
    )
    assert complete["goal_crps"] == pytest.approx(0.38)
    assert complete["clean_sheet_brier"] == pytest.approx(0.09)
    assert deadline_monitor(data)["origins"][0]["captain"]["points"] == -1


def test_preview_cannot_select(tmp_path: Path) -> None:
    x = load_deadline_inputs(**sources(tmp_path, closed=False))
    (origin,) = deadline_monitor(x)["origins"]
    assert origin["captain"]["code"] is None
    assert origin["leads"][0]["players"]["pending"] == 1


def test_missing_checked_event(data: DeadlineInputs) -> None:
    lead = first_lead(replace(data, events={2: data.events[2]}))
    assert lead["players"]["pending"] == 1 and lead["teams"]["pending"] == 4
    assert lead["errors"]["adjusted_bias"] is None and lead["goal_crps"] is None


@pytest.mark.parametrize("change", [{"gw": 2}, {"away_team_id": 7}, {"home_team_id": 6}])
def test_changed_schedule(data: DeadlineInputs, change: Data) -> None:
    lead = first_lead(
        replace(data, fixtures={**data.fixtures, 1: replace(data.fixtures[1], **change)})
    )
    assert lead["players"]["changed"] == 1 and lead["teams"]["changed"] >= 2


def test_extra_game_and_kickoff_revision(data: DeadlineInputs) -> None:
    lead = first_lead(replace(data, fixtures={**data.fixtures, 3: data.fixtures[1]}))
    assert lead["players"]["changed"] == 1
    kickoff = data.teams[5, 1].kickoff_time + timedelta(minutes=1)
    revised = replace(
        data, fixtures={**data.fixtures, 1: replace(data.fixtures[1], kickoff_time=kickoff)}
    )
    assert first_lead(revised)["players"]["missing"] == 1
    lead = first_lead(
        replace(
            revised,
            players={**data.players, (11, 1): replace(data.players[11, 1], kickoff_time=kickoff)},
            teams={
                k: replace(v, kickoff_time=kickoff) if k[1] == 1 else v
                for k, v in data.teams.items()
            },
        )
    )
    assert lead["players"]["scored"] == 1 and lead["teams"]["scored"] == 4


@pytest.mark.parametrize(
    "change",
    [
        {"team_code": None},
        {"was_home": True},
        {"goals_against": 3},
        {"opponent_team_id": 6},
        {"gw": 2},
        {},
    ],
)
def test_both_team_sides_required(data: DeadlineInputs, change: Data) -> None:
    teams = data.teams.copy()
    row = teams.pop((6, 1))
    if change:
        teams[6, 1] = replace(row, **change)
    lead = first_lead(replace(data, teams=teams))
    assert lead["teams"]["missing"] == 2 and lead["teams"]["scored"] == 2
    assert lead["players"]["scored"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"points": None},
        {"team_code": 106},
        {"team_id": 6},
        {"was_home": False},
        {"opponent_team_id": 5},
        {"gw": 2},
    ],
)
def test_actual_leg_witness(data: DeadlineInputs, change: Data) -> None:
    lead = first_lead(
        replace(data, players={**data.players, (11, 1): replace(data.players[11, 1], **change)})
    )
    assert lead["players"]["missing"] == 1 and lead["errors"]["raw_bias"] is None


def test_scalar_and_engine_independence(data: DeadlineInputs) -> None:
    origin, preview = data.origins
    a = origin.artifact
    row = a.rows[0].model_copy(update={"availability_adjusted_expected_points": 0.4})
    sides = (
        a.team_fixture_rows[0].model_copy(update={"goals_for_distribution": ()}),
        *a.team_fixture_rows[1:],
    )
    changed = replace(
        origin,
        artifact=replace(a, rows=(row,), team_fixture_rows=sides),
        engines={1: ENGINE, 2: "other"},
    )
    lead = first_lead(replace(data, origins=(changed, preview)))
    assert lead["errors"]["raw_bias"] == pytest.approx(-2.1)
    assert lead["errors"]["adjusted_bias"] == pytest.approx(-1.4)
    assert lead["engines"] == {"v3": 2, "other": 2, "unknown": 0}
    assert lead["teams"]["missing"] == 1 and lead["teams"]["scored"] == 1
    assert lead["goal_crps"] == pytest.approx(0.18)


def horizon_data(data: DeadlineInputs) -> DeadlineInputs:
    # One new fixture per week, predeclared tie at the top. Code 44 has no availability.
    origin, preview = data.origins
    a = origin.artifact
    rows, legs = [], []
    sides: list[ForecastTeamFixtureRow] = []
    players, fixtures, events = {}, {}, {}
    for gw in range(1, 6):
        deadline = origin.deadline + timedelta(hours=12 * (gw - 1))
        kickoff = deadline + timedelta(hours=1)
        events[gw] = replace(data.events[1], deadline=deadline)
        fixtures[gw] = replace(data.fixtures[1], gw=gw, kickoff_time=kickoff)
        game = {"gw": gw, "fixture": gw, "kickoff_time": kickoff}
        sides.extend(s.model_copy(update=game) for s in a.team_fixture_rows[:2])
        for code, xp, actual in [(22, 1, 2), (11, 1, 3), (33, 0.5, 1), (44, 0, 0)]:
            identity = {"code": code, "position": "DEF" if code == 44 else "MID"}
            rows.append(
                a.rows[0].model_copy(
                    update=dict(
                        **identity,
                        gw=gw,
                        fixture_ids=(gw,),
                        kickoff_times=(kickoff,),
                        availability_multiplier=xp,
                        expected_points=1.0,
                        availability_adjusted_expected_points=xp,
                    )
                )
            )
            legs.append(a.player_fixture_rows[0].model_copy(update=dict(**game, **identity)))
            players[code, gw] = replace(
                data.players[11, 1], gw=gw, kickoff_time=kickoff, points=actual
            )
    artifact = replace(
        a,
        manifest=a.manifest.model_copy(update={"gw_to": 5, "roster_size": 4}),
        rows=tuple(rows),
        player_fixture_rows=tuple(legs),
        team_fixture_rows=tuple(sides),
    )
    b = preview.artifact
    blank = replace(
        b,
        manifest=b.manifest.model_copy(update={"gw_from": 6, "gw_to": 6}),
        rows=(b.rows[0].model_copy(update={"gw": 6}),),
    )
    events[6] = data.events[2]
    return replace(
        data,
        origins=(replace(origin, artifact=artifact), replace(preview, gw=6, artifact=blank)),
        players=players,
        fixtures=fixtures,
        events=events,
        last_checked_gw=5,
        teams={},
    )


def test_no_outcome_dependent_selection(data: DeadlineInputs) -> None:
    x = horizon_data(data)
    origin = deadline_monitor(x)["origins"][0]
    assert origin["captain"] == {"eligible": 3, "code": 11, "adjusted_xp": 1, "points": 3}
    players = x.players.copy()
    selected = players.pop((11, 1))
    absent = deadline_monitor(replace(x, players=players))["origins"][0]
    assert absent["captain"] == {"eligible": 3, "code": None, "adjusted_xp": None, "points": None}
    players[11, 1] = replace(selected, points=-5)
    assert deadline_monitor(replace(x, players=players))["origins"][0]["captain"] == {
        "eligible": 3,
        "code": 11,
        "adjusted_xp": 1,
        "points": -5,
    }


def test_cumulative_tied_ranks_and_missing_legs(data: DeadlineInputs) -> None:
    x = horizon_data(data)
    players = x.players.copy()
    del players[11, 5]
    short, long = deadline_monitor(replace(x, players=players))["origins"][0]["horizons"]
    assert short["weeks"] == 3 and short["scored"] == 4
    assert short["errors"] == pytest.approx(
        {"raw_bias": 1.5, "raw_mae": 3, "adjusted_bias": 2.625, "adjusted_mae": 2.625}
    )
    assert short["positions"][2]["spearman"] == pytest.approx(3**0.5 / 2)
    assert short["positions"][1]["spearman"] is None
    assert long["eligible"] == 4 and long["missing"] == 1 and long["scored"] == 3
    assert long["positions"][2]["spearman"] == pytest.approx(1)
    assert long["errors"]["adjusted_mae"] == pytest.approx(2.5)
    events = {**x.events, 3: replace(x.events[3], complete=False)}
    for horizon in deadline_monitor(replace(x, events=events))["origins"][0]["horizons"]:
        assert horizon["scored"] == 0 and horizon["errors"]["raw_mae"] is None


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (["schema_version"], True),
        (["excluded_shadow"], -1),
        (["excluded_late"], 0),
        (["primary_count"], True),
        (["player_model"], "other"),
        (["source_sha256"], "path"),
        (["appearance_calibration"], 0.5),
        (["last_checked_gw"], None),
        (["as_of"], "2026-08-26"),
        (["origins", 0, "status"], "preview"),
        (["origins", 0, "created_at"], "2026-08-26T00:00:00Z"),
        (["origins", 0, "leads", 0, "lead"], 2),
        (["origins", 0, "leads", 0, "target_gw"], 3),
        (["origins", 0, "leads", 0, "teams", "scored"], 2),
        (["origins", 0, "leads", 0, "errors", "adjusted_mae"], 1),
        (["origins", 0, "leads", 0, "errors", "raw_bias"], float("nan")),
        (["origins", 0, "leads", 0, "errors", "adjusted_crps"], 0),
        (["origins", 0, "leads", 0, "goal_crps"], -1),
        (["origins", 0, "leads", 0, "clean_sheet_brier"], 1.2),
        (["origins", 0, "leads", 0, "engines", "v3"], 3),
        (["origins", 0, "captain", "eligible"], 0),
        (["origins", 1, "captain", "code"], 11),
        (["origins", 0, "leads", 0, "status"], "pending"),
        (["origins", 0, "url"], "private"),
    ],
)
def test_closed_public_contract(
    sample: tuple[DeadlineInputs, Data], data: DeadlineInputs, path: list[Any], value: Any
) -> None:
    report = deadline_monitor(data)
    obj = report
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value
    with pytest.raises(
        ValueError, match=r"validation|invalid|mismatch|inconsistent|non-contiguous|expected"
    ):
        validate_monitor(report, sample[1])


def test_manifest_must_contain_anchor(sample: tuple[DeadlineInputs, Data]) -> None:
    x, manifest = sample
    for invalid in [
        dict(manifest, runs=[], run_ids=[]),
        dict(manifest, source=dict(manifest["source"], export_created_at="2026-08-25T00:00:00Z")),
        dict(manifest, runs=[dict(manifest["runs"][0], gw_to=3)]),
    ]:
        with pytest.raises(
            ValueError, match=r"validation|invalid|mismatch|inconsistent|non-contiguous|expected"
        ):
            validate_monitor(deadline_monitor(x), invalid)


def test_empty_forecast_week_is_unscored(data: DeadlineInputs) -> None:
    origin, preview = data.origins
    empty = replace(origin.artifact, rows=(), player_fixture_rows=(), team_fixture_rows=())
    x = replace(data, origins=(replace(origin, artifact=empty), preview))
    lead = first_lead(x)
    assert lead["players"]["total"] == lead["teams"]["total"] == 0
    assert lead["errors"]["raw_bias"] is None and lead["goal_crps"] is None


def test_unfinished_fixture_withholds_whole_week(data: DeadlineInputs) -> None:
    x = replace(data, fixtures={**data.fixtures, 2: replace(data.fixtures[2], finished=False)})
    lead = first_lead(x)
    assert lead["status"] == "pending" and lead["teams"]["pending"] == 4
    assert lead["players"]["scored"] == 0


def test_cannot_drop_a_fully_scored_horizon_player(data: DeadlineInputs) -> None:
    x = horizon_data(data)
    report = deadline_monitor(x)
    anchor = report["origins"][-1]
    manifest = {
        "source": {"export_created_at": report["export_created_at"]},
        "generated_at": report["export_created_at"],
        "run_ids": [anchor["run_id"]],
        "runs": [
            {
                "season": x.season,
                "as_of": anchor["as_of"],
                "run_id": anchor["run_id"],
                "gw_from": 6,
                "gw_to": 6,
                "horizon_gameweeks": 1,
            }
        ],
    }
    validate_monitor(report, manifest)
    horizon = report["origins"][0]["horizons"][0]
    horizon.update(scored=3, missing=1)
    horizon["positions"][2]["scored"] = 2
    with pytest.raises(ValueError, match="horizon"):
        validate_monitor(report, manifest)


@pytest.mark.parametrize("ledger_only", [True, False])
def test_extra_finalized_leg_withholds_selected_player(
    data: DeadlineInputs, tmp_path: Path, ledger_only: bool
) -> None:
    if ledger_only:
        data = load_deadline_inputs(**sources(tmp_path, fault="ledger_only"))
        assert (11, 9) not in data.players
        assert data.finalized_fixtures[11, 1] == {1, 9}
    x = horizon_data(data)
    first, preview = x.origins
    a = first.artifact
    # Another pair of clubs plays fixture 9 in both the original and current schedules.
    game = replace(x.fixtures[1], home_team_id=7, away_team_id=8)
    sides = tuple(
        s.model_copy(
            update={
                "fixture": 9,
                "team_id": s.team_id + 2,
                "team_code": x.clubs[s.team_id] + 2,
                "opponent_team_id": s.opponent_team_id + 2,
            }
        )
        for s in a.team_fixture_rows[:2]
    )
    artifact = replace(a, team_fixture_rows=(*a.team_fixture_rows, *sides))
    x = replace(
        x,
        clubs={**x.clubs, 7: 107, 8: 108},
        fixtures={**x.fixtures, 9: game},
        origins=(replace(first, artifact=artifact), preview),
    )
    if not ledger_only:
        assert deadline_monitor(x)["origins"][0]["captain"]["code"] == 11
    extra = replace(x.players[11, 1], team_id=7, team_code=107, opponent_team_id=8, points=10)
    changed = x if ledger_only else replace(x, players={**x.players, (11, 9): extra})
    origin = deadline_monitor(changed)["origins"][0]
    lead = origin["leads"][0]
    assert lead["players"]["changed"] == 1 and lead["players"]["scored"] == 3
    assert lead["errors"]["raw_bias"] == pytest.approx(0)
    assert origin["captain"] == {"eligible": 3, "code": None, "adjusted_xp": None, "points": None}
    for horizon in origin["horizons"]:
        assert horizon["eligible"] == 4 and horizon["scored"] == 3


def test_complete_overlap_with_open_deadline_is_invalid(
    data: DeadlineInputs,
    sample: tuple[DeadlineInputs, Data],
) -> None:
    report = deadline_monitor(data)
    locked, preview = report["origins"]
    assert preview["status"] == "preview"
    report["last_checked_gw"] = 2
    locked["leads"].append(dict(locked["leads"][0], lead=2, target_gw=2))
    with pytest.raises(ValueError, match="target finality"):
        validate_monitor(report, sample[1])
