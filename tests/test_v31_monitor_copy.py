"""Offline checks for a subset dashboard and its complete deadline evidence."""

import json
from pathlib import Path
from typing import Any

import pytest

from fpl.jobs.build_v31_monitor import main
from fpl.publish import dashboard_json as dashboard
from fpl.publish.dashboard_scope import scope_public_documents
from fpl.publish.export import _canonical_json_bytes, _sha256_bytes
from fpl.publish.public_dashboard import (
    PublicDashboardPackageError,
    _assert_public_safe,
    package_public_dashboard,
)
from fpl.publish.v31_monitor_copy import build_monitor_copy
from tests.test_public_dashboard import _documents, _write_generation
from tests.test_v31_deadline_inputs import sources

type Data = dict[str, Any]
PAIR = (dashboard.PLAYER_FORECAST_VS_ACTUAL_FILENAME, dashboard.TEAM_FORECAST_VS_ACTUAL_FILENAME)


def read(path: Path) -> Data:
    return json.loads(path.read_bytes())


def seal(directory: Path, name: str, document: Data) -> None:
    path = directory / "manifest.json"
    manifest = read(path)
    payload = _canonical_json_bytes(document)
    (directory / name).write_bytes(payload)
    manifest["files"][name]["sha256"] = _sha256_bytes(payload)
    manifest["files"][name]["row_count"] = dashboard._file_row_count(document, name)
    manifest["content_sha256"] = dashboard._manifest_content_sha256(manifest)
    path.write_bytes(_canonical_json_bytes(manifest))


@pytest.fixture
def inputs(tmp_path: Path) -> Data:
    args = sources(tmp_path)
    metadata = args.pop("dashboard_manifest")
    header = metadata["runs"][0]
    root = tmp_path / "legacy"
    docs = _documents()
    docs["summary.json"]["latest_run"] = header
    for name, key in (
        ("next_gw.json", "plans"),
        ("optimizer_audit.json", "plans"),
        ("summary.json", "optimizer_plans"),
    ):
        for plan in docs[name][key]:
            plan["forecast_run_id"] = header["run_id"]
    for name, key in (
        ("fixture_matrix.json", "teams"),
        ("players.json", "players"),
        ("player_horizons.json", "players"),
    ):
        docs[name][key][0]["run_id"] = header["run_id"]
    docs["player_horizons.json"]["players"][0]["horizons"] = [
        [2, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    ]
    bi = args["bi"]
    table = dashboard._read_source_table(bi, read(bi / "manifest.json"), "dim_forecast_run")
    row = next(r for r in table.iter_rows(named=True) if r["run_id"] == header["run_id"])
    for name in PAIR:
        docs[name]["runs"] = [dict(dashboard._run_base(row), coverage={"scored_rows": 0})]
    _write_generation(root, docs, [header])
    path = root / "manifest.json"
    manifest = dict(read(path), **metadata)
    manifest["content_sha256"] = dashboard._manifest_content_sha256(manifest)
    path.write_bytes(_canonical_json_bytes(manifest))
    dashboard.validate_dashboard_json(root)
    return dict(args, dashboard=root, output=tmp_path / "new")


def test_copy_is_additive(inputs: Data, tmp_path: Path) -> None:
    src, out = inputs["dashboard"], inputs["output"]
    original = {p.name: p.read_bytes() for p in src.iterdir()}
    result = build_monitor_copy(**inputs)
    manifest = dashboard.validate_dashboard_json(out)
    reports = []
    for name, payload in original.items():
        assert (src / name).read_bytes() == payload
        if name in PAIR:
            doc = read(out / name)
            reports.append(doc.pop("deadline_monitor"))
            assert doc == json.loads(payload)
        elif name != "manifest.json":
            assert (out / name).read_bytes() == payload
    assert reports[0] == reports[1]
    assert reports[0]["anchor_run_id"] == manifest["run_ids"][0]
    assert len(reports[0]["origins"]) == 2
    assert reports[0]["origins"][0]["run_id"] not in manifest["run_ids"]
    assert str(tmp_path) not in str(result)
    public = tmp_path / "public"
    package_public_dashboard(src, public, tmp_path / "public.zip", mobile_scope=True)
    with pytest.raises(PublicDashboardPackageError, match="unsupported top-level"):
        package_public_dashboard(out, tmp_path / "repacked", tmp_path / "again.zip")
    docs = {name: read(out / name) for name in manifest["files"]}
    scope_public_documents(docs, manifest)
    for name in PAIR:
        _assert_public_safe(docs[name])
        assert docs[name]["deadline_monitor"] == reports[0]
    with pytest.raises(ValueError, match="already contains"):
        build_monitor_copy(**dict(inputs, dashboard=out, output=tmp_path / "again"))


@pytest.mark.parametrize(
    "fault", ["missing", "different", "private", "anchor", "registration", "shadow", "clock"]
)
def test_resealed_pair_fails_closed(inputs: Data, fault: str) -> None:
    out = inputs["output"]
    build_monitor_copy(**inputs)
    for name in PAIR:
        doc = read(out / name)
        report = doc["deadline_monitor"]
        if fault == "missing":
            del doc["deadline_monitor"]
        elif fault == "different":
            report["source_sha256"] = "a" * 64
        elif fault == "private":
            report["origins"][0]["manager_id"] = 123
        elif fault == "anchor":
            report["anchor_run_id"] = "a" * 64
        elif fault == "registration":
            doc["runs"][0]["run_id"] = "b" * 64
        elif fault == "shadow":
            doc["runs"][0]["component_modes"]["forecast_role"] = "shadow_incumbent"
        else:
            doc["runs"][0]["created_at"] = "2026-08-25T00:00:00+00:00"
        seal(out, name, doc)
        if fault in ("different", "missing", "registration"):
            break
    with pytest.raises(dashboard.DashboardJsonError, match="deadline"):
        dashboard.validate_dashboard_json(out)


@pytest.mark.parametrize("fault", ["digest", "modes", "extra", "dashboard", "bi", "existing"])
def test_copy_rejects_invalid_inputs(inputs: Data, fault: str) -> None:
    root = inputs["dashboard"]
    if fault == "digest":
        path = root / PAIR[0]
        path.write_bytes(path.read_bytes() + b" ")
    elif fault == "modes":
        for name in PAIR:
            doc = read(root / name)
            doc["runs"][0]["component_modes"]["extra"] = "unexpected"
            seal(root, name, doc)
    elif fault == "extra":
        (root / "extra").mkdir()
    elif fault == "existing":
        inputs["output"].mkdir()
    else:
        inputs["output"] = inputs[fault] / "nested"
    with pytest.raises((ValueError, dashboard.DashboardJsonError)):
        build_monitor_copy(**inputs)
    assert inputs["output"].exists() == (fault == "existing")


def test_atomic_failure(
    inputs: Data, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(self: Path, target: Path) -> None:
        raise OSError(str(target))

    monkeypatch.setattr(Path, "rename", fail)
    args = [
        token
        for key, value in inputs.items()
        if key != "history"
        for token in ("--" + key, str(value))
    ]
    assert main([*args, "--history", *map(str, inputs["history"])]) == 2
    err = capsys.readouterr().err
    out = inputs["output"]
    assert "OSError" in err and str(out) not in err
    assert not out.exists() and not list(out.parent.glob(".v31-*"))
    dashboard.validate_dashboard_json(inputs["dashboard"])


@pytest.mark.parametrize("fault", ["provenance", "status", "none"])
def test_visible_earlier_registration(inputs: Data, fault: str) -> None:
    root, bi = inputs["dashboard"], inputs["bi"]
    table = dashboard._read_source_table(bi, read(bi / "manifest.json"), "dim_forecast_run")
    earlier = max(
        (
            row
            for row in table.iter_rows(named=True)
            if row["gw_from"] == 1
            and json.loads(row["component_modes"])["forecast_role"] == "primary"
        ),
        key=lambda row: row["created_at"],
    )
    registration = dashboard._run_base(earlier)
    if fault == "provenance":
        registration["component_modes"]["player_history.provenance_sha256"] = "b" * 64
    elif fault == "status":
        registration["status"] = "unexpected"
    for name in PAIR:
        doc = read(root / name)
        doc["runs"].append(registration)
        seal(root, name, doc)
    dashboard.validate_dashboard_json(root)
    if fault == "none":
        build_monitor_copy(**inputs)
        dashboard.validate_dashboard_json(inputs["output"])
    else:
        with pytest.raises(ValueError, match=fault):
            build_monitor_copy(**inputs)
        assert not inputs["output"].exists()
