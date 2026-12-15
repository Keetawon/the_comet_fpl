"""Synthetic, local, two-clock venue evidence."""

import gzip
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest

from fpl.artifacts.prospective_points import ForecastArtifactManifest, LiveInputProvenance
from fpl.ingest.live_snapshot import capture_payload, write_capture
from fpl.publish.v31_matchup_sources import read_matchup_sources
from fpl.storage.db import apply_schema, sdp_metric_columns
from fpl.transform.pl_sdp import stage_team_stats

NOW = datetime(2026, 10, 1, tzinfo=UTC)
DEADLINE = datetime(2026, 9, 27, tzinfo=UTC)
type Row = dict[str, Any]


def bootstrap() -> Row:
    return {
        "teams": [
            {"id": i, "code": 100 + i, "name": str(i), "short_name": str(i)} for i in range(1, 21)
        ],
        "elements": [],
        "events": [
            {"id": 1, "name": "GW1", "deadline_time": "2026-08-01T00:00:00Z"},
            {"id": 7, "name": "GW7", "deadline_time": DEADLINE.isoformat(), "is_next": True},
        ],
    }


def game(**changes: Any) -> Row:
    return {
        "id": 61,
        "event": 7,
        "team_h": 1,
        "team_a": 5,
        "team_h_score": 2,
        "team_a_score": 0,
        "finished": True,
        "kickoff_time": "2026-09-28T00:00:00Z",
        **changes,
    }


def stats(
    con: duckdb.DuckDBPyConnection,
    name: str,
    hour: int,
    *,
    envelope: Row | None = None,
    **changes: Any,
) -> None:
    sides = [
        {
            "side": "Home",
            "team": {"id": 101},
            "stats": {
                "goals": 2,
                "expectedGoals": 1.2,
                "totalScoringAtt": 10,
                "attemptsIbox": 10,
                "attemptsObox": 1,
                "touchesInOppBox": 20,
                **changes,
            },
        },
        {
            "side": "Away",
            "team": {"id": 105},
            "stats": {
                "goals": 0,
                "expectedGoals": 0,
                "totalScoringAtt": 1,
                "attemptsIbox": 0,
                "attemptsObox": 1,
                "penAreaEntries": 0,
            },
        },
    ]
    raw = json.dumps(sides if envelope is None else {**envelope, "stats": sides})
    con.execute(
        """INSERT INTO raw_pl_sdp_payload VALUES
    (?, 'pl_sdp','match_stats','/test','{}','2026-27',77,?,200,?,?,?)""",
        [
            name,
            NOW + timedelta(hours=hour),
            raw,
            hashlib.sha256(raw.encode()).hexdigest(),
            len(raw),
        ],
    )


def source(
    root: Path,
    *,
    games: list[Row] | None = None,
    data: Row | None = None,
    change: str = "",
    duplicate: bool = False,
    envelope: Row | None = None,
    goals: int = 2,
) -> tuple[Path, ForecastArtifactManifest, Path]:
    db = root / "test.db"
    raw = capture_payload("bootstrap-static", data or bootstrap())
    with duckdb.connect(str(db)) as con:
        apply_schema(con)
        for name, kind in sdp_metric_columns(include_mirrors=False).items():
            con.execute(f"ALTER TABLE stg_pl_sdp_team_match_stats ADD COLUMN {name} {kind}")
        write_capture(
            con,
            [raw, capture_payload("fixtures", games if games is not None else [game()])],
            season="2026-27",
            gw=8,
            mode="synthetic",
            captured_at=NOW,
            capture_id="original",
        )
        con.execute(
            """INSERT INTO stg_pl_sdp_fixture_crosswalk VALUES
        ('2026-27',61,77,'synthetic',NULL,true,true,true,?)""",
            [NOW],
        )
        stats(con, "old", -1, penAreaEntries=3)
        stats(con, "known", 1, goals=goals, envelope=envelope)
        stats(con, "later", 1 if duplicate else 2, expectedGoals=5)
        stage_team_stats(con)
        if change:
            con.execute(change)
    return (
        db,
        ForecastArtifactManifest(
            season="2026-27",
            gw_from=8,
            gw_to=8,
            row_count=1,
            roster_size=1,
            fixture_count=1,
            monte_carlo_draws=100,
            base_seed=1,
            fixture_points_support_max=10,
            freshness_cold_start=False,
            commit_sha="test",
            contracts={},
            as_of=NOW + timedelta(hours=1),
            database_sha256=hashlib.sha256(db.read_bytes()).hexdigest(),
            component_modes={
                "forecast_role": "primary",
                "player_components.model": "comet_v3_full_engine",
            },
            live_inputs=LiveInputProvenance(
                bootstrap_capture_id="original",
                bootstrap_known_at=NOW,
                bootstrap_payload_sha256=raw.sha256,
                schedule_capture_ids=("original",),
            ),
        ),
        root / "daily",
    )


@pytest.mark.parametrize("match_id", [77, "77"])
def test_matching_envelope(tmp_path: Path, match_id: int | str) -> None:
    args = source(tmp_path, envelope={"matchId": match_id})
    assert read_matchup_sources(*args).sides[0].measures["expected_goals"] == 1.2


@pytest.mark.parametrize("match_id", [999, None, "77x", 77.0, True])
def test_invalid_envelope(tmp_path: Path, match_id: object) -> None:
    args = source(tmp_path, envelope={"matchId": match_id})
    with pytest.raises(ValueError, match="stats match"):
        read_matchup_sources(*args)


def test_database_guards(tmp_path: Path) -> None:
    db, m, root = source(tmp_path, games=[])
    empty = read_matchup_sources(db, m, root)
    assert not empty.sides and empty.last_final_gw is None
    with pytest.raises(ValueError, match="primary"):
        read_matchup_sources(db, m.model_copy(update={"component_modes": {}}), root)
    with pytest.raises(ValueError, match="digest"):
        read_matchup_sources(db, m.model_copy(update={"database_sha256": "a" * 64}), root)
    with pytest.raises(ValueError, match="UTC"):
        read_matchup_sources(db, m.model_copy(update={"as_of": NOW.replace(tzinfo=None)}), root)
    Path(str(db) + ".wal").touch()
    with pytest.raises(ValueError, match="checkpoint"):
        read_matchup_sources(db, m, root)


def test_season_rollover(tmp_path: Path) -> None:
    args = source(tmp_path, games=[game(kickoff_time="2025-09-27T12:00:00Z")])
    with pytest.raises(ValueError, match="season"):
        read_matchup_sources(*args)


def test_late_change_and_bad_partition(tmp_path: Path) -> None:
    args = source(
        tmp_path,
        games=[
            game(),
            game(id=62, team_h=2, finished=False, finished_provisional=True),
            game(id=63, team_h=3, kickoff_time=NOW.isoformat()),
            game(id=64, team_h=4, team_a_score=None),
            game(id=65, team_h=6, kickoff_time="2026-11-01T00:00:00Z"),
        ],
    )
    result = read_matchup_sources(*args)
    assert result == read_matchup_sources(*args)
    assert len(result.source_sha256) == 64 and result.last_final_gw == 7
    assert set(result.clubs) == set(range(101, 121))
    assert not result.historical
    assert len(result.sides) == 2
    assert result.kickoffs == {61: datetime(2026, 9, 28, tzinfo=UTC)}
    home, away = sorted(result.sides, key=lambda s: s.club)
    assert home.home and home.club == 101 and home.goals == away.conceded == 2
    assert not away.home and away.club == 105 and away.goals == home.conceded == 0
    metrics = home.measures
    assert metrics["shots_inside_box"] == 10
    assert metrics["shots_outside_box"] is None
    assert metrics["expected_goals"] == 1.2
    assert metrics["touches_in_opposition_box"] == 20
    assert metrics["penalty_area_entries"] is None
    assert away.measures["expected_goals"] == away.measures["penalty_area_entries"] == 0
    assert away.measures["shots_outside_box"] == 1


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE raw_pl_sdp_payload SET season='2025-26'",
        "UPDATE stg_pl_sdp_fixture_crosswalk SET corroborated_teams=false",
        "UPDATE stg_pl_sdp_fixture_crosswalk SET resolved_at='2026-10-02'",
    ],
)
def test_no_feed(tmp_path: Path, change: str) -> None:
    result = read_matchup_sources(*source(tmp_path, change=change))
    assert len(result.sides) == 2 and all(
        v is None for s in result.sides for v in s.measures.values()
    )


@pytest.mark.parametrize(
    ("options", "error"),
    [
        (
            {"change": "UPDATE raw_pl_sdp_payload SET sha256='bad' WHERE payload_id='known'"},
            "digest or length",
        ),
        (
            {"change": "UPDATE raw_pl_sdp_payload SET byte_count=2 WHERE payload_id='known'"},
            "digest or length",
        ),
        (
            {"change": "UPDATE stg_pl_sdp_team_match_stats SET expected_goals=7"},
            "staged measurement",
        ),
        ({"change": "UPDATE stg_pl_sdp_team_match_stats SET sdp_team_id=100"}, "SDP club"),
        (
            {"change": "UPDATE stg_pl_sdp_team_match_stats SET known_at='2026-09-29'"},
            "inconsistent SDP match version",
        ),
        ({"change": "UPDATE snapshot_payload SET sha256='bad'"}, "invalid capture payload"),
        ({"duplicate": True}, "ambiguous or inconsistent SDP match"),
        ({"goals": 3}, "SDP club, score"),
        ({"games": [game(), game()]}, "duplicate fixture identity"),
        ({"games": [game(team_h=5, team_a=1)]}, "SDP club, score"),
    ],
)
def test_contradictions(tmp_path: Path, options: Row, error: str) -> None:
    args = source(tmp_path, **options)
    with pytest.raises(ValueError, match=error):
        read_matchup_sources(*args)


def archive(root: Path, stamp: datetime, *, case: str = "") -> Path:
    directory = root / stamp.date().isoformat() / stamp.strftime("%Y-%m-%dT%H%M%SZ")
    directory.mkdir(parents=True)
    data = bootstrap()
    if case == "duplicate_next":
        data["events"][0]["is_next"] = True
    if case == "bad_deadline":
        data["events"][1]["deadline_time"] = "2026-09-27T01:00:00Z"
    if case == "club":
        data["teams"][0]["code"] = 999
    if case == "stale":
        data["events"][0]["is_next"] = True
        data["events"][1]["is_next"] = False
    games = [
        game(
            id=20 * (shift - 1) + i,
            event=1,
            team_h=i,
            team_a=(i - 1 + shift) % 20 + 1,
            team_h_score=4 if i == 1 and case != "older" else 0,
            kickoff_time="2026-08-02T12:00:00Z",
        )
        for i in range(1, 21)
        for shift in range(1, 4)
    ]
    if case == "early_score":
        data["events"].append({"id": 2, "name": "GW2", "deadline_time": "2026-08-08T00:00:00Z"})
        games[0]["event"] = 2
    if case != "missing":
        games.append(
            game(
                event=8 if case == "rescheduled" else 7,
                team_h=6 if case == "venue" else 1,
                finished=False,
                team_h_score=None,
                team_a_score=None,
                kickoff_time="2026-09-27T12:00:00Z",
            )
        )
    (directory / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "1",
                "season": "2026-27",
                "captured_at": stamp.isoformat(),
                "fixtures_endpoint": {"rollover": "stale", "unknown": "unknown"}.get(
                    case, "rolled-over"
                ),
            }
        )
    )
    sums = []
    for name, payload in [("bootstrap-static.json.gz", data), ("fixtures.json.gz", games)]:
        raw = gzip.compress(json.dumps(payload).encode(), mtime=0)
        (directory / name).write_bytes(raw)
        sums.append(
            f"{hashlib.sha256(raw).hexdigest()}  snapshots/daily/"
            f"{directory.relative_to(root).as_posix()}/{name}"
        )
    (directory / "SHA256SUMS").write_text("\n".join(sums))
    return directory


def test_early_revision(tmp_path: Path) -> None:
    args = source(tmp_path, games=[game(kickoff_time="2026-09-26T00:00:00Z")])
    with pytest.raises(ValueError, match="deadline"):
        read_matchup_sources(*args)


@pytest.mark.parametrize("absent", [True, False])
def test_missing_opener(tmp_path: Path, absent: bool) -> None:
    data = bootstrap()
    if absent:
        data["events"].pop(0)
    else:
        data["events"][0]["deadline_time"] = None
    args = source(tmp_path, data=data, games=[game(event=1, kickoff_time="2025-09-01T00:00:00Z")])
    assert not read_matchup_sources(*args).sides


def test_mismatched_season(tmp_path: Path) -> None:
    data = bootstrap()
    data["events"][0]["deadline_time"] = "2025-08-01T00:00:00Z"
    args = source(tmp_path, data=data)
    with pytest.raises(ValueError, match="season"):
        read_matchup_sources(*args)


def test_duplicate_stamp(tmp_path: Path) -> None:
    args = source(tmp_path)
    directory = archive(args[2], DEADLINE - timedelta(seconds=1))
    duplicate = args[2] / "2026-09-25" / directory.name
    duplicate.mkdir(parents=True)
    (duplicate / "manifest.json").write_bytes((directory / "manifest.json").read_bytes())
    with pytest.raises(ValueError, match="timestamp"):
        read_matchup_sources(*args)


def test_original_deadline_after_delay(tmp_path: Path) -> None:
    args = source(tmp_path)
    archive(args[2], DEADLINE - timedelta(days=2), case="older")
    original = read_matchup_sources(*args)
    assert original.historical[61, 101, True, "attack"] == "normal"
    archive(args[2], DEADLINE - timedelta(seconds=1))
    archive(args[2], DEADLINE, case="older")
    result = read_matchup_sources(*args)
    assert result.revised_kickoffs == 1
    assert result.kickoffs == {61: datetime(2026, 9, 28, tzinfo=UTC)}
    assert result.historical[61, 101, True, "attack"] == "strong"
    assert result.historical[61, 105, False, "defence"] == "normal"
    assert result.source_sha256 != original.source_sha256


@pytest.mark.parametrize(
    "case", ["stale", "missing", "rescheduled", "equal", "deadline", "rollover", "unknown"]
)
def test_no_historical_fill(tmp_path: Path, case: str) -> None:
    data = bootstrap()
    if case == "deadline":
        data["events"].pop()
    args = source(tmp_path, data=data)
    archive(args[2], DEADLINE - timedelta(seconds=int(case != "equal")), case=case)
    result = read_matchup_sources(*args)
    assert not result.historical and not result.revised_kickoffs


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("club", "historical club identity"),
        ("venue", "historical fixture identity"),
        ("digest", "archived checksum mismatch"),
        ("timestamp", "invalid archived timestamp"),
        ("bad_deadline", "historical deadline disagrees"),
        ("duplicate_next", "ambiguous bootstrap identity"),
        ("early_score", "finished fixture predates"),
        ("invalid_endpoint", "fixtures_endpoint"),
        ("null_endpoint", "fixtures_endpoint"),
    ],
)
def test_invalid_archive(tmp_path: Path, case: str, error: str) -> None:
    args = source(tmp_path)
    directory = archive(args[2], DEADLINE - timedelta(seconds=1), case=case)
    if case == "digest":
        (directory / "bootstrap-static.json.gz").write_bytes(b"bad")
    if case in ("invalid_endpoint", "null_endpoint"):
        path = directory / "manifest.json"
        header = json.loads(path.read_bytes())
        header["fixtures_endpoint"] = "rolled_over" if case == "invalid_endpoint" else None
        path.write_text(json.dumps(header))
    if case == "timestamp":
        (directory / "manifest.json").write_text(
            json.dumps({"season": "2026-27", "captured_at": NOW.isoformat()})
        )
    with pytest.raises(ValueError, match=error):
        read_matchup_sources(*args)
