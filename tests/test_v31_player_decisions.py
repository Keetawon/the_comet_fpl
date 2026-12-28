"""Offline V3 decision copy with synthetic immutable inputs and an independent newer report."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
import pytest

from fpl.artifacts.prospective_points import artifact_bytes, build_artifact_rows
from fpl.ingest.live_snapshot import capture_payload, write_capture
from fpl.jobs.build_v31_decisions import main
from fpl.publish.dashboard_json import (
    DashboardJsonError,
    _manifest_content_sha256,
    validate_dashboard_json,
)
from fpl.publish.export import _strict_manifest_content_sha256
from fpl.publish.v31_player_decisions import _Decision, _validate_weeks, build_decision_copy
from fpl.storage.db import apply_schema
from fpl.storage.ledger import derive_run_id
from tests.test_dashboard_json import (
    CREATED_AT,
    _build_source_export,
    _rewrite_table,
    _team_fixture_row,
)
from tests.test_fixture_grain_transport import _artifact, _fixture_inputs, _players
from tests.test_public_dashboard import _documents, _write_generation
from tests.test_v3_fixture_availability import sample

type Data = dict[str, Any]


_DATED_CASES = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "dashboard/src/lib/__fixtures__/datedAvailability.json"
    ).read_bytes()
)


@pytest.mark.parametrize("case", _DATED_CASES["cases"], ids=lambda case: case["name"])
def test_dated_decision_weeks(case: Data) -> None:
    run = _DATED_CASES["run"]
    players = case["player"]
    calendar = {leg["fixture"]: leg for leg in players["fixtures"]}
    if extra := case.get("extra_calendar_fixture"):
        calendar[extra["fixture"]] = extra
    decision = _Decision(
        schema_version=1,
        player_model="comet_v3_full_engine",
        forecast_role="primary",
        recorded_at=CREATED_AT.isoformat(),
        bootstrap_known_at=CREATED_AT.isoformat(),
        next_gw=run["gw_from"],
        recent=None,
        **case["decision"],
    )
    dated = case["rule"] == "dated_suspension_v1"
    if not case["accepted"]:
        with pytest.raises(ValueError, match=r"inconsistent decision week|invalid original notice"):
            _validate_weeks(players, decision, run, calendar, dated=dated)
        return
    _validate_weeks(players, decision, run, calendar, dated=dated)
    adjusted = (
        None
        if any(w.schedule == "missing" for w in decision.weeks)
        else sum(w.adjusted_xp for w in decision.weeks)
    )
    assert adjusted == case["adjusted"]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seal(directory: Path, doc: Data) -> None:
    path = directory / "players.json"
    path.write_text(json.dumps(doc))
    manifest = directory / "manifest.json"
    m = json.loads(manifest.read_bytes())
    m["files"]["players.json"]["sha256"] = digest(path)
    m["content_sha256"] = _manifest_content_sha256(m)
    manifest.write_text(json.dumps(m))


@pytest.fixture
def inputs(tmp_path: Path) -> dict[str, Path]:
    return _sources(tmp_path, 75)


def _sources(tmp_path: Path, chance: int) -> dict[str, Path]:
    db = tmp_path / "source.db"
    _, raw = sample("d", chance, "Expected back 25 Aug")
    data = json.loads(raw)
    data["events"][0].update(name="GW1", deadline_time="2026-08-21T17:30:00Z")
    for item in data["teams"]:
        item.update(name=str(item["code"]), short_name=str(item["code"]))
    for p in data["elements"]:
        p.update(id=p["code"], element_type=3, web_name="Same")
    data["elements"][1].update(status="s", chance_of_playing_next_round=0)
    cap = capture_payload("bootstrap-static", data)
    a = _artifact()
    live = a.manifest.live_inputs.model_copy(update={"bootstrap_payload_sha256": cap.sha256})
    with duckdb.connect(str(db)) as con:
        apply_schema(con)
        write_capture(
            con,
            [cap, capture_payload("fixtures", [])],
            season="2026-27",
            gw=1,
            mode="synthetic",
            captured_at=live.bootstrap_known_at,
            capture_id="cap",
        )
    m = a.manifest.model_copy(
        update={
            "gw_to": 2,
            "row_count": 4,
            "database_sha256": digest(db),
            "live_inputs": live,
            "component_modes": {
                "forecast_role": "primary",
                "player_components.model": "comet_v3_full_engine",
            },
        }
    )
    x, y = _players()
    fs = list(_fixture_inputs())
    legs = list(a.player_fixture_rows)
    for i, dist in [(0, (0.0, 0.0, 0.84, 0.16)), (1, (0.0, 0.0, 1.0))]:
        fs[i] = replace(fs[i], distribution=dist)
        j = 0 if i == 0 else 2
        legs[j] = legs[j].model_copy(
            update={"distribution": dist, "expected_points": 2.16 if i == 0 else 2.0}
        )
    rows = build_artifact_rows(
        season=m.season,
        gw_from=1,
        gw_to=2,
        players=(
            replace(
                x,
                availability_status="d",
                availability_multiplier=chance / 100,
                chance_of_playing=chance,
            ),
            replace(y, availability_status="s", availability_multiplier=0.0, chance_of_playing=0),
        ),
        fixtures=tuple(fs),
    )
    forecast = tmp_path / "forecast.jsonl"
    forecast.write_bytes(
        artifact_bytes(replace(a, manifest=m, rows=rows, player_fixture_rows=tuple(legs)))
    )
    run_id = derive_run_id(m, digest(forecast))
    bi = _build_source_export(tmp_path)
    base = {"run_id": run_id, "season": m.season, "as_of": m.as_of}
    run = dict(
        **base,
        gw_from=1,
        gw_to=2,
        status=m.status,
        created_at=CREATED_AT,
        component_modes=json.dumps(m.component_modes),
        bootstrap_known_at=live.bootstrap_known_at,
        artifact_sha256=digest(forecast),
        database_sha256=m.database_sha256,
        row_count=4,
        roster_size=2,
        commit_sha=m.commit_sha,
        base_seed=m.base_seed,
        monte_carlo_draws=m.monte_carlo_draws,
        contract_identities=json.dumps(m.model_dump(mode="json")["contracts"]),
    )
    _rewrite_table(bi, "dim_forecast_run", [run, dict(run, run_id="shadow")])
    _rewrite_table(
        bi,
        "fact_forecast_player_gameweek",
        [
            dict(
                r.model_dump(exclude={"goal_involvement"}),
                **base,
                distribution=json.dumps(r.distribution),
            )
            for r in rows
        ],
    )
    _rewrite_table(bi, "fact_forecast_player_fixture", [dict(f.model_dump(), **base) for f in legs])
    _rewrite_table(
        bi,
        "fact_forecast_team_fixture",
        [
            dict(
                _team_fixture_row(
                    s.fixture,
                    s.team_id,
                    s.opponent_team_id,
                    1,
                    s.was_home,
                    1.0,
                    1.0,
                    None,
                    None,
                    None,
                    None,
                ),
                **base,
            )
            for s in a.team_fixture_rows
        ],
    )
    _rewrite_table(
        bi,
        "dim_team_season",
        [{"season": m.season, "team_id": i, "team_code": 100 + i} for i in (5, 6)],
    )
    _rewrite_table(
        bi,
        "dim_fixture",
        [
            {
                "season": m.season,
                "fixture": s.fixture,
                "kickoff_time": s.kickoff_time,
                "gw": 1,
                "home_team_id": 5,
                "away_team_id": 6,
                "home_team_code": 105,
                "away_team_code": 106,
            }
            for s in a.team_fixture_rows
            if s.was_home
        ],
    )
    path = bi / "manifest.json"
    b = json.loads(path.read_bytes())
    b["exported_run_ids"] = sorted([run_id, "shadow"])
    b["content_sha256"] = _strict_manifest_content_sha256(b)
    path.write_text(json.dumps(b))
    doc = _documents()
    doc["player_actuals.json"]["players"][0]["code"] = 11
    doc["team_actuals.json"]["teams"][0]["team_code"] = 105
    identity = dict(base, as_of=m.as_of.isoformat())
    header = dict(identity, gw_from=1, gw_to=2, horizon_gameweeks=2)
    for name in ["player_forecast_vs_actual.json", "team_forecast_vs_actual.json"]:
        doc[name]["runs"] = [
            dict(
                header,
                component_modes=m.component_modes,
                created_at=CREATED_AT.isoformat(),
                status=m.status,
            )
        ]
    players = []
    horizons = []
    for r in rows:
        if r.gw != 1:
            continue
        players.append(
            dict(
                r.model_dump(mode="json"),
                **identity,
                fixtures=[
                    dict(f.model_dump(mode="json"), opponent_team_code=106)
                    for f in legs
                    if f.code == r.code
                ],
            )
        )
        horizons.append(
            {
                "run_id": run_id,
                "season": m.season,
                "code": r.code,
                "horizons": [
                    [gw, r.expected_points, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0] for gw in (1, 2)
                ],
            }
        )
    players[0]["current_availability"] = {
        "source": "FPL",
        "semantics": "current_reported_not_forecast",
        "season": m.season,
        "code": 11,
        "source_sha256": "a" * 64,
        "capture_id": "later",
        "captured_at": "2026-08-21T19:00:00Z",
        "status": "a",
        "chance_of_playing_next_round": 100,
        "news": "",
        "news_added": None,
        "next_gw": 1,
    }
    doc["players.json"]["players"] = players
    doc["player_horizons.json"]["players"] = horizons
    doc["fixture_matrix.json"]["teams"] = [
        dict(
            identity,
            team_code=i,
            fixtures=[
                dict(s.model_dump(mode="json"), opponent_team_code=100 + s.opponent_team_id)
                for s in a.team_fixture_rows
                if s.team_code == i
            ],
        )
        for i in (105, 106)
    ]
    dashboard = tmp_path / "legacy"
    players[0]["current_availability"]["captured_at"] = "2026-08-21T11:00:00Z"
    _write_generation(dashboard, doc, [header])
    path = dashboard / "manifest.json"
    d = json.loads(path.read_bytes())
    d["source"].update(
        export_content_sha256=b["content_sha256"],
        export_created_at=b["created_at"],
        database_sha256=b["database_sha256"],
    )
    d["generated_at"] = "2026-08-21T20:00:00Z"
    path.write_text(json.dumps(d))
    players[0]["current_availability"]["captured_at"] = "2026-08-21T19:00:00Z"
    seal(dashboard, doc["players.json"])
    return {
        "database": db,
        "forecast": forecast,
        "dashboard": dashboard,
        "bi": bi,
        "output": tmp_path / "new",
    }


def test_no_available_trials_in_scheduled_week(tmp_path: Path) -> None:
    paths = _sources(tmp_path, 0)
    build_decision_copy(**paths)
    doc = json.loads((paths["output"] / "players.json").read_bytes())
    first = doc["players"][0]["decision"]["weeks"][0]
    assert first["schedule"] == "scheduled"
    assert first["raw_xp"] == 4.16
    assert first["if_available_xp"] is None
    assert first["adjusted_xp"] == 0


def test_verified_subset(inputs: dict[str, Path]) -> None:
    src, out = inputs["dashboard"], inputs["output"]
    old = validate_dashboard_json(src)
    result = build_decision_copy(**inputs)
    assert result == {
        "run_id": old["run_ids"][0],
        "players": 2,
        "player_weeks": 4,
        "legs": 3,
        "blanks": 2,
        "missing": 1,
    }
    with pytest.raises(ValueError, match="output must be new"):
        build_decision_copy(**inputs)
    assert validate_dashboard_json(src) == old
    validate_dashboard_json(out)
    for name in old["files"]:
        if name != "players.json":
            assert (src / name).read_bytes() == (out / name).read_bytes()
    doc = json.loads((out / "players.json").read_bytes())
    p, q = doc["players"]
    assert p["current_availability"]["chance_of_playing_next_round"] == 100
    evidence = p.pop("decision")
    assert evidence["notice_date"] == "2026-08-25"
    double, blank = evidence["weeks"]
    assert double["raw_xp"] == double["if_available_xp"] == 4.16
    assert double["adjusted_xp"] == 3.12
    assert [leg["date_relation"] for leg in double["legs"]] == ["before", "on"]
    assert blank["schedule"] == "blank" and blank["if_available_xp"] == 0
    missing, zero = q.pop("decision")["weeks"]
    assert missing["schedule"] == "missing" and missing["if_available_xp"] is None
    assert zero["schedule"] == "blank" and zero["if_available_xp"] is None
    assert doc == json.loads((src / "players.json").read_bytes())
    with pytest.raises(ValueError, match="already enriched"):
        build_decision_copy(**dict(inputs, dashboard=out, output=out.parent / "again"))


@pytest.mark.parametrize(
    "fault",
    [
        "season",
        "team_code",
        "as_of",
        "forecast",
        "model",
        "bi",
        "adjusted",
        "duplicate",
        "leg",
        "nested",
        "kickoff",
        "alias",
        "unrelated",
    ],
)
def test_fail_closed(inputs: dict[str, Path], fault: str) -> None:
    src = inputs["dashboard"]
    if fault == "nested":
        inputs["output"] = src / "nested" / "out"
    elif fault == "forecast":
        with inputs["forecast"].open("ab") as file:
            file.write(b" ")
    elif fault == "unrelated":
        f = inputs["forecast"]
        f.write_bytes(f.read_bytes().replace(b'"commit"', b'"different"'))
    elif fault == "model":
        f = inputs["forecast"]
        f.write_bytes(f.read_bytes().replace(b"comet_v3_full_engine", b"shadow"))
    elif fault in {"bi", "adjusted", "duplicate", "kickoff"}:
        bi = inputs["bi"]
        name = "dim_fixture" if fault == "kickoff" else "fact_forecast_player_gameweek"
        path = bi / (name + ".parquet")
        if fault == "bi":
            path.write_bytes(b"changed")
        else:
            rows = pl.read_parquet(path).to_dicts()
            if fault == "duplicate":
                rows.append(rows[0])
            elif fault == "kickoff":
                rows[0]["kickoff_time"] = CREATED_AT
            else:
                rows[0]["availability_adjusted_expected_points"] = 4.16
            _rewrite_table(bi, name, rows)
            m = src / "manifest.json"
            data = json.loads(m.read_bytes())
            data["source"]["export_content_sha256"] = json.loads(
                (bi / "manifest.json").read_bytes()
            )["content_sha256"]
            data["content_sha256"] = _manifest_content_sha256(data)
            m.write_text(json.dumps(data))
    else:
        doc = json.loads((src / "players.json").read_bytes())
        p = doc["players"][0]
        if fault == "leg":
            p["fixtures"].pop()
        elif fault == "alias":
            p["fixtures"][0]["fixture"] = True
        else:
            p[fault] = {"season": "2025-26", "team_code": 106, "as_of": "2026-08-21T12:00:00Z"}[
                fault
            ]
        seal(src, doc)
    with pytest.raises((ValueError, DashboardJsonError)):
        build_decision_copy(**inputs)
    assert not inputs["output"].exists()
    assert not (src / "nested").exists()


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "partial",
        "metric",
        "duplicate",
        "model",
        "adjusted",
        "timestamp",
        "horizon",
        "double_field",
        "null",
        "invalid_date",
    ],
)
def test_validator(inputs: dict[str, Path], fault: str) -> None:
    build_decision_copy(**inputs)
    out = inputs["output"]
    doc = json.loads((out / "players.json").read_bytes())
    p, q = doc["players"]
    d = p["decision"]
    if fault == "horizon":
        path = out / "player_horizons.json"
        h = json.loads(path.read_bytes())
        h["players"][0]["horizons"][1][1] = 99
        path.write_text(json.dumps(h))
        m = out / "manifest.json"
        data = json.loads(m.read_bytes())
        data["files"]["player_horizons.json"]["sha256"] = digest(path)
        m.write_text(json.dumps(data))
    elif fault == "null":
        p["decision"] = None
    elif fault == "invalid_date":
        d["notice_date"] = "2030-08-25"
        d["weeks"][0]["legs"][1]["date_relation"] = "before"
    elif fault == "extra":
        d["weeks"][0]["legs"][0]["news"] = "private"
    elif fault == "metric":
        d["recent"] = {
            "games": 1,
            "minutes_games": 0,
            "starts_games": 1,
            "minutes": 0,
            "starts": 2,
            "sixty": 0,
        }
    elif fault == "partial":
        del q["decision"]
    elif fault == "duplicate":
        d["weeks"].append(d["weeks"][0])
    elif fault == "model":
        d["player_model"] = "shadow"
    elif fault == "adjusted":
        d["weeks"][0]["adjusted_xp"] = 4.16
    elif fault == "timestamp":
        d["recorded_at"] = "2026-08-21T19:00:00Z"
    seal(out, doc)
    if fault == "double_field":
        path = out / "players.json"
        path.write_text(path.read_text().replace('"raw_xp": 4.16', '"raw_xp": 9, "raw_xp": 4.16'))
        m = out / "manifest.json"
        data = json.loads(m.read_bytes())
        data["files"]["players.json"]["sha256"] = digest(path)
        data["content_sha256"] = _manifest_content_sha256(data)
        m.write_text(json.dumps(data))
    with pytest.raises(DashboardJsonError):
        validate_dashboard_json(out)


@pytest.mark.parametrize("other_games", [None, 2, 1])
def test_teammate_window(inputs: dict[str, Path], other_games: int | None) -> None:
    build_decision_copy(**inputs)
    out = inputs["output"]
    doc = json.loads((out / "players.json").read_bytes())
    p, q = doc["players"]
    p["decision"]["recent"] = {
        "games": 1,
        "minutes_games": 1,
        "starts_games": 0,
        "minutes": 67,
        "starts": None,
        "sixty": 1,
    }
    if other_games is not None:
        q["decision"]["recent"] = {
            "games": other_games,
            "minutes_games": 0,
            "starts_games": 1,
            "minutes": None,
            "starts": 0,
            "sixty": None,
        }
    seal(out, doc)
    if other_games == 1:
        validate_dashboard_json(out)
    else:
        with pytest.raises(DashboardJsonError, match="invalid decision evidence"):
            validate_dashboard_json(out)


@pytest.mark.parametrize(
    "exported",
    [
        "2026-08-21T17:59:59Z",  # recorded at 18:00
        "2026-08-21T20:00:01Z",  # generated at 20:00
        "2026-08-21T18:30:00",  # no UTC offset
    ],
)
def test_export_timing(inputs: dict[str, Path], exported: str) -> None:
    build_decision_copy(**inputs)
    out = inputs["output"]
    path = out / "manifest.json"
    m = json.loads(path.read_bytes())
    m["source"]["export_created_at"] = exported
    m["content_sha256"] = _manifest_content_sha256(m)
    path.write_text(json.dumps(m))
    with pytest.raises(DashboardJsonError, match="invalid decision evidence"):
        validate_dashboard_json(out)


def test_failed_install(inputs: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    def reject(*args: object) -> None:
        raise OSError("simulated install failure")

    monkeypatch.setattr(Path, "rename", reject)
    before = set(inputs["output"].parent.iterdir())
    assert main([arg for key, path in inputs.items() for arg in ("--" + key, str(path))]) == 2
    assert before == set(inputs["output"].parent.iterdir())
    validate_dashboard_json(inputs["dashboard"])


def test_no_unverified_copy(inputs: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    (inputs["dashboard"] / "other").mkdir()

    def reject(*args: object, **kwargs: object) -> None:
        pytest.fail("must check flat file allowlist before copying")

    monkeypatch.setattr("shutil.copytree", reject)
    with pytest.raises(ValueError, match="flat"):
        build_decision_copy(**inputs)
    assert not inputs["output"].exists()


def test_safe_cli_error(inputs: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    inputs["forecast"].write_text('{"private":"manager-1234"}')
    assert main([arg for key, path in inputs.items() for arg in ("--" + key, str(path))]) == 2
    error = capsys.readouterr().err
    assert "forecast" in error
    assert "manager-1234" not in error
    assert not inputs["output"].exists()
