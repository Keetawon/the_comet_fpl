"""Synthetic, offline checks of forecast copy identity and timing."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from fpl.artifacts.prospective_points import artifact_bytes
from fpl.jobs.audit_v3_forecast import main
from fpl.validate.v3_forecast_audit import audit_forecast
from tests.test_prospective_points_artifact import HASH, _artifact
from tests.test_v3_market_comparison import forecast

type Data = dict[str, Any]


def pair(**modes: str) -> tuple[bytes, Data]:
    artifact = _artifact()
    manifest = artifact.manifest.model_copy(
        update={"component_modes": {"forecast_role": "primary", **modes}}
    )
    blob = artifact_bytes(replace(artifact, manifest=manifest))
    return blob, {
        "original": {
            "run_id": "v3-run",
            "artifact_sha256": hashlib.sha256(blob).hexdigest(),
            "recorded_at": "2026-08-21T17:35:00Z",
            "official_deadline": "2026-08-21T18:00:00Z",
        },
        "copy": {
            "run_id": "v3-run",
            "season": "2026-27",
            "origin_gw": 1,
            "as_of": "2026-08-21T17:30:00Z",
            "role": "primary",
            "bootstrap_payload_sha256": HASH,
            "bootstrap_known_at": "2026-08-03T00:00:00Z",
            "bootstrap_next_gw": 1,
            "schedule_capture_ids": ["capture-1"],
            "rows": [
                {
                    "gw": 1,
                    "code": 101,
                    "fixture_ids": [11, 10],
                    "raw_xp": 1.25,
                    "adjusted_xp": 0.3125,
                },
                *[
                    {"gw": gw, "code": code, "fixture_ids": [], "raw_xp": 0, "adjusted_xp": 0}
                    for gw, code in [(1, 202), (2, 202), (2, 101)]
                ],
            ],
        },
    }


def audit(blob: bytes, data: Data) -> Data:
    return audit_forecast(blob, json.dumps(data).encode())


def test_reordered_double_blank_and_equal_xp_do_not_depend_on_input_order() -> None:
    blob, data = pair()
    result = audit(blob, data)
    assert result["status"] == "matched"
    assert result["counts"]["checked"] == 4
    assert result["player_model"] == "unknown"
    assert result["fixture_engines"] == {"10": "unknown", "11": "unknown"}
    data["copy"]["rows"].reverse()
    assert audit(blob, data) == result
    data["copy"]["rows"][0]["raw_xp"] = 1e-8
    assert audit(blob, data)["status"] == "matched"


def test_direct_engine_evidence_is_per_fixture() -> None:
    provenance = {
        "football_engine_v3": {
            "config_sha256": HASH,
            "fixtures": {"10": {"lambda_home": 1.2, "lambda_away": 0.9}},
        }
    }
    blob, data = pair(
        **{
            "player_components.model": "comet_v3_full_engine",
            "football_environment.provenance": json.dumps(provenance),
        }
    )
    result = audit(blob, data)
    assert result["player_model"] == "comet_v3_full_engine"
    assert result["fixture_engines"] == {"10": "football_engine_v3", "11": "unknown"}


@pytest.mark.parametrize(
    ("section", "key", "value", "reason"),
    [
        ("original", "artifact_sha256", "b" * 64, "artifact_sha256_mismatch"),
        ("original", "recorded_at", "2026-08-21T18:00:01Z", "recorded_after_deadline"),
        ("copy", "run_id", "other", "run_id_mismatch"),
        ("copy", "season", "2025-26", "season_mismatch"),
        ("copy", "role", "shadow_incumbent", "role_mismatch"),
        ("copy", "origin_gw", 2, "origin_gw_mismatch"),
        ("copy", "bootstrap_payload_sha256", "b" * 64, "bootstrap_payload_sha256_mismatch"),
        ("copy", "bootstrap_known_at", "2026-08-21T18:00:01Z", "copy_bootstrap_after_deadline"),
        ("copy", "bootstrap_known_at", "2026-08-21T17:31:00Z", "copy_bootstrap_after_cutoff"),
        ("copy", "bootstrap_next_gw", 2, "bootstrap_next_gw_mismatch"),
        ("copy", "schedule_capture_ids", ["capture-2"], "schedule_capture_ids_mismatch"),
        ("copy", "as_of", "2026-08-21T17:29:00Z", "as_of_mismatch"),
    ],
)
def test_metadata_even_when_values_match(
    section: str, key: str, value: object, reason: str
) -> None:
    blob, data = pair()
    data[section][key] = value
    result = audit(blob, data)
    assert result["status"] == "invalid"
    assert reason in result["reasons"]


def test_legacy_timing_and_missing_source_are_incomplete() -> None:
    blob, data = pair()
    data["original"]["recorded_at"] = "2026-08-21T17:20:00Z"
    del data["copy"]["bootstrap_known_at"]
    result = audit(blob, data)
    assert result["status"] == "incomplete"
    assert "legacy_cutoff_after_recording" in result["review"]
    assert "copy.bootstrap_known_at" in result["missing"]


@pytest.mark.parametrize(
    ("key", "value"), [("fixture_ids", [10]), ("adjusted_xp", 0.5), ("raw_xp", 1.251)]
)
def test_discrepancies_are_independent(key: str, value: object) -> None:
    blob, data = pair()
    data["copy"]["rows"][0][key] = value
    result = audit(blob, data)
    assert result["status"] == "invalid"
    for field in ("raw_xp", "adjusted_xp", "fixture_ids"):
        assert result["counts"][field + "_mismatch"] == int(field == key)
    assert result["discrepancies"][0]["code"] == 101


def test_duplicate_cannot_mask_missing_or_extra_key() -> None:
    blob, data = pair()
    rows = data["copy"]["rows"]
    rows[1]["code"] = 999
    rows.append(rows[0])
    result = audit(blob, data)
    assert result["status"] == "invalid"
    assert {"duplicate_key", "missing_key", "extra_key"} <= set(result["reasons"])
    assert result["counts"]["checked"] == 2


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("actual", 1),
        ("raw_xp", float("nan")),
        ("code", True),
        ("fixture_ids", [10, 10]),
        ("adjusted_xp", "1"),
    ],
)
def test_contract_rejects_invalid_rows(key: str, value: object) -> None:
    blob, data = pair()
    data["copy"]["rows"][0][key] = value
    with pytest.raises(ValueError, match=key):
        audit(blob, data)


def test_cli_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    blob, data = pair()
    path = tmp_path / "forecast"
    path.write_bytes(blob)
    comparison = tmp_path / "comparison"
    args = ["--forecast", str(path), "--comparison", str(comparison)]
    for value, exit_code in [("2026-08-21T17:35:00Z", 0), (None, 1), ("2026-08-21T17:35:00", 2)]:
        data["original"]["recorded_at"] = value
        comparison.write_text(json.dumps(data))
        assert main(args) == exit_code
        output = capsys.readouterr()
        if exit_code == 2:
            assert "UTC" in output.err
        else:
            assert json.loads(output.out)["status"] == (
                "matched" if exit_code == 0 else "incomplete"
            )
    assert path.read_bytes() == blob


@pytest.mark.parametrize("role", ["shadow_incumbent", "arbitrary"])
def test_matching_labels_cannot_make_a_shadow_or_unknown_run_primary(role: str) -> None:
    blob, data = pair(forecast_role=role)
    data["copy"]["role"] = role
    assert "ineligible_role" in audit(blob, data)["reasons"]


def test_ambiguous_artifact_keys_are_rejected() -> None:
    blob, data = pair()
    lines = blob.splitlines()
    lines[-1] = lines[-2]
    with pytest.raises(ValueError, match="duplicate"):
        audit(b"\n".join(lines), data)
    with pytest.raises(ValueError, match="duplicate"):
        audit(blob.replace(b'"code":101', b'"code":202,"code":101', 1), data)


def test_tied_projected_values_use_stable_code_for_discrepancy_order() -> None:
    blob, data = pair()
    for row in data["copy"]["rows"]:
        if row["gw"] == 2:
            row["raw_xp"] = 1
    result = audit(blob, data)
    assert [d["code"] for d in result["discrepancies"]] == [101, 202]


def test_bad_original_source_cannot_pass_even_if_copy_agrees() -> None:
    blob, data = pair()
    blob = blob.replace(b"2026-08-03T00:00:00", b"2026-08-21T17:40:00")
    data["original"]["artifact_sha256"] = hashlib.sha256(blob).hexdigest()
    data["copy"]["bootstrap_known_at"] = "2026-08-21T17:40:00Z"
    assert {
        "original_bootstrap_after_cutoff",
        "original_bootstrap_after_recording",
        "copy_bootstrap_after_recording",
    } <= set(audit(blob, data)["reasons"])


def test_incomplete_engine_evidence_remains_unknown() -> None:
    provenance = {
        "football_engine_v3": {"fixtures": {"10": {"lambda_home": 1.2, "lambda_away": 0.9}}}
    }
    blob, data = pair(**{"football_environment.provenance": json.dumps(provenance)})
    assert audit(blob, data)["fixture_engines"]["10"] == "unknown"


def test_non_object_artifact_line_is_an_input_error() -> None:
    blob, data = pair()
    with pytest.raises(ValueError, match="object"):
        audit(blob + b"[]\n", data)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("expected_bonus", float("inf")),
        ("kickoff_times", ["2026-08-22T14:00:00", "2026-08-24T19:00:00Z"]),
    ],
)
def test_original_values_must_be_finite_and_times_utc(field: str, value: object) -> None:
    blob, data = pair()
    lines = blob.splitlines()
    lines[1] = json.dumps({**json.loads(lines[1]), field: value}).encode()
    with pytest.raises(ValueError, match=r"finite|UTC"):
        audit(b"\n".join(lines), data)


def test_inconsistent_original_roster_cannot_be_certified_by_copying_it() -> None:
    blob, data = pair()
    lines = blob.splitlines()
    lines[-1] = json.dumps({**json.loads(lines[-1]), "code": 777}).encode()
    blob = b"\n".join(lines)
    data["original"]["artifact_sha256"] = hashlib.sha256(blob).hexdigest()
    data["copy"]["rows"][2]["code"] = 777
    assert "original_roster_mismatch" in audit(blob, data)["reasons"]


@pytest.mark.parametrize(
    ("index", "key", "value"),
    [
        (1, "gw", True),
        (1, "code", "101"),
        (1, "fixture_ids", [10.0, 11]),
        (1, "expected_bonus", "Infinity"),
        (1, "expected_points", "1.25"),
        (0, "schema_version", True),
        (0, "worktree_clean", 1),
        (0, "gw_from", True),
        (0, "as_of", "2026-08-21T17:30:00.0000009Z"),
        (1, "kickoff_times", ["2026-08-22T14:00:00.0000009Z", "2026-08-24T19:00:00Z"]),
    ],
)
def test_original_cannot_match_through_type_or_time_coercion(
    index: int, key: str, value: object
) -> None:
    blob, data = pair()
    lines = blob.splitlines()
    lines[index] = json.dumps({**json.loads(lines[index]), key: value}).encode()
    blob = b"\n".join(lines)
    data["original"]["artifact_sha256"] = hashlib.sha256(blob).hexdigest()
    with pytest.raises(ValueError, match=key + "|UTC"):
        audit(blob, data)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), "-Infinity"])
def test_nonfinite_embedded_diagnostics_cannot_match(value: object) -> None:
    provenance = {
        "football_engine_v3": {"fixtures": {"10": {"lambda_home": value, "lambda_away": 1.0}}}
    }
    blob, data = pair(**{"football_environment.provenance": json.dumps(provenance)})
    with pytest.raises(ValueError, match="finite"):
        audit(blob, data)


@pytest.mark.parametrize("legacy", [True, False])
@pytest.mark.parametrize("defect", ["none", "config", "lambda", "cs"])
def test_engine_diagnostics_must_agree_with_contract_and_sides(legacy: bool, defect: str) -> None:
    lines = forecast().splitlines()
    manifest = json.loads(lines[0])
    modes = manifest["component_modes"]
    provenance = json.loads(modes["football_environment.provenance"])
    engine = provenance["football_engine_v3"]
    if legacy:
        for record in engine["fixtures"].values():
            del record["score_evidence"]
    if defect == "config":
        engine["config_sha256"] = "b" * 64
    elif defect != "none":
        engine["fixtures"]["10"][defect + "_away"] = 0.1
    modes["football_environment.provenance"] = json.dumps(provenance)
    lines[0] = json.dumps(manifest).encode()
    blob = b"\n".join(lines)
    _, data = pair()
    data["original"]["artifact_sha256"] = hashlib.sha256(blob).hexdigest()
    data["copy"]["rows"] = []
    if not legacy and defect != "none":
        with pytest.raises(ValueError, match="V3 score evidence"):
            audit(blob, data)
        return
    report = audit(blob, data)
    assert report["status"] == "incomplete"  # The synthetic market fixture has no player roster.
    expected = "football_engine_v3" if defect == "none" else "unknown"
    assert report["fixture_engines"]["10"] == expected
    if legacy and defect in {"lambda", "cs"}:
        assert report["fixture_engines"]["11"] == "football_engine_v3"


@pytest.mark.parametrize("field", ["football_environment.primary", "player_components.model"])
def test_explicit_legacy_conflict_without_contract_keeps_copy_matched(field: str) -> None:
    record = {"lambda_home": 1.2, "lambda_away": 0.9}
    provenance = {"football_engine_v3": {"config_sha256": HASH, "fixtures": {"10": record}}}
    blob, data = pair(**{field: "other", "football_environment.provenance": json.dumps(provenance)})
    report = audit(blob, data)
    assert report["status"] == "matched"
    assert report["fixture_engines"]["10"] == "unknown"


def test_null_score_evidence_is_an_input_error() -> None:
    record = {"lambda_home": 1.2, "lambda_away": 0.9, "score_evidence": None}
    provenance = {"football_engine_v3": {"config_sha256": HASH, "fixtures": {"10": record}}}
    blob, data = pair(**{"football_environment.provenance": json.dumps(provenance)})
    with pytest.raises(ValueError, match="V3 score evidence"):
        audit(blob, data)
