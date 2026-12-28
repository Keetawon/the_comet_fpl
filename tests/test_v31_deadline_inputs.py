"""Offline deadline evidence with synthetic hashed captures and a projected dashboard."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest

from fpl.artifacts.prospective_points import artifact_bytes, build_artifact_rows
from fpl.ingest.live_snapshot import capture_payload, write_capture
from fpl.publish.dashboard_json import DashboardJsonError
from fpl.publish.export import _strict_manifest_content_sha256
from fpl.publish.v31_deadline_inputs import load_deadline_inputs
from fpl.storage.db import apply_schema
from fpl.storage.ledger import derive_run_id
from tests.test_dashboard_json import _build_source_export, _rewrite_table
from tests.test_fixture_grain_transport import AS_OF, _artifact, _fixture_inputs, _players

type Data = dict[str, Any]
DEADLINE = AS_OF + timedelta(minutes=20)
CHECK = datetime(2026, 8, 26, tzinfo=UTC)
SEASON = "2026-27"


def sources(tmp_path: Path, *, fault: str = "", closed: bool = True) -> Data:
    """One double, a second open blank origin, and a dashboard containing only the anchor."""
    db = tmp_path / "checkpoint.db"
    a = _artifact()
    teams = [{"id": i, "code": i + 100, "name": str(i), "short_name": str(i)} for i in (5, 6)]
    if fault == "ledger_only":
        teams.extend(
            {"id": i, "code": i + 100, "name": str(i), "short_name": str(i)} for i in (7, 8)
        )
    games: list[Data] = [
        {
            "id": s.fixture,
            "event": 1,
            "team_h": 5,
            "team_a": 6,
            "kickoff_time": s.kickoff_time.isoformat(),
            "finished": False,
            "team_h_score": None,
            "team_a_score": None,
        }
        for s in a.team_fixture_rows
        if s.was_home
    ]
    stamps = [AS_OF, CHECK] if closed else [AS_OF]
    live = {}
    with duckdb.connect(str(db)) as con:
        apply_schema(con)
        for gw, stamp in enumerate(stamps, 1):
            if gw == 2:
                if fault == "ledger_only":
                    games.append(dict(games[0], id=9, team_h=7, team_a=8))
                for g in games:
                    g.update(finished=True, team_h_score=2, team_a_score=1)
            events = [
                {
                    "id": i,
                    "name": f"GW{i}",
                    "deadline_time": d.isoformat(),
                    "is_next": i == gw and fault != "next",
                    "finished": i < gw,
                    "data_checked": i < gw and fault != "unchecked",
                }
                for i, d in [(1, DEADLINE), (2, CHECK + timedelta(days=2))]
            ]
            if fault == "future_final" and gw == 1:
                events[1].update(finished=True, data_checked=True)
            cap = capture_payload(
                "bootstrap-static",
                {
                    "events": events,
                    "teams": teams,
                    "elements": [
                        {
                            "id": 1,
                            "code": 11,
                            "team": 5,
                            "element_type": 3,
                            "now_cost": 50,
                            "web_name": "A",
                            "status": "a",
                        }
                    ],
                },
            )
            write_capture(
                con,
                [cap, capture_payload("fixtures", games)],
                season=SEASON,
                gw=gw,
                mode="synthetic",
                captured_at=stamp,
                capture_id=f"cap{gw}",
            )
            live[gw] = a.manifest.live_inputs.model_copy(
                update={
                    "bootstrap_capture_id": f"cap{gw}",
                    "bootstrap_known_at": stamp,
                    "bootstrap_payload_sha256": cap.sha256,
                    "schedule_capture_ids": (f"cap{gw}",) if gw == 1 else (),
                }
            )

    bi = _build_source_export(tmp_path)
    runs: list[Data] = []
    files = []
    weeks: list[Data] = []
    legs: list[Data] = []
    sides: list[Data] = []
    for i, gw in enumerate([1, 1, 2] if closed else [1, 1]):
        modes = {"forecast_role": "primary", "player_components.model": "comet_v3_full_engine"}
        r = (
            a.rows[:1]
            if gw == 1
            else build_artifact_rows(
                season=SEASON, gw_from=2, gw_to=2, players=_players()[:1], fixtures=()
            )
        )
        f = tuple(leg for leg in a.player_fixture_rows if leg.code == 11) if gw == 1 else ()
        if gw == 1 and fault == "incomplete_original":
            # Build a valid one-leg artifact and matching BI export against a two-leg schedule.
            f = f[:1]
            r = build_artifact_rows(
                season=SEASON,
                gw_from=1,
                gw_to=1,
                players=_players()[:1],
                fixtures=_fixture_inputs()[:1],
            )
        s = a.team_fixture_rows if gw == 1 else ()
        m = a.manifest.model_copy(
            update={
                "live_inputs": live[gw],
                "as_of": stamps[gw - 1],
                "base_seed": i,
                "component_modes": modes,
                "database_sha256": hashlib.sha256(db.read_bytes()).hexdigest(),
                "gw_from": gw,
                "gw_to": gw,
                "roster_size": 1,
                "row_count": 1,
                "player_fixture_row_count": len(f),
                "team_fixture_row_count": len(s),
                "fixture_count": len(s) // 2,
            }
        )
        payload = artifact_bytes(
            replace(a, manifest=m, rows=r, player_fixture_rows=f, team_fixture_rows=s)
        )
        path = tmp_path / f"{i}.jsonl"
        path.write_bytes(payload)
        files.append(path)
        sha = hashlib.sha256(payload).hexdigest()
        base = {"run_id": derive_run_id(m, sha), "as_of": m.as_of, "season": SEASON}
        recorded = [DEADLINE if fault == "tie" else AS_OF, DEADLINE, CHECK][i]
        runs.append(
            dict(
                **base,
                gw_from=gw,
                gw_to=gw,
                component_modes=json.dumps(modes),
                bootstrap_known_at=live[gw].bootstrap_known_at,
                created_at=recorded,
                contract_identities=json.dumps(m.model_dump(mode="json")["contracts"]),
                artifact_sha256=sha,
                commit_sha=m.commit_sha,
                status=m.status,
                base_seed=i,
                row_count=1,
                roster_size=1,
                database_sha256=m.database_sha256,
                monte_carlo_draws=m.monte_carlo_draws,
            )
        )
        for rows, items, key in [
            (weeks, r, "distribution"),
            (legs, f, "distribution"),
            (sides, s, "goals_for_distribution"),
        ]:
            for item in items:
                d = item.model_dump(exclude={"goal_involvement"})
                d.update(base)
                d[key] = json.dumps(d[key])
                rows.append(d)
    anchor = runs[-1]
    runs.append(
        dict(
            runs[0],
            run_id="a" * 64,
            component_modes=json.dumps(dict(modes, forecast_role="shadow_incumbent")),
        )
    )
    if fault == "older":
        runs.append(dict(runs[0], run_id="e" * 64, component_modes="{}"))
    if fault == "late":
        runs.append(dict(runs[0], run_id="b" * 64, created_at=DEADLINE + timedelta(seconds=1)))
    if fault == "season":
        runs[0]["season"] = "2025-26"
    if fault == "club":
        weeks[0]["team_code"] = 106
    if fault == "missing":
        legs.pop()
    if fault == "pmf":
        sides[0]["goals_for_distribution"] = "[1]"
    if fault == "adjusted":
        weeks[0]["availability_adjusted_expected_points"] = 42
    _rewrite_table(bi, "dim_forecast_run", runs)
    _rewrite_table(bi, "fact_forecast_player_gameweek", weeks)
    _rewrite_table(bi, "fact_forecast_player_fixture", legs)
    _rewrite_table(bi, "fact_forecast_team_fixture", sides)
    _rewrite_table(
        bi,
        "dim_team_season",
        [{"season": SEASON, "team_id": t["id"], "team_code": t["code"]} for t in teams],
    )
    _rewrite_table(
        bi,
        "dim_fixture",
        [
            {
                "season": SEASON,
                "fixture": g["id"],
                "gw": 1,
                "kickoff_time": datetime.fromisoformat(g["kickoff_time"]),
                "home_team_id": g["team_h"],
                "away_team_id": g["team_a"],
                "home_team_code": g["team_h"] + 100,
                "away_team_code": g["team_a"] + 100,
                "finished": closed,
            }
            for g in games
        ],
    )
    _rewrite_table(
        bi,
        "dim_gameweek",
        [
            {
                "season": SEASON,
                "gw": 1,
                "fixture_count": len(games),
                "deadline_time": AS_OF if fault == "deadline" else None,
                "finished": closed and fault != "pending",
            }
        ],
    )
    actual = (
        [
            {
                "season": SEASON,
                "fixture": 1,
                "gw": 1,
                "code": 11,
                "points_under_rules_2026_27": None if fault == "unknown" else -2,
                "total_points_as_recorded": 7,
                "attached_at": CHECK + timedelta(days=1) if fault == "future" else CHECK,
            }
        ]
        if closed
        else []
    )
    ledger = actual
    if fault == "ledger_only":
        ledger = [*actual, dict(actual[0], fixture=9)]
    _rewrite_table(bi, "fact_finalized_player_fixture_outcome", ledger)
    _rewrite_table(
        bi,
        "fact_player_fixture_actual",
        [
            dict(
                {k: v for k, v in d.items() if k != "attached_at"},
                team_id=5,
                team_code=105,
                opponent_team_id=6,
                was_home=True,
                kickoff_time=a.player_fixture_rows[0].kickoff_time,
            )
            for d in actual
        ],
    )
    team_results = [
        {
            "season": SEASON,
            "gw": 1,
            "fixture": s.fixture,
            "team_id": s.team_id,
            "team_code": s.team_code,
            "opponent_team_id": s.opponent_team_id,
            "kickoff_time": s.kickoff_time,
            "was_home": s.was_home,
            "goals_for": 2 if s.was_home else 1,
            "goals_against": 1 if s.was_home else 2,
            "attached_at": s.kickoff_time if fault == "early_team" else CHECK,
        }
        for s in a.team_fixture_rows
        if closed
    ]
    if fault == "duplicate_team":
        team_results.append(team_results[0])
    _rewrite_table(bi, "fact_finalized_team_fixture_outcome", team_results)
    path = bi / "manifest.json"
    b = json.loads(path.read_bytes())
    b.update(exported_run_ids=sorted(run["run_id"] for run in runs), created_at=CHECK.isoformat())
    b["content_sha256"] = _strict_manifest_content_sha256(b)
    path.write_text(json.dumps(b))
    header = {
        "run_id": anchor["run_id"],
        "season": SEASON,
        "as_of": anchor["as_of"].isoformat(),
        "gw_from": gw,
        "gw_to": gw,
        "horizon_gameweeks": 1,
    }
    manifest = {
        "source": {
            "export_content_sha256": b["content_sha256"],
            "export_created_at": b["created_at"],
            "database_sha256": b["database_sha256"],
            "export_schema": b["schema"],
            "export_schema_version": b["schema_version"],
            "semantic_contract_version": b["semantic_contract_version"],
        },
        "generated_at": CHECK.isoformat(),
        "runs": [header],
        "run_ids": [header["run_id"]],
    }
    return {
        "dashboard_manifest": manifest,
        "bi": bi,
        "forecast": files[-1],
        "database": db,
        "history": files[:-1],
    }


def test_repeated_updates_make_one_origin(tmp_path: Path) -> None:
    kwargs = sources(tmp_path, closed=False)
    inputs = load_deadline_inputs(**kwargs)
    assert inputs.primary_count == 2 and inputs.excluded_shadow == 1
    (origin,) = inputs.origins
    assert origin.run_id == inputs.anchor_run_id and origin.eligible_count == 2
    assert not origin.locked and origin.created_at == DEADLINE
    assert origin.engines == {1: "unknown", 2: "unknown"}
    assert inputs.players == {} and inputs.teams == {}


@pytest.mark.parametrize("fault", ["late", "unchecked", "pending", "older", ""])
def test_finality(tmp_path: Path, fault: str) -> None:
    kwargs = sources(tmp_path, fault=fault)
    x = load_deadline_inputs(**kwargs)
    first, second = x.origins
    assert first.locked and not second.locked
    assert first.eligible_count == 2 and first.created_at == DEADLINE
    assert x.last_checked_gw == (None if fault == "unchecked" else 1)
    assert x.excluded_older == int(fault == "older")
    assert x.excluded_late == int(fault == "late")
    assert x.events[1].complete == (fault not in ("unchecked", "pending"))
    assert x.players[11, 1].points == -2 and (11, 2) not in x.players
    assert not x.events[2].complete and not second.artifact.rows[0].fixture_ids
    assert x.fixtures[1].home_goals == 2 and x.fixtures[1].away_goals == 1
    assert x.teams[5, 1].goals_for == 2 and x.teams[6, 1].goals_against == 2
    assert x.teams[6, 2].goals_for == 1 and x.teams[5, 2].team_code == 105
    assert len(x.teams) == 4 and x.players[11, 1].team_code == 105
    kwargs["history"].reverse()
    assert load_deadline_inputs(**kwargs).source_sha256 == x.source_sha256


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("early_team", "invalid outcome time"),
        ("tie", "tied latest"),
        ("season", "unexpected season"),
        ("club", "team_code"),
        ("next", "next event"),
        ("deadline", "BI deadline"),
        ("missing", "missing BI"),
        ("pmf", "probability mismatch"),
        ("adjusted", "availability_adjusted"),
        ("future", "postdates"),
        ("omitted", "missing, later"),
        ("copy", "duplicate original"),
        ("changed", "Expecting value"),
        ("checkpoint", "checkpoint digest"),
        ("wrong_run", "dashboard run"),
        ("registration", "registration clock"),
    ],
)
def test_reject_unbound(tmp_path: Path, fault: str, reason: str) -> None:
    kwargs = sources(tmp_path, fault=fault)
    if fault == "omitted":
        kwargs["history"].pop()
    if fault == "copy":
        kwargs["history"].append(kwargs["forecast"])
    if fault == "changed":
        kwargs["history"][0].write_bytes(kwargs["history"][0].read_bytes() + b" ")
    if fault == "checkpoint":
        with kwargs["database"].open("ab") as out:
            out.write(b"x")
    if fault == "wrong_run":
        kwargs["dashboard_manifest"]["run_ids"] = ["f" * 64]
    if fault == "registration":
        kwargs["dashboard_manifest"]["runs"][0]["created_at"] = AS_OF.isoformat()
    with pytest.raises(ValueError, match=reason):
        load_deadline_inputs(**kwargs)


def test_unknown_points_never_filled_from_recorded(tmp_path: Path) -> None:
    inputs = load_deadline_inputs(**sources(tmp_path, fault="unknown"))
    assert inputs.players[11, 1].points is None


def test_duplicate_team_outcome(tmp_path: Path) -> None:
    with pytest.raises(DashboardJsonError, match="repeats grain"):
        load_deadline_inputs(**sources(tmp_path, fault="duplicate_team"))


def test_later_history(tmp_path: Path) -> None:
    kwargs = sources(tmp_path)
    kwargs["forecast"], kwargs["history"][-1] = kwargs["history"][-1], kwargs["forecast"]
    with pytest.raises(ValueError, match="missing, later"):
        load_deadline_inputs(**kwargs)


def test_future_final_event_rejected(tmp_path: Path) -> None:
    kwargs = sources(tmp_path, closed=False, fault="future_final")
    with pytest.raises(ValueError, match="future FPL event"):
        load_deadline_inputs(**kwargs)


def test_incomplete_original_double_rejected(tmp_path: Path) -> None:
    kwargs = sources(tmp_path, closed=False, fault="incomplete_original")
    with pytest.raises(ValueError, match="player-week schedule"):
        load_deadline_inputs(**kwargs)
