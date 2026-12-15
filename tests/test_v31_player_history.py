"""Offline original-capture history checks using synthetic official API payloads."""

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest

from fpl.artifacts.prospective_points import ForecastArtifactManifest, LiveInputProvenance
from fpl.ingest.live_snapshot import capture_payload, write_capture
from fpl.publish.v31_player_history import load_player_history_evidence
from fpl.storage.db import apply_schema

STAMP = datetime(2026, 9, 1, tzinfo=UTC)


def source(
    tmp_path: Path, *, change: str = "", case: str = ""
) -> tuple[Path, ForecastArtifactManifest, bytes]:
    db = tmp_path / "history.db"
    bootstrap: dict[str, Any] = {
        "events": [{"id": 1, "name": "GW1", "deadline_time": "2026-08-21T17:30:00Z"}],
        "teams": [{"id": i, "code": 100 + i, "name": str(i), "short_name": str(i)} for i in (1, 2)],
        "elements": [{"id": 10, "code": 10010, "team": 1, "element_type": 3, "web_name": "Test"}],
    }
    fixtures = []
    history = []
    # The two most recent final matches are a double. A transfer put the player
    # on the opposite side of his new club in their earliest encounter.
    for fixture, day in [(30, 24), (20, 23), (10, 22), (40, 25), (50, 33)]:
        kickoff = (STAMP + timedelta(days=day - 32)).isoformat()
        game = {
            "kickoff_time": kickoff,
            "id": fixture,
            "event": 2 if day >= 23 else 1,
            "team_h": 1,
            "team_a": 2,
            "finished_provisional": True,
            "finished": fixture != 40 and case != "none",
        }
        fixtures.append(game)
        row: dict[str, Any] = {
            "element": 10,
            "minutes": 90,
            "starts": 1,
            "was_home": True,
            "opponent_team": 2,
            "fixture": fixture,
            "kickoff_time": kickoff,
            "round": game["event"],
        }
        if fixture == 10:
            row.update(was_home=False, opponent_team=1)
        if fixture == 20:
            row.update(minutes=0, starts=0)
        if fixture == 30:
            row["minutes"] = 60
            del row["starts"]
        history.append(row)
    if case == "undated":
        fixtures.append(dict(fixtures[0], id=99, kickoff_time=None))
    if case == "missing":
        history = [dict(history[0], minutes=None, starts=1)]
    if case == "kickoff":
        history[0]["kickoff_time"] = history[1]["kickoff_time"]
    if case == "duplicate":
        history.append(history[0])
    if case == "long":
        for number in [4, 6, 1]:
            kickoff = "2026-08-21T18:00:00Z"
            fixtures.append(dict(fixtures[2], id=number, kickoff_time=kickoff))
            history.append(
                dict(history[1], fixture=number, kickoff_time=kickoff, round=1, minutes=number)
            )
    raw = capture_payload("bootstrap-static", bootstrap)
    with duckdb.connect(str(db)) as con:
        apply_schema(con)
        for capture, season, stamp in [
            ("original", "2026-27", STAMP),
            ("later", "2026-27", STAMP + timedelta(hours=1)),
            ("old", "2025-26", STAMP - timedelta(days=365)),
        ]:
            rows = history if capture == "original" else [dict(history[0], minutes=85)]
            if capture == "old":
                bootstrap = dict(
                    bootstrap,
                    elements=[dict(bootstrap["elements"][0], code=999)],
                    teams=[dict(bootstrap["teams"][0], code=888), bootstrap["teams"][1]],
                )
            items = [
                capture_payload("bootstrap-static", bootstrap),
                capture_payload("fixtures", fixtures),
            ]
            if case != "blank" or capture != "original":
                items.append(
                    capture_payload(
                        "element-summary",
                        {"history": rows},
                        parameter="010" if case == "alias" else "10",
                    )
                )
            write_capture(
                con,
                items,
                season=season,
                gw=2,
                mode="synthetic",
                captured_at=stamp,
                capture_id=capture,
            )
        if change:
            con.execute(change)
    manifest = ForecastArtifactManifest(
        season="2026-27",
        gw_from=3,
        gw_to=3,
        row_count=1,
        roster_size=1,
        fixture_count=1,
        monte_carlo_draws=100,
        base_seed=1,
        fixture_points_support_max=10,
        freshness_cold_start=False,
        commit_sha="test",
        contracts={},
        as_of=STAMP + timedelta(hours=2),
        database_sha256=hashlib.sha256(db.read_bytes()).hexdigest(),
        component_modes={
            "forecast_role": "primary",
            "player_components.model": "comet_v3_full_engine",
        },
        live_inputs=LiveInputProvenance(
            bootstrap_capture_id="original",
            bootstrap_known_at=STAMP,
            bootstrap_payload_sha256=raw.sha256,
            schedule_capture_ids=("original",),
        ),
    )
    return db, manifest, raw.payload_json.encode()


def test_original_capture_transfer_double_and_separate_measurements(tmp_path: Path) -> None:
    db, m, raw = source(tmp_path)
    assert load_player_history_evidence(db, m, {10010: 101}) == (
        raw,
        {
            10010: {
                "games": 3,
                "minutes_games": 2,
                "starts_games": 1,
                "minutes": 60,
                "starts": 0,
                "sixty": 1,
            }
        },
    )
    with pytest.raises(ValueError, match=r"bootstrap identity"):
        load_player_history_evidence(db, m, {10010: 102})


@pytest.mark.parametrize("case", ["none", "blank", "missing", "long"])
def test_coverage(tmp_path: Path, case: str) -> None:
    db, m, _ = source(tmp_path, case=case)
    recent = load_player_history_evidence(db, m, {10010: 101})[1][10010]
    if case == "none":
        assert recent is None
    elif case == "long":
        assert recent == {
            "games": 5,
            "minutes_games": 4,
            "starts_games": 3,
            "minutes": 70,
            "starts": 0,
            "sixty": 1,
        }
    else:
        assert recent == {
            "games": 3,
            "minutes_games": 0,
            "starts_games": int(case == "missing"),
            "minutes": None,
            "starts": 1 if case == "missing" else None,
            "sixty": None,
        }


@pytest.mark.parametrize("case", ["duplicate", "alias", "kickoff", "undated"])
def test_ambiguous_raw_history(tmp_path: Path, case: str) -> None:
    db, m, _ = source(tmp_path, case=case)
    with pytest.raises(ValueError, match=r"element-summary|official history|fixture identity"):
        load_player_history_evidence(db, m, {10010: 101})


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE snapshot_payload SET byte_count=1 WHERE endpoint='fixtures'",
        "UPDATE snapshot_payload SET sha256='bad' WHERE endpoint='element-summary'",
        "UPDATE stg_live_team_version SET team_code=103 WHERE team_id=1",
        "UPDATE stg_live_player_version SET code=999",
        "UPDATE stg_live_fixture_version SET team_a=1 WHERE fixture=30",
        "UPDATE stg_live_player_fixture_version SET was_home=false WHERE fixture=30",
        "DELETE FROM stg_live_player_fixture_version WHERE fixture=30",
    ],
)
def test_refuse_inconsistent_copy(tmp_path: Path, change: str) -> None:
    db, m, _ = source(tmp_path, change=change)
    with pytest.raises(ValueError, match=r"capture payload|staged identity"):
        load_player_history_evidence(db, m, {10010: 101})


def test_cutoff_provenance_and_checkpoint(tmp_path: Path) -> None:
    db, m, _ = source(tmp_path)
    updates: list[dict[str, Any]] = [
        {"as_of": STAMP - timedelta(seconds=1)},
        {"season": "2025-26"},
        {"database_sha256": "1" * 64},
        {
            "live_inputs": m.live_inputs.model_copy(
                update={"bootstrap_known_at": STAMP - timedelta(hours=1)}
            )
        },
        {"live_inputs": m.live_inputs.model_copy(update={"bootstrap_payload_sha256": "1" * 64})},
    ]
    for update in updates:
        with pytest.raises(ValueError, match=r"cutoff|digest"):
            load_player_history_evidence(db, m.model_copy(update=update), {10010: 101})
    Path(str(db) + ".wal").touch()
    with pytest.raises(ValueError, match=r"checkpointed"):
        load_player_history_evidence(db, m, {10010: 101})
