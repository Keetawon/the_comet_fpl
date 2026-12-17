"""Synthetic matches covering distinct event and formation evidence failures."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest
from scripts.v31_assist_roles import _CUTOFF, _analyze, _official, _sources, report
from scripts.v31_attack_history import _read

from tests.test_v31_attack_history import _pack
from tests.test_v31_attack_history import sample as sample

type Row = dict[str, Any]
_KICK = datetime(2026, 10, 12, 15, tzinfo=UTC)


def _receipt(payload: Row) -> Row:
    raw = json.dumps(payload)
    return {
        "body": raw,
        "sha256": hashlib.sha256(raw.encode()).hexdigest(),
        "fetched_at": _KICK + timedelta(hours=4),
        "payload_id": "fake",
    }


@pytest.fixture
def game() -> tuple[Row, Row]:
    records = {}
    lineups = {}
    events: Row = {}
    for home, club, start in [(True, 12, 1), (False, 14, 12)]:
        prefix = "home" if home else "away"
        ids = list(range(start, start + 11))
        members = []
        for n in ids:
            members.append({"id": str(n), "position": "Forward" if n == ids[-1] else "Midfielder"})
            records[n] = {
                "name": f"Player {n}",
                "code": n,
                "team": prefix,
                "team_code": club,
                "position": "FWD" if n == ids[-1] else "MID",
                "home": home,
                "starts": 1,
                "minutes": 90,
                "goals": int(n == 10),
                "own_goals": int(n == 22),
                "assists": 2 if n == 11 else 0,
                "xa_hundredths": 5,
            }
        lineups[prefix + "_team"] = {
            "teamId": str(club),
            "players": members,
            "formation": {
                "teamId": str(club),
                "formation": "4-2-3-1",
                "lineup": [ids[:1], ids[1:5], ids[5:7], ids[7:10], ids[10:]],
            },
        }
        events[prefix + "Team"] = {"id": str(club), "goals": []}
    events["homeTeam"]["goals"] = [
        {
            "goalType": kind,
            "playerId": str(pid),
            "assistPlayerId": aid,
            "time": str(t),
            "timestamp": (_KICK + timedelta(minutes=t)).isoformat(),
            "period": "FirstHalf",
        }
        for kind, pid, aid, t in [("Goal", 10, "11", 5), ("Own", 22, None, 19)]
    ]
    return (
        {
            "fixture": 9,
            "match_id": 44,
            "gw": 6,
            "kickoff": _KICK,
            "home": 12,
            "away": 14,
            "home_score": 2,
            "away_score": 0,
            "players": records,
        },
        {"match_events": _receipt(events), "match_lineups": _receipt(lineups)},
    )


def test_two_assists_on_one_record_have_separate_provider_and_fpl_credits(
    game: tuple[Row, Row],
) -> None:
    official, sources = game
    result = _analyze([official], {44: sources})
    f = result["by_position"]["FWD"]
    assert f["assists"] == 2
    assert f["shared"] == f["fpl_only"] == 1
    assert f["low_xa_assists"] == 2
    assert f["low_xa_shared"] == f["low_xa_fpl_only"] == 1
    assert result["by_role"]["single"]["appearances"] == 2
    assert result["cases"][0]["code"] == 11
    assert result["cases"][0]["event_times"] == ["5"]
    assert result["cases"][0]["home"] is True
    assert result["cases"][0]["home_code"] == 12
    assert result["cases"][0]["away_code"] == 14


@pytest.mark.parametrize("bad", ["scorer", "club", "self", "assist", "time", "hash", "future"])
def test_conflicting_event_withheld_independently(game: tuple[Row, Row], bad: str) -> None:
    official, sources = game
    events = json.loads(sources["match_events"]["body"])
    goal = events["homeTeam"]["goals"][0]
    if bad == "scorer":
        goal["playerId"] = "9"
    if bad == "club":
        events["homeTeam"]["id"] = "14"
    if bad == "self":
        goal["assistPlayerId"] = "10"
    if bad == "assist":
        goal["assistPlayerId"] = "5"
    if bad == "time":
        goal["timestamp"] = _CUTOFF.isoformat()
    sources["match_events"] = _receipt(events)
    if bad == "hash":
        sources["match_events"]["sha256"] = "x"
    if bad == "future":
        sources["match_events"]["fetched_at"] = _CUTOFF + timedelta(seconds=1)
    result = _analyze([official], {44: sources})
    assert result["coverage"][0]["events"] == "conflict"
    assert result["cases"][0]["shared"] is None
    assert result["cases"][0]["fpl_only"] is None
    assert result["by_role"]["single"]["appearances"] == 2


def test_inconsistent_starters_do_not_erase_events(game: tuple[Row, Row]) -> None:
    official, sources = game
    payload = json.loads(sources["match_lineups"]["body"])
    payload["home_team"]["players"].append({"id": "400", "position": "Midfielder"})
    sources["match_lineups"] = _receipt(payload)
    result = _analyze([official], {44: sources})
    assert result["coverage"][0]["lineups"] == "conflict"
    assert result["cases"][0]["role"] is None
    assert result["by_position"]["FWD"]["shared"] == 1


def test_missing_sources_are_not_zero_evidence(game: tuple[Row, Row]) -> None:
    result = _analyze([game[0]], {})
    assert result["coverage"][0]["events"] == "missing"
    assert result["coverage"][0]["lineups"] == "missing"
    assert result["cases"][0]["fpl_only"] is None


def test_source_selection_rejects_ambiguous_or_unverified_links(game: tuple[Row, Row]) -> None:
    official, sources = game
    with duckdb.connect() as c:
        c.execute("""create table stg_pl_sdp_fixture_crosswalk (
            season varchar,fixture int,sdp_match_id int,corroborated_kickoff bool,
            corroborated_teams bool,corroborated_score bool,resolved_at timestamptz)""")
        c.execute(
            "insert into stg_pl_sdp_fixture_crosswalk values ('2026-27',9,44,true,true,true,?)",
            [_KICK],
        )
        c.execute("""create table raw_pl_sdp_payload (season varchar,sdp_match_id int,
            endpoint varchar,provider varchar, status_code int, payload_id varchar,
            fetched_at timestamptz,sha256 varchar,payload varchar)""")
        event = sources["match_events"]
        for delta in (-2, 1):
            c.execute(
                """insert into raw_pl_sdp_payload values
                ('2026-27',44,'match_events','pl_sdp',200,?,?,?,?)""",
                [str(delta), _CUTOFF + timedelta(seconds=delta), event["sha256"], event["body"]],
            )
        assert _sources(c, [official])[44]["match_events"]["payload_id"] == "-2"
        c.execute("insert into raw_pl_sdp_payload select * from raw_pl_sdp_payload")
        with pytest.raises(ValueError, match="ambiguous"):
            _sources(c, [official])
        c.execute("update stg_pl_sdp_fixture_crosswalk set corroborated_teams=false")
        with pytest.raises(ValueError, match="crosswalk"):
            _sources(c, [official])


def test_official_history_requires_exact_opta_anchor_and_sides(tmp_path: Path, sample: Row) -> None:
    sample["fixture"]["code"] = 454
    for player in sample["boot"]["elements"]:
        player["opta_code"] = f"p{player['code']}"
        player["web_name"] = f"Player {player['id']}"
    for club in sample["boot"]["teams"]:
        club["short_name"] = f"T{club['id']}"
    history = _read(tmp_path, _pack(tmp_path, sample))
    (match,) = _official(tmp_path, history)
    assert match["match_id"] == 454
    assert match["players"][1501]["team"] == "T1"
    assert match["players"][1501]["team_code"] == 44
    assert match["players"][1501]["opponent"] == "T2"
    sample["boot"]["elements"][0]["opta_code"] = "p2"
    bad = _read(tmp_path, _pack(tmp_path, sample))
    with pytest.raises(ValueError, match="identity"):
        _official(tmp_path, bad)


def test_non_checkpoint_path_refused_before_any_database_read(tmp_path: Path) -> None:
    fake = tmp_path / "fixture.duckdb"
    fake.write_bytes(b"")
    with pytest.raises(ValueError, match="retained"):
        report(tmp_path, fake)
