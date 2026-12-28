"""Synthetic prospective forecasts using cutoff-known inputs and both V3 player arms."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from fpl.artifacts.prospective_points import (
    artifact_bytes,
    gameweek_multiplier,
    read_artifact_bytes,
)
from fpl.availability import ban_end, cleared
from fpl.config import config_dir
from fpl.jobs import pre_deadline_forecast, record_sdp_evidence, refresh_dashboard
from fpl.jobs.capture_sdp_workload import DDL
from fpl.jobs.prospective_points_v1 import build_prospective_artifact, predict_prospective_points
from fpl.models.v3_production_adapter import load_v3_engine_config
from fpl.optimize.rules import load_squad_rules
from fpl.optimize.squad import ArtifactIndex, row_utility
from fpl.storage import sdp_evidence
from fpl.storage.db import connect, initialise
from fpl.storage.sdp_runtime import SdpState, SdpStateRow
from fpl.validate.v3_fixture_availability import audit_availability
from fpl.validate.v3_forecast_audit import _engines
from tests.test_prospective_points_v1 import AS_OF, _basic_db, _fixture, _player
from tests.test_sdp_evidence import _capture


def healthy_state():
    # Prior-season history is present. There are no required current-season matches at GW1.
    return SdpState(
        rows=[
            SdpStateRow(
                "2025-26",
                38,
                900,
                club,
                opponent,
                club == 101,
                AS_OF - timedelta(days=90),
                (1.0,) * 5,
                {},
                {"known_at": AS_OF.isoformat()},
            )
            for club, opponent in ((101, 102), (102, 101))
        ]
    )


def forecast(news="Suspended until 24 Aug", *, state=None):
    con = _basic_db(
        players=[
            _player(11, 1001, 3, 1, status="s", chance=0) | {"news": news},
            _player(12, 1002, 4, 2),
            _player(13, 1003, 2, 3, status="i", chance=0) | {"news": "Expected back 23 Aug"},
        ],
        fixtures=[
            _fixture(501, 1, 2),
            _fixture(502, 3, 1, event=2),
            _fixture(503, 1, 2, event=2) | {"kickoff_time": "2026-08-24T14:00:00Z"},
            _fixture(504, 2, 1, event=3) | {"kickoff_time": "2026-08-25T14:00:00Z"},
            _fixture(505, 1, 3, event=5),
        ],
        history=[(1001, "MID", 1, 2, True), (1002, "FWD", 2, 1, False)],
    )
    con.execute(DDL)
    con.execute("""CREATE TABLE raw_players (season VARCHAR, code VARCHAR, penalties_order VARCHAR,
        corners_and_indirect_freekicks_order VARCHAR, direct_freekicks_order VARCHAR)""")
    with (
        con,
        patch("fpl.storage.sdp_runtime.load_sdp_state", return_value=state or healthy_state()),
        patch(
            "fpl.models.sdp_environment.FrozenSdpModel.load",
            side_effect=ValueError("synthetic V2 failure"),
        ),
    ):
        return predict_prospective_points(
            con,
            as_of=AS_OF,
            season="2026-27",
            gw_from=1,
            gw_to=5,
            draws=1400,
            player_components="v3",
            football_environment_primary="sdp_v2",
        )


def artifact(result):
    # Synthetic provenance only. No operational files or registrations.
    return read_artifact_bytes(
        artifact_bytes(
            build_prospective_artifact(
                replace(result, archive_sha256="a" * 64, commit_sha="deadbeef", worktree_clean=True)
            )
        )
    )


def test_dated_ban_both_arms_dgw_blank_and_optimizer():
    result = forecast()
    _, active_sha = load_v3_engine_config(config_dir())
    for arm in (result, result.shadow_incumbent):
        rows = {r.fixture: r for r in arm.records if r.code == 1001}
        assert [r.availability_multiplier for r in rows.values()] == [0, 0, 1, 1, 1]
        assert rows[502].distribution[0] == 1 and not any(rows[502].distribution[1:])
        assert all(r.availability_multiplier == 0 for r in arm.records if r.code == 1003)
        a = artifact(arm)
        assert a.manifest.component_modes["availability.rule"] == "dated_suspension_v1"
        assert a.manifest.component_modes["player_components.gk_bps_residual"] == "saves_only_v2"
        assert a.manifest.contracts["player_components"].sha256 == active_sha
        index = ArtifactIndex.build(a, load_squad_rules())
        weeks = [index.rows[1001, gw] for gw in index.gws]
        assert [w.availability_multiplier for w in weeks] == [0, 1, 1, 0, 1]
        assert weeks[1].fixture_ids == (502, 503)
        assert row_utility(weeks[1], 0) == rows[503].expected_points > 0
        assert row_utility(weeks[2], 0) > 0
        assert row_utility(weeks[0], 0) == row_utility(weeks[3], 0) == 0


def test_dated_audit_reconciles_bootstrap_and_rejects_legacy_relabelling():
    a = artifact(forecast())
    raw = json.dumps(
        {
            "events": [{"id": 1, "is_next": True}],
            "teams": [{"id": i, "code": 100 + i} for i in (1, 2, 3)],
            "elements": [
                {
                    "code": r.code,
                    "team": r.team_id,
                    "status": r.availability_status,
                    "chance_of_playing_next_round": r.chance_of_playing,
                    "news": "Suspended until 24 Aug" if r.code == 1001 else None,
                }
                for r in a.rows
                if r.gw == 1
            ],
        }
    ).encode()
    live = a.manifest.live_inputs.model_copy(
        update={"bootstrap_payload_sha256": hashlib.sha256(raw).hexdigest()}
    )
    manifest = a.manifest.model_copy(update={"live_inputs": live})
    data = artifact_bytes(replace(a, manifest=manifest))
    rows = audit_availability(data, raw, code=1001)["rows"]
    assert [r["availability_multiplier"] for r in rows] == [0, 1, 1, 0, 1]
    with pytest.raises(ValueError, match="bound bootstrap"):
        audit_availability(data)
    modes = dict(manifest.component_modes)
    del modes["availability.rule"]
    with pytest.raises(ValueError, match="original chance"):
        audit_availability(
            artifact_bytes(
                replace(a, manifest=manifest.model_copy(update={"component_modes": modes}))
            ),
            raw,
        )


@pytest.mark.parametrize(
    ("status", "news"),
    [
        ("s", "Suspended until 1 Jan"),
        ("n", "Ineligible to face parent club - Expected back 1 Jan"),
    ],
)
def test_eligibility_uses_season_year_and_london_kickoff(status, news):
    end = ban_end(status, 0, news, 2026)
    assert end.isoformat() == "2027-01-01"
    assert not cleared(datetime(2026, 12, 31, 23, 59, tzinfo=UTC), end)
    assert cleared(datetime(2027, 1, 1, tzinfo=UTC), end)
    assert cleared(datetime(2027, 1, 2, tzinfo=UTC), end)
    summer = ban_end("s", 0, "Suspended until 25 Aug", 2026)
    assert cleared(datetime(2026, 8, 24, 23, tzinfo=UTC), summer)
    with pytest.raises(ValueError, match="timezone"):
        cleared(datetime(2026, 8, 25), summer)


@pytest.mark.parametrize(
    ("status", "chance", "news"),
    [
        ("s", 0, None),
        ("s", 0, "Suspended"),
        ("s", 0, "Suspended until 31 Feb"),
        ("s", 0, "Suspended until 1 Jan "),
        ("s", 0, "Suspended until 1 JAN"),
        ("s", None, "Suspended until 1 Jan"),
        ("s", 25, "Suspended until 1 Jan"),
        ("n", 0, "Suspended until 1 Jan"),
        ("i", 0, "Knee injury - Expected back 25 Aug"),
        ("d", 0, "Expected back 25 Aug"),
        ("u", 0, "Expected back 25 Aug"),
    ],
)
def test_other_statuses_and_bad_notices_keep_overlay(status, chance, news):
    assert ban_end(status, chance, news, 2026) is None


@pytest.mark.parametrize("other", [(0.5, (1.0,), 0), (0.0, (0.0, 1.0), 0), (0.0, (1.0,), 1)])
def test_invalid_mixed_legs_fail_closed(other):
    with pytest.raises(ValueError, match="mixed fixture"):
        gameweek_multiplier(0.0, [other, (1.0, (0.0, 1.0), 0)])


def test_undated_control_matches_unmodified_player_overlay():
    result = forecast("Suspended")
    for arm in (result, result.shadow_incumbent):
        a = artifact(arm)
        assert all(r.expected_points == 0 for r in a.rows if r.code == 1001)
        original = {p.code: p.availability_multiplier for p in arm.players}
        assert all(r.availability_multiplier == original[r.code] for r in arm.records)
        assert all(r.availability_multiplier == original[r.code] for r in a.rows)


def test_data_failures_take_precedence_for_v3_even_when_v2_model_is_missing():
    state = healthy_state()
    state.expected["2026-27", 400, 103] = AS_OF - timedelta(days=7)
    state.failures["2026-27", 400] = "SDP_INCOMPLETE_FALLBACK"
    result = forecast(state=state)
    shadow = result.shadow_incumbent
    a = artifact(result)
    modes = a.manifest.component_modes
    assert modes["football_environment.primary"] == "sdp_v2"
    assert modes["component.team_clean_sheet"] == "comet_v3_football_engine_with_incumbent_fallback"
    assert modes["football_environment.team_engine"] == modes["component.team_clean_sheet"]
    provenance = json.loads(modes["football_environment.provenance"])
    assert {d["selector"] for d in provenance["decisions"]} == {"SDP_SCHEMA_FALLBACK"}
    fixtures = provenance["football_engine_v3"]["fixtures"]
    for fixture in ("502", "505"):  # club 103 at home and away
        assert fixtures[fixture]["engine"] == "trailing_goals_attack_defence"
        assert fixtures[fixture]["reason"] == "SDP_INCOMPLETE_FALLBACK"
        assert _engines(a)[fixture] == "trailing_goals_attack_defence"
    for fixture in ("501", "503", "504"):
        assert fixtures[fixture]["engine"] == "football_engine_v3"
        assert fixtures[fixture]["reason"] == "SDP_DATA_HEALTHY"
    for r, s in zip(result.team_records, shadow.team_records, strict=True):
        assert (r.goals_for_distribution == s.goals_for_distribution) == (r.fixture in {502, 505})
    assert [r for r in result.records if r.fixture in {502, 505}] == [
        r for r in shadow.records if r.fixture in {502, 505}
    ]


@pytest.fixture(scope="module")
def global_fallback():
    return forecast(state=SdpState(global_failure="SDP_SOURCE_FALLBACK"))


def test_global_failure_preserves_incumbent_team_and_player_pmfs(global_fallback):
    result = global_fallback
    assert result.team_records == result.shadow_incumbent.team_records
    assert result.records == result.shadow_incumbent.records
    assert set(_engines(artifact(result)).values()) == {"trailing_goals_attack_defence"}
    assert {
        d["reason"]
        for d in result.football_environment_provenance["football_engine_v3"]["fixtures"].values()
    } == {"SDP_SOURCE_FALLBACK"}


def test_legacy_mislabeled_v3_is_readable_but_cannot_be_recorded_as_v2(global_fallback):
    a = artifact(global_fallback)
    modes = dict(a.manifest.component_modes)
    del modes["football_environment.team_engine"]
    modes["component.team_clean_sheet"] = "sdp_v2_with_incumbent_fallback"
    old = read_artifact_bytes(
        artifact_bytes(
            replace(a, manifest=a.manifest.model_copy(update={"component_modes": modes}))
        )
    )
    assert sdp_evidence.is_v3_forecast(old)
    with (
        initialise(":memory:") as con,
        pytest.raises(sdp_evidence.PairVerificationError, match="ineligible"),
    ):
        sdp_evidence.record_pair(
            con,
            primary=old,
            primary_sha256="a" * 64,
            shadow=artifact(global_fallback.shadow_incumbent),
            shadow_sha256="b" * 64,
        )


@pytest.mark.parametrize("broken", [False, True])
def test_deadline_registration_without_v2_pair(
    tmp_path, monkeypatch, capsys, global_fallback, broken
):
    # Exercise the post-capture return code with a stub producer and disposable DB only.
    db = tmp_path / "test.duckdb"
    primary = artifact(global_fallback)
    shadow = artifact(global_fallback.shadow_incumbent)
    live = primary.manifest.live_inputs
    payload = {
        "events": [
            {"id": gw, "deadline_time": (AS_OF + timedelta(hours=gw)).isoformat()}
            for gw in range(1, 6)
        ]
    }
    with initialise(db) as con:
        sdp_evidence.ensure_sdp_evidence_schema(con)
        digest = _capture(con, live.bootstrap_capture_id, live.bootstrap_known_at, payload)
    live = live.model_copy(update={"bootstrap_payload_sha256": digest})
    sm = {**shadow.manifest.component_modes, "forecast_role": "shadow_incumbent"}
    shadow = replace(
        shadow,
        manifest=shadow.manifest.model_copy(update={"component_modes": sm, "live_inputs": live}),
    )
    pm = dict(primary.manifest.component_modes)
    provenance = json.loads(pm["football_environment.provenance"])
    provenance["shadow_incumbent_artifact_sha256"] = (
        "0" * 64 if broken else hashlib.sha256(artifact_bytes(shadow)).hexdigest()
    )
    pm["football_environment.provenance"] = json.dumps(provenance)
    primary = replace(
        primary,
        manifest=primary.manifest.model_copy(update={"component_modes": pm, "live_inputs": live}),
    )
    output = tmp_path / "forecast.jsonl"
    other = tmp_path / "forecast.shadow-incumbent.jsonl"
    receipt = tmp_path / "capture.json"
    receipt.write_bytes(b"{}")

    def emit(_argv):
        output.write_bytes(artifact_bytes(primary))
        other.write_bytes(artifact_bytes(shadow))
        return 0

    monkeypatch.setattr(sdp_evidence, "_now", lambda: AS_OF)
    monkeypatch.setattr(
        pre_deadline_forecast.prospective_points_v1, "_git_worktree_clean", lambda _: True
    )
    monkeypatch.setattr(pre_deadline_forecast.prospective_points_v1, "main", emit)
    status = pre_deadline_forecast.generate_from_capture(
        database=db,
        receipt_root=tmp_path,
        refresh_report=receipt,
        status=0,
        started_at=AS_OF,
        gw_from=1,
        gw_to=5,
        output=output,
    )
    captured = capsys.readouterr()
    assert status == int(broken), captured.err
    assert "not applicable: V3 team engine" in captured.out
    with connect(db, read_only=True) as con:
        assert con.execute("SELECT count(*) FROM ledger_sdp_evidence_pair").fetchone() == (0,)
        assert con.execute("SELECT count(*) FROM ledger_forecast_run").fetchone() == (
            (0 if broken else 2),
        )
        assert con.execute("SELECT count(*) FROM ledger_v3_primary").fetchone() == (
            int(not broken),
        )
    if broken:
        assert "binds shadow artifact hash" in captured.err
    else:
        assert refresh_dashboard.latest_primary(db, tmp_path)[0] == output
        argv = ["--db", str(db), "--primary", str(output), "--shadow", str(other)]
        monkeypatch.setattr(sdp_evidence, "_now", lambda: AS_OF + timedelta(days=10))
        assert record_sdp_evidence.main([*argv, "--register-v3"]) == 0
        with patch.object(record_sdp_evidence, "writer_lock", side_effect=AssertionError):
            assert record_sdp_evidence.main(argv) == 0
        # A different, still canonical shadow cannot reuse the registration.
        other.write_bytes(
            artifact_bytes(
                replace(shadow, manifest=shadow.manifest.model_copy(update={"base_seed": 42}))
            )
        )
        assert record_sdp_evidence.main([*argv, "--register-v3"]) == 1
        assert "registration hash mismatch" in capsys.readouterr().err
