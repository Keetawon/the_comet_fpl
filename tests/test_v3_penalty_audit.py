"""Synthetic retained primary V3 data only."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import duckdb
import pytest

from fpl.artifacts.prospective_points import artifact_bytes
from fpl.jobs.audit_v3_penalties import main
from fpl.storage.db import apply_schema
from fpl.storage.v3_penalty_evidence import resolve_v3_penalty_evidence
from fpl.validate.prospective_player_history import load_player_history
from tests.test_fixture_grain_transport import AS_OF, _artifact, _manifest
from tests.test_v3_fixture_availability import with_player_contract
from tests.test_v3_penalty_evidence import MCGINN, case


def source(
    tmp_path: Path, change: str = "", role: str = "primary", model: str = "comet_v3_full_engine"
) -> list[str]:
    db = tmp_path / "source.db"
    forecast = tmp_path / "forecast.jsonl"
    with duckdb.connect(str(db)) as con:
        con.execute("SET TimeZone='UTC'")
        apply_schema(con)
        players = case(con, extra={"attPenPost": 1}, misses=1)
        con.register("players", players)
        con.execute("""
            INSERT INTO stg_live_team_version VALUES
            ('2026-27',5,1,'2026-08-10','a','x','x',NULL),
            ('2026-27',6,7,'2026-08-10','a','y','y',NULL),
            ('2025-26',6,1,'2025-08-10','a','x','x',NULL);
            INSERT INTO stg_live_fixture_version
            (season,fixture,known_at,capture_id,gw,kickoff_time,team_h,team_a,finished,
            finished_provisional) VALUES
            ('2026-27',98,'2026-08-20','a',1,'2026-08-19',5,6,true,true),
            ('2026-27',98,'2026-08-22','b',1,'2026-08-19',5,6,false,true),
            ('2026-27',99,'2026-08-20','a',1,'2026-08-19',5,6,true,true),
            ('2026-27',99,'2026-08-21','b',1,'2026-08-19',5,6,false,true),
            ('2026-27',100,'2026-08-20','a',1,'2026-08-21 17:30:00+00',5,6,true,true);
            UPDATE stg_live_fixture_version SET team_h_score=2,team_a_score=3;
            INSERT INTO mart_fact_player_fixture_live
            (season,gw,fixture,kickoff_time,code,position,team_id,opponent_team_id,was_home,
            minutes,goals_scored,own_goals,penalties_missed,known_at,capture_id)
            SELECT season,1,fixture,'2026-08-19',code,'MID',if(was_home,5,6),if(was_home,6,5),
            was_home,90,goals_scored,own_goals,penalties_missed,'2026-08-20','p' FROM players;
            INSERT INTO stg_pl_sdp_fixture_crosswalk VALUES
            ('2026-27',98,2645292,'identity_fallback',NULL,true,true,true,'2026-08-20');
            UPDATE stg_pl_sdp_team_match_stats SET known_at='2026-08-20';
            UPDATE raw_pl_sdp_payload SET fetched_at='2026-08-20';
        """)
        if change:
            con.execute(change)
    modes = {"forecast_role": role, "player_components.model": model}
    manifest = _manifest(
        database_sha256=hashlib.sha256(db.read_bytes()).hexdigest(), component_modes=modes
    )
    forecast.write_bytes(artifact_bytes(_artifact(manifest=manifest)))
    return ["--forecast", str(forecast), "--database", str(db)]


def test_live_penalty_audit_without_pytz(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """import sys
sys.modules["pytz"] = None
from fpl.jobs.audit_v3_penalties import main
raise SystemExit(main(sys.argv[1:]))
""",
            *source(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["summary"]["attempt_increments"] == 1


@pytest.mark.parametrize("fault", ["name", "version", "digest", "matching", "legacy"])
def test_player_contract(tmp_path: Path, fault: str, capsys: pytest.CaptureFixture[str]) -> None:
    args = source(tmp_path)
    path = Path(args[1])
    path.write_bytes(with_player_contract(path.read_bytes(), fault))
    status = main(args)
    output = capsys.readouterr().out
    if fault in {"matching", "legacy"}:
        assert status == 0 and json.loads(output)["player_model"] == "comet_v3_full_engine"
    else:
        assert status == 2 and not output


def test_retained(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = source(tmp_path)
    before = [Path(i).read_bytes() for i in args[1::2]]
    assert main(args) == 0
    output = capsys.readouterr().out
    assert main(args) == 0
    assert output == capsys.readouterr().out
    assert before == [Path(i).read_bytes() for i in args[1::2]]
    assert "source.db" not in output and "homeTeam" not in output
    report = json.loads(output)
    assert report["forecast_sha256"] == hashlib.sha256(before[0]).hexdigest()
    assert report["database_sha256"] == hashlib.sha256(before[1]).hexdigest()
    assert [f["fixture"] for f in report["fixtures"]] == [98]
    assert [(f["fixture"], f["reason"]) for f in report["excluded"]] == [
        (99, "provisional"),
        (100, "future_or_unscheduled"),
    ]
    assert report["excluded"][1]["team_h_score"] is None
    home, away = report["fixtures"][0]["sides"]
    assert home["verified_penalty_goals"] == {}
    assert away["verified_penalty_goals"] == {str(MCGINN): 1}
    assert away["player_misses"][str(MCGINN)] == 1
    assert away["corrected_attempts"] == 2
    assert away["provenance"]["events"]["payload_id"] == "e"
    assert report["summary"]["verified_penalty_goals"] == 1
    assert report["summary"]["attempt_increments"] == 1


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("UPDATE mart_fact_player_fixture_live SET opponent_team_id=6", "history_mismatch"),
        (
            "UPDATE mart_fact_player_fixture_live SET kickoff_time='2026-08-18'",
            "live_kickoff_mismatch",
        ),
        ("DELETE FROM mart_fact_player_fixture_live WHERE was_home", "invalid_sides"),
        ("DELETE FROM stg_live_team_version WHERE season='2026-27'", "missing_club_identity"),
        ("DELETE FROM stg_live_fixture_version", "missing_fixture_version"),
        ("UPDATE stg_live_fixture_version SET team_h_score=NULL", "missing_or_conflicting_score"),
        ("UPDATE stg_live_fixture_version SET team_h_score=1", "missing_or_conflicting_score"),
        ("UPDATE stg_live_fixture_version SET gw=2", "history_mismatch"),
        (
            "UPDATE mart_fact_player_fixture_live SET minutes=NULL WHERE code=9",
            "incomplete_live_history",
        ),
    ],
)
def test_excluded(
    tmp_path: Path, change: str, reason: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(source(tmp_path, change)) == 0
    report = json.loads(capsys.readouterr().out)
    assert not report["fixtures"]
    assert report["summary"]["audited_sides"] == 0
    assert [f["reason"] for f in report["excluded"] if f["fixture"] == 98] == [reason]


def test_unknown(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = source(
        tmp_path,
        """UPDATE raw_pl_sdp_payload SET fetched_at='2026-08-22'
    WHERE payload_id='e'; UPDATE mart_fact_player_fixture_live SET penalties_missed=NULL
    WHERE penalties_missed=1""",
    )
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    away = report["fixtures"][0]["sides"][1]
    assert away["verified_penalty_goals"] is None and away["corrected_attempts"] is None
    assert away["player_misses"][str(MCGINN)] is None
    assert report["summary"]["unresolved_penalty_goals"] == 1
    assert report["summary"]["unresolved_attempt_sides"] == 1


@pytest.mark.parametrize("fault", ["missing", "wal", "hash", "forecast", "role", "model"])
def test_invalid(tmp_path: Path, fault: str, capsys: pytest.CaptureFixture[str]) -> None:
    args = source(
        tmp_path,
        role="shadow" if fault == "role" else "primary",
        model="old" if fault == "model" else "comet_v3_full_engine",
    )
    if fault == "missing":
        args[-1] = str(tmp_path / "missing.db")
    if fault == "wal":
        Path(args[-1] + ".wal").touch()
    if fault == "hash":
        Path(args[-1]).write_bytes(b"changed")
    if fault == "forecast":
        Path(args[1]).write_bytes(b"{}")
    assert main(args) == 2
    assert not capsys.readouterr().out
    assert not (tmp_path / "missing.db").exists()


def test_bootstrap_after_cutoff(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = source(tmp_path)
    forecast = Path(args[1])
    forecast.write_bytes(forecast.read_bytes().replace(b"2026-08-13", b"2026-08-23"))
    assert main(args) == 2
    assert not capsys.readouterr().out


def test_concurrent_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    args = source(tmp_path)
    digest = hashlib.file_digest

    def changed(*args_: Any) -> Any:
        result = digest(*args_)
        Path(args[-1] + ".wal").touch()
        return result

    monkeypatch.setattr(hashlib, "file_digest", changed)
    assert main(args) == 2
    assert not capsys.readouterr().out


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("'2026-08-21 17:30:00+00'", "live_kickoff_mismatch"),
        ("'2026-08-22'", "live_kickoff_mismatch"),
        ("'2026-08-18'", "live_kickoff_mismatch"),
        ("NULL", "live_kickoff_mismatch"),
    ],
)
def test_archive_overlap(
    tmp_path: Path, change: str, reason: str, capsys: pytest.CaptureFixture[str]
) -> None:
    args = source(
        tmp_path,
        f"""
        INSERT INTO mart_fact_player_fixture BY NAME
        SELECT * EXCLUDE (capture_id,known_at) FROM mart_fact_player_fixture_live;
        ALTER TABLE mart_fact_player_fixture_live ALTER COLUMN kickoff_time DROP NOT NULL;
        INSERT INTO mart_fact_player_fixture_live
        SELECT * REPLACE ({change} AS kickoff_time, 'late' AS capture_id,
                          '2026-08-21' AS known_at)
        FROM mart_fact_player_fixture_live WHERE code={MCGINN};
        """,
    )
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert not report["fixtures"]
    assert report["excluded"][0]["reason"] == reason
    assert report["summary"]["attempt_increments"] == 0


@pytest.mark.parametrize("code", [9, MCGINN])
def test_archive_only_player(tmp_path: Path, code: int, capsys: pytest.CaptureFixture[str]) -> None:
    args = source(
        tmp_path,
        f"""
        INSERT INTO mart_fact_player_fixture BY NAME
        SELECT * EXCLUDE (capture_id,known_at) FROM mart_fact_player_fixture_live;
        DELETE FROM mart_fact_player_fixture_live WHERE code={code};
        """,
    )
    with duckdb.connect(args[-1], read_only=True) as con:
        history = load_player_history(con, AS_OF)
        assert code in history["code"]
        decisions = resolve_v3_penalty_evidence(
            con, season="2026-27", as_of=AS_OF, player_history=history
        )
        away = decisions["2026-27", 98, 7]
        assert away.verified_penalty_goals is None
        assert away.corrected_attempts is None
        assert away.taker_reason == away.attempt_reason == "incomplete_live_history"
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert not report["fixtures"]
    assert report["excluded"][0]["reason"] == "live_player_mismatch"
