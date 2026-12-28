"""A synthetic local copy, including a separately validated player-decision extension."""

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb
import pytest

from fpl.artifacts.prospective_points import artifact_bytes
from fpl.ingest.live_snapshot import capture_payload, write_capture
from fpl.publish.dashboard_json import (
    DashboardJsonError,
    _file_row_count,
    _manifest_content_sha256,
    validate_dashboard_json,
)
from fpl.publish.v31_player_decisions import build_decision_copy
from fpl.storage.db import apply_schema, sdp_metric_columns
from fpl.storage.ledger import derive_run_id
from fpl.validate.v3_evidence_input import read_evidence_forecast
from tests.test_v31_matchup_sources import bootstrap, game
from tests.test_v31_player_decisions import _sources, digest

type Data = dict[str, Any]
type Paths = dict[str, Path]
MATRIX = "fixture_matrix.json"
ACTUALS = "team_actuals.json"


def read(directory: Path, name: str) -> Data:
    doc: Data = json.loads((directory / name).read_bytes())
    return doc


def seal(directory: Path, name: str, doc: Data) -> None:
    path = directory / name
    path.write_text(json.dumps(doc))
    manifest = read(directory, "manifest.json")
    manifest["files"][name].update(sha256=digest(path), row_count=_file_row_count(doc, name))
    manifest["content_sha256"] = _manifest_content_sha256(manifest)
    (directory / "manifest.json").write_text(json.dumps(manifest))


@pytest.fixture(scope="module")
def original(tmp_path_factory: pytest.TempPathFactory) -> Paths:
    return _sample(tmp_path_factory.mktemp("sample"))


def _sample(root: Path, fault: str = "") -> Paths:
    paths = _sources(root, 75)
    build_decision_copy(**paths)
    a = read_evidence_forecast(paths["forecast"].read_bytes())
    live = a.manifest.live_inputs
    old = derive_run_id(a.manifest, digest(paths["forecast"]))
    db = root / "twenty.db"
    data = bootstrap()
    kickoff = "2026-08-10T13:00:00Z"
    games = [game(event=1, kickoff_time=kickoff)]
    if fault == "permuted":
        data["teams"][4]["code"], data["teams"][5]["code"] = 106, 105
        games = []
    elif fault in ("final", "reversed"):
        games = [game(id=1, event=1, kickoff_time=kickoff, team_h=5, team_a=6)]
        if fault == "reversed":
            games[0].update(
                team_h=6, team_a=5, finished=False, team_h_score=None, team_a_score=None
            )
    elif fault == "player":
        a = replace(a, rows=tuple(row.model_copy(update={"team_id": 6}) for row in a.rows))
    elif fault == "leg":
        a = replace(
            a,
            player_fixture_rows=tuple(
                row.model_copy(update={"team_id": 7}) for row in a.player_fixture_rows
            ),
        )
    raw = capture_payload("bootstrap-static", data)
    with duckdb.connect(str(db)) as con:
        apply_schema(con)
        for name, kind in sdp_metric_columns(include_mirrors=False).items():
            con.execute(f"ALTER TABLE stg_pl_sdp_team_match_stats ADD COLUMN {name} {kind}")
        write_capture(
            con,
            [raw, capture_payload("fixtures", games)],
            season=a.manifest.season,
            gw=1,
            mode="synthetic",
            captured_at=live.bootstrap_known_at,
            capture_id=live.bootstrap_capture_id,
        )
    m = a.manifest.model_copy(
        update={
            "database_sha256": digest(db),
            "component_modes": {
                **a.manifest.component_modes,
                "football_environment.provenance": '{"engine":1}',
                "player_history.provenance": '{"captures":[]}',
            },
            "live_inputs": live.model_copy(update={"bootstrap_payload_sha256": raw.sha256}),
        }
    )
    paths["forecast"].write_bytes(artifact_bytes(replace(a, manifest=m)))
    new = derive_run_id(m, digest(paths["forecast"]))
    for directory in (paths["dashboard"], paths["output"]):
        for path in directory.iterdir():
            path.write_bytes(path.read_bytes().replace(old.encode(), new.encode()))
        for name in ("team_forecast_vs_actual.json", "player_forecast_vs_actual.json"):
            registration = read(directory, name)
            registration["runs"][0]["component_modes"] = m.component_modes
            seal(directory, name, registration)
        matrix = read(directory, MATRIX)
        first = matrix["teams"][0]
        matrix["teams"].extend(
            dict(first, team_code=c, fixtures=[]) for c in range(101, 121) if c not in (105, 106)
        )
        seal(directory, MATRIX, matrix)
        actual = read(directory, ACTUALS)
        team = actual["teams"][0]
        team.update(season=m.season, team_code=101)
        team["actuals"][0].update(gw=1, fixture=61, kickoff_time=kickoff, opponent_team_code=105)
        seal(directory, ACTUALS, actual)
        for path in directory.iterdir():
            if path.name != "manifest.json":
                seal(directory, path.name, read(directory, path.name))
        validate_dashboard_json(directory)
    archive = root / "daily"
    archive.mkdir()
    return {
        "database": db,
        "forecast": paths["forecast"],
        "dashboard": paths["dashboard"],
        "decisions": paths["output"],
        "archive": archive,
    }


@pytest.fixture
def inputs(original: Paths, tmp_path: Path) -> Paths:
    return {
        "database": original["database"],
        "forecast": original["forecast"],
        "archive": original["archive"],
        "dashboard": shutil.copytree(original["dashboard"], tmp_path / "in"),
        "output": tmp_path / "out",
    }


def build(**paths: Path) -> Data:
    from fpl.publish.v31_matchup_copy import build_matchup_copy

    return build_matchup_copy(**paths)


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("permuted", "forecast club"),
        ("final", "finalized forecast fixture"),
        ("reversed", "forecast fixture identity"),
        ("player", "player club"),
        ("leg", "player club"),
    ],
)
def test_original_capture_identity(tmp_path: Path, fault: str, error: str) -> None:
    paths = _sample(tmp_path, fault)
    paths.pop("decisions")
    paths["output"] = tmp_path / "out"
    with pytest.raises(ValueError, match=error):
        build(**paths)
    assert not paths["output"].exists()


def test_preserves_pre_enriched_run(inputs: Paths) -> None:
    selected = build(**inputs)["run_id"]
    source = inputs["dashboard"]
    other = "0" * 64
    enriched = read(inputs["output"], MATRIX)["teams"]
    for team in enriched:
        team["run_id"] = team["matchup"]["run_id"] = other
        team["matchup"]["source_sha256"] = "b" * 64
    manifest = read(source, "manifest.json")
    manifest["runs"].insert(0, dict(manifest["runs"][0], run_id=other))
    manifest["run_ids"].insert(0, other)
    (source / "manifest.json").write_text(json.dumps(manifest))
    for name in ("team_forecast_vs_actual.json", "player_forecast_vs_actual.json"):
        doc = read(source, name)
        doc["runs"].insert(0, dict(doc["runs"][0], run_id=other))
        seal(source, name, doc)
    for name in ("players.json", "player_horizons.json"):
        doc = read(source, name)
        doc["players"] = [dict(player, run_id=other) for player in doc["players"]] + doc["players"]
        seal(source, name, doc)
    matrix = read(source, MATRIX)
    matrix["teams"] = enriched + matrix["teams"]
    seal(source, MATRIX, matrix)
    validate_dashboard_json(source)
    inputs["output"] = source.parent / "both"
    assert build(**inputs)["run_id"] == selected
    teams = read(inputs["output"], MATRIX)["teams"]
    assert [t for t in teams if t["run_id"] == other] == enriched
    assert sum(t["matchup"]["run_id"] == selected for t in teams) == 20


@pytest.mark.parametrize("decisions", [False, True])
def test_copy_keeps_forecast_values(original: Paths, inputs: Paths, decisions: bool) -> None:
    if decisions:
        inputs["dashboard"] = original["decisions"]
    source, out = inputs["dashboard"], inputs["output"]
    original_teams = read(source, MATRIX)["teams"]
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    summary = build(**inputs)
    assert summary["fixtures"] == 1
    assert validate_dashboard_json(out)["run_ids"] == [summary["run_id"]]
    stripped_teams = read(out, MATRIX)["teams"]
    profiles = {team["team_code"]: team.pop("matchup") for team in stripped_teams}
    assert stripped_teams == original_teams
    assert len(profiles) == 20
    assert profiles[101]["home"]["attack"]["goals"] == 2
    assert profiles[105]["away"]["defence"]["goals"] == 2
    assert profiles[101]["last_final_gw"] == 1
    assert profiles[101]["home"]["attack"]["groups"]["unclassified"] == 1
    for name, data in before.items():
        assert (source / name).read_bytes() == data
        if name not in (MATRIX, "manifest.json"):
            assert (out / name).read_bytes() == data


@pytest.mark.parametrize(
    "fault",
    [
        "empty_schedule",
        "missing",
        "rank",
        "mixed",
        "private",
        "stamp",
        "coverage",
        "digest",
        "version",
        "role",
        "duplicate",
        "opponent",
        "cutoff",
    ],
)
def test_schema(inputs: Paths, fault: str) -> None:
    build(**inputs)
    out = inputs["output"]
    doc = read(out, MATRIX)
    t = doc["teams"][0]
    profile = t["matchup"]
    if fault == "empty_schedule":
        for team in doc["teams"]:
            team["fixtures"] = []
    elif fault == "missing":
        del t["matchup"]
    elif fault == "rank":
        profile["home"]["attack"]["rank"] = 1
    elif fault == "mixed":
        profile["source_sha256"] = "a" * 64
    elif fault == "private":
        profile["path"] = "private"
    elif fault == "duplicate":
        doc["teams"].append(t)
    elif fault == "opponent":
        t["fixtures"][0]["opponent_team_code"] = 104
    elif fault == "cutoff":
        t["as_of"] = "2026-08-20T00:00:00Z"
    elif fault == "role":
        name = "team_forecast_vs_actual.json"
        registration = read(out, name)
        registration["runs"][0]["component_modes"]["forecast_role"] = "shadow"
        seal(out, name, registration)
    else:
        for team in doc["teams"]:
            team["matchup"].update(
                {
                    "stamp": {"bootstrap_known_at": "2026-08-22T00:00:00Z"},
                    "coverage": {"revised_kickoffs": 2},
                    "digest": {"source_sha256": "invalid"},
                    "version": {"schema_version": True},
                }[fault]
            )
    seal(out, MATRIX, doc)
    with pytest.raises(DashboardJsonError):
        validate_dashboard_json(out)


@pytest.mark.parametrize(
    "fault",
    [
        "venue",
        "club",
        "forecast",
        "score",
        "kickoff",
        "wrong_day",
        "fixture_id",
        "wrong_player_club",
        "artifact",
        "nested",
        "nested_archive",
        "exists",
        "already",
        "extra",
        "database",
    ],
)
def test_rejects_mismatch(inputs: Paths, fault: str) -> None:
    d = inputs["dashboard"]
    if fault in ("venue", "club", "forecast"):
        matrix = read(d, MATRIX)
        t = matrix["teams"][0]
        if fault == "club":
            matrix["teams"][-1]["team_code"] = 200
        else:
            t["fixtures"][0].update(
                {"venue": {"was_home": False}, "forecast": {"lambda_for": 1.1}}[fault]
            )
        seal(d, MATRIX, matrix)
    elif fault == "wrong_player_club":
        players = read(d, "players.json")
        players["players"][0]["team_code"] = 110
        seal(d, "players.json", players)
    elif fault in ("score", "kickoff", "wrong_day", "fixture_id"):
        actual = read(d, ACTUALS)
        actual["teams"][0]["actuals"][0].update(
            {
                "score": {"goals_for": 0},
                "kickoff": {"kickoff_time": "2026-08-10T14:00:00Z"},
                "wrong_day": {"gw": 2},
                "fixture_id": {"fixture": 62},
            }[fault]
        )
        seal(d, ACTUALS, actual)
    elif fault == "artifact":
        path = d.parent / "other.jsonl"
        path.write_bytes(inputs["forecast"].read_bytes().replace(b'"commit"', b'"other"'))
        inputs["forecast"] = path
    elif fault == "database":
        inputs["database"] = inputs["forecast"]
    elif fault == "already":
        build(**inputs)
        inputs.update(dashboard=inputs["output"], output=d.parent / "again")
    elif fault == "exists":
        inputs["output"] = d
    elif fault == "extra":
        (d / "extra").touch()
    else:
        inputs["output"] = (d if fault == "nested" else inputs["archive"]) / "new"
    with pytest.raises((ValueError, DashboardJsonError)):
        build(**inputs)
    if fault != "exists":
        assert not inputs["output"].exists()


@pytest.mark.parametrize("projection", ["public", "tampered", "partial"])
def test_projected_provenance(inputs: Paths, projection: str) -> None:
    d = inputs["dashboard"]
    for name in ("team_forecast_vs_actual.json", "player_forecast_vs_actual.json"):
        doc = read(d, name)
        modes = doc["runs"][0]["component_modes"]
        for k in ("football_environment.provenance", "player_history.provenance"):
            if projection == "partial" and k.startswith("player"):
                continue
            modes[k + "_sha256"] = hashlib.sha256(modes.pop(k).encode()).hexdigest()
        if projection == "tampered":
            modes["player_history.provenance_sha256"] = "0" * 64
        seal(d, name, doc)
    if projection == "public":
        assert build(**inputs)["clubs"] == 20
    else:
        with pytest.raises(ValueError, match="modes or provenance"):
            build(**inputs)
        assert not inputs["output"].exists()


def test_install_failure(inputs: Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object) -> None:
        raise OSError("install failed")

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="install failed"):
        build(**inputs)
    assert not inputs["output"].exists()
    assert not list(inputs["output"].parent.glob(".v31-*"))


def test_cli(inputs: Paths, capsys: pytest.CaptureFixture[str]) -> None:
    from fpl.jobs.build_v31_matchups import main

    args = [s for name, p in inputs.items() for s in ("--" + name, str(p))]
    assert main(args) == 0
    assert set(json.loads(capsys.readouterr().out)) == {
        "run_id",
        "clubs",
        "fixtures",
        "last_final_gw",
        "revised_kickoffs",
    }
    assert main(args) == 2
    assert str(inputs["output"]) not in capsys.readouterr().err
