"""Install a new dashboard copy with identical player and team deadline reports."""

import json
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fpl.publish import dashboard_json
from fpl.publish.dashboard_refresh import _public_metadata
from fpl.publish.export import _canonical_json_bytes, _sha256_bytes
from fpl.publish.v31_deadline_inputs import load_deadline_inputs
from fpl.publish.v31_deadline_monitor import deadline_monitor, validate_monitor
from fpl.publish.v31_matchup_copy import _registration
from fpl.publish.v31_player_decisions import _match, _one
from fpl.validate.v3_evidence_input import unique_fields, utc_instant

type Data = dict[str, Any]
_PAIR = (
    dashboard_json.PLAYER_FORECAST_VS_ACTUAL_FILENAME,
    dashboard_json.TEAM_FORECAST_VS_ACTUAL_FILENAME,
)


def _documents(directory: Path) -> dict[str, Data]:
    return {
        name: json.loads((directory / name).read_bytes(), object_pairs_hook=unique_fields)
        for name in _PAIR
    }


def validate_monitor_pair(directory: Path, manifest: Data) -> None:
    """Check both reports and their shared registration without needing the original files."""
    documents = _documents(directory)
    first, second = (documents[name]["deadline_monitor"] for name in _PAIR)
    validate_monitor(first, manifest)
    validate_monitor(second, manifest)
    if _canonical_json_bytes(first) != _canonical_json_bytes(second):
        raise ValueError("different deadline reports")
    _visible_registrations(documents, first)


def _visible_registrations(documents: dict[str, Data], report: Data) -> dict[str, Data]:
    visible = {row["run_id"] for doc in documents.values() for row in doc["runs"]}
    registrations = {}
    for origin in report["origins"]:
        rid = origin["run_id"]
        if rid != report["anchor_run_id"] and rid not in visible:
            continue
        # Earlier accuracy registrations can survive mobile scoping without a planning row.
        row = _registration(
            documents,
            dict(
                origin,
                season=report["season"],
                gw_from=origin["gw"],
                gw_to=origin["leads"][-1]["target_gw"],
            ),
        )
        if utc_instant(row["created_at"]) != utc_instant(origin["created_at"]):
            raise ValueError("different deadline recording time")
        registrations[rid] = row
    return registrations


def _attach(
    directory: Path,
    manifest: Data,
    bi: Path,
    forecast: Path,
    database: Path,
    history: Sequence[Path],
) -> Data:
    docs = _documents(directory)
    if any("deadline_monitor" in doc for doc in docs.values()):
        raise ValueError("dashboard already contains a deadline monitor")
    inputs = load_deadline_inputs(
        dashboard_manifest=manifest, bi=bi, forecast=forecast, database=database, history=history
    )
    _one(manifest["runs"], inputs.anchor_run_id)
    report = deadline_monitor(inputs)
    registrations = _visible_registrations(docs, report)
    for origin in inputs.origins:
        if origin.run_id not in registrations:
            continue
        registration = registrations[origin.run_id]
        original = origin.artifact.manifest
        _match(registration, status=original.status)
        projected = dict(original.component_modes)
        _public_metadata({"component_modes": projected}, set())
        if registration["component_modes"] not in (original.component_modes, projected):
            raise ValueError("different forecast modes or provenance")
    for name, doc in docs.items():
        doc["deadline_monitor"] = report
        payload = _canonical_json_bytes(doc)
        (directory / name).write_bytes(payload)
        manifest["files"][name]["sha256"] = _sha256_bytes(payload)
    manifest["content_sha256"] = dashboard_json._manifest_content_sha256(manifest)
    (directory / dashboard_json.MANIFEST_FILENAME).write_bytes(_canonical_json_bytes(manifest))
    return {
        "anchor_run_id": inputs.anchor_run_id,
        "origins": len(inputs.origins),
        "locked": sum(o.locked for o in inputs.origins),
    }


def build_monitor_copy(
    *,
    dashboard: Path,
    bi: Path,
    forecast: Path,
    database: Path,
    output: Path,
    history: Sequence[Path] = (),
) -> Data:
    """Install a new validated generation without modifying any retained input."""
    if output.is_symlink() or output.exists():
        raise ValueError("output must be new")
    dashboard = dashboard.resolve(strict=True)
    bi = bi.resolve(strict=True)
    output = output.resolve()
    if output.is_relative_to(dashboard) or output.is_relative_to(bi):
        raise ValueError("output cannot be inside either source directory")
    names = {dashboard_json.MANIFEST_FILENAME, *dashboard_json._FILE_LIST_KEY}
    entries = list(dashboard.iterdir())
    if {entry.name for entry in entries} != names or any(
        entry.is_symlink() or not entry.is_file() for entry in entries
    ):
        raise ValueError("expected a flat dashboard directory with only the approved files")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".v31-") as temp:
        stage = Path(temp) / "copy"
        stage.mkdir()
        for entry in entries:
            shutil.copyfile(entry, stage / entry.name)
        manifest = dashboard_json.validate_dashboard_json(stage)
        result = _attach(stage, manifest, bi, forecast, database, history)
        dashboard_json.validate_dashboard_json(stage)
        if output.exists() or output.is_symlink():
            raise ValueError("output appeared during build")
        stage.rename(output)
    return result
