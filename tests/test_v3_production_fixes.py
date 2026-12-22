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
from fpl.jobs.capture_sdp_workload import DDL
from fpl.jobs.prospective_points_v1 import build_prospective_artifact, predict_prospective_points
from fpl.optimize.rules import load_squad_rules
from fpl.optimize.squad import ArtifactIndex, row_utility
from fpl.storage.sdp_runtime import SdpState, SdpStateRow
from fpl.validate.v3_fixture_availability import audit_availability
from tests.test_prospective_points_v1 import AS_OF, _basic_db, _fixture, _player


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
    for arm in (result, result.shadow_incumbent):
        rows = {r.fixture: r for r in arm.records if r.code == 1001}
        assert [r.availability_multiplier for r in rows.values()] == [0, 0, 1, 1, 1]
        assert rows[502].distribution[0] == 1 and not any(rows[502].distribution[1:])
        assert all(r.availability_multiplier == 0 for r in arm.records if r.code == 1003)
        a = artifact(arm)
        assert a.manifest.component_modes["availability.rule"] == "dated_suspension_v1"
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
