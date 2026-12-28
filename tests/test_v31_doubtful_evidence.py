"""Synthetic verified kickoff flags and terminal injury spells."""

import hashlib
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

import duckdb
import pytest

from fpl.artifacts.prospective_points import ProspectivePointsArtifact
from fpl.ingest.live_snapshot import _manifest, capture_payload
from fpl.jobs.v31_replay import ReplayInputs
from fpl.storage.db import apply_schema


def _at(day: int) -> datetime:
    return datetime(2026, 10, day, 12, tzinfo=UTC)


def _case(
    con: duckdb.DuckDBPyConnection, problem: str = ""
) -> tuple[ProspectivePointsArtifact, ReplayInputs]:
    apply_schema(con)
    season = "2026-27"
    teams = [{"id": i, "code": i + 10} for i in (1, 2)]
    events = [
        {"id": i, "finished": i < 5, "data_checked": i < 5, "is_next": i == 5} for i in range(1, 6)
    ]
    if problem == "provisional":
        events[2]["data_checked"] = False
    fixtures = [
        {
            "id": f,
            "team_h": 1,
            "team_a": 2,
            "event": gw,
            "kickoff_time": _at(day).isoformat(),
            "finished": True,
        }
        for gw, day, f in [(1, 4, 77), (2, 10, 93), (3, 15, 81), (4, 20, 88)]
    ]
    if problem == "unfinished":
        fixtures[2]["finished"] = False
    obs = []
    for gw, (day, f) in enumerate(((4, 77), (10, 93), (15, 81), (20, 88)), 1):
        obs.append(
            SimpleNamespace(
                season=season,
                code=321,
                fixture=f,
                gw=gw,
                team_code=11,
                opponent_code=12,
                was_home=True,
                kickoff_ts=_at(day).timestamp(),
                starts=0,
                starts_observed=True,
                minutes=0,
                was_unavailable_zero=gw > 2,
            )
        )
    if problem == "missing":
        del obs[1]
    if problem == "played":
        obs[1].minutes = 1
    if problem == "starts":
        obs[1].starts_observed = False
    if problem == "disagree":
        obs[1].was_unavailable_zero = True
    if problem == "venue":
        obs[1].was_home = False
    if problem == "club":
        obs[1].team_code = 12
    if problem == "dupe":
        obs.append(obs[1])
    if problem == "double":
        fixtures[2]["event"] = 2
        obs[2].gw = 2
    if problem == "no_later":
        for o in obs:
            o.was_unavailable_zero = False
    if problem == "relapse":
        obs[3].was_unavailable_zero = False
    current = b""
    for day in (3, 6, 10, 14, 16, 19, 22, 25):
        cid = f"capture-{day}"
        flag = (
            "d"
            if day <= 10
            or (day == 19 and problem == "relapse")
            or (day < 22 and problem == "no_later")
            else "i"
        )
        team = 1
        chance: int | None = 50 if flag == "d" else 0
        injury = "Thigh injury"
        news = _at(2)
        if day == 6 and problem == "interrupted":
            flag = "a"
        if day == 16 and problem == "reverted":
            flag = "d"
        if day == 10:
            if problem == "different":
                injury = "Knee injury"
            if problem == "stamp":
                news = _at(5)
            if problem == "future":
                news = _at(11)
            if problem == "healthy":
                flag = "a"
            if problem == "noninjury":
                injury = "Suspended"
            if problem == "changed":
                team = 2
        if day == 14 and problem == "null":
            chance = None
        if day == 22 and problem == "latest":
            chance = 25
        suffix = (
            "50% chance of playing"
            if flag == "d"
            else ("Expected back 29 Oct" if day >= 19 else "Unknown return date")
        )
        elem = {
            "id": 42,
            "code": 321,
            "team": team,
            "status": flag,
            "element_type": 3,
            "chance_of_playing_next_round": chance,
            "news_added": news.isoformat(),
            "news": injury + " - " + suffix,
        }
        if day == 10 and problem == "mixed_label":
            elem["news"] = "Thigh injury - Suspended, ineligible to face parent club"
        if day == 25:
            elem["news"] = "Knee injury - Expected back 25 Dec"
        registry: dict[str, Any] = {"teams": teams, "elements": [elem], "events": events}
        if day == 10 and problem == "duplicate_player":
            registry["elements"].append(elem.copy())
        item = capture_payload("bootstrap-static", registry)
        if day == 22:
            current = item.payload_json.encode()
        items = [item, capture_payload("fixtures", fixtures)]
        body, sha = _manifest(items)
        con.execute(
            "insert into snapshot_capture values (?,?,?,5,'synthetic',2,?,?)",
            [cid, _at(day), season, body, sha],
        )
        for payload in items:
            con.execute(
                "insert into snapshot_payload values (?,?,'',?,?,?,?)",
                [
                    cid,
                    payload.endpoint,
                    payload.payload_json,
                    payload.sha256,
                    payload.byte_count,
                    payload.row_count,
                ],
            )
        con.execute(
            """INSERT INTO stg_live_player_version
            (season,element,code,known_at,capture_id,element_type,position,team_id,status)
            VALUES (?,42,321,?,?,3,'MID',?,?)""",
            [season, _at(day), cid, team, flag],
        )
        for t in teams:
            con.execute(
                """INSERT INTO stg_live_team_version
                (season,team_id,team_code,known_at,capture_id,team_name,short_name)
                VALUES (?,?,?,?,?,'Test','TST')""",
                [season, t["id"], t["code"], _at(day), cid],
            )
    live = SimpleNamespace(
        bootstrap_known_at=_at(22),
        bootstrap_capture_id="capture-22",
        bootstrap_payload_sha256=hashlib.sha256(current).hexdigest(),
    )
    manifest = SimpleNamespace(season=season, gw_from=5, as_of=_at(23), live_inputs=live)
    engine = SimpleNamespace(_by_code={321: obs})
    inputs = SimpleNamespace(
        bootstrap=current, teams={1: 11, 2: 12}, runtime=SimpleNamespace(player_engine=engine)
    )
    return cast(ProspectivePointsArtifact, SimpleNamespace(manifest=manifest)), cast(
        ReplayInputs, inputs
    )


def _run(problem: str = "", sql: str = "") -> dict[str, Any]:
    from scripts.v31_doubtful_evidence import evidence

    with duckdb.connect() as con:
        a, data = _case(con, problem)
        if sql:
            con.execute(sql)
        result = evidence(con, a, data, {321})
        return cast(dict[str, Any], result["players"]["321"])


@pytest.mark.parametrize("problem", ["", "double"])
def test_support_uses_capture_at_kickoff_not_later_revisions(problem: str) -> None:
    r = _run(problem)
    assert r["reason"] == "linked"
    assert r["fixtures"] == [77, 93]
    assert r["club_code"] == 11
    assert r["latest"]["capture_id"] == "capture-22"
    assert r["latest"]["status"] == "i" and r["latest"]["chance"] == 0
    assert [v["status"] for v in r["proof"]] == ["d", "d", "i", "i"]
    assert [v["fixture"] for v in r["proof"]] == [77, 93, 81, 88]
    assert [v["capture_id"] for v in r["proof"]] == [
        "capture-3",
        "capture-10",
        "capture-14",
        "capture-19",
    ]
    for v in r["proof"]:
        assert v["injury"] == "Thigh injury"
        assert len(v["sha256"]) == 64
        assert v["news_added"] == _at(2).isoformat()
        assert v["news_added"] <= v["known_at"] <= v["kickoff"]


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "interrupted",
        "reverted",
        "played",
        "starts",
        "club",
        "different",
        "stamp",
        "relapse",
        "null",
        "no_later",
        "noninjury",
        "mixed_label",
        "changed",
        "latest",
        "provisional",
        "unfinished",
    ],
)
def test_evidence_gaps_keep_all_absences_unchanged(problem: str) -> None:
    r = _run(problem)
    assert r["reason"] != "linked"
    assert r["fixtures"] == []


@pytest.mark.parametrize("problem", ["future", "disagree", "dupe", "duplicate_player", "venue"])
def test_reject_contradictions(problem: str) -> None:
    with pytest.raises(ValueError, match=r"identity|history|future|status|bootstrap|duplicate"):
        _run(problem)


@pytest.mark.parametrize(
    "sql",
    [
        "update snapshot_payload set sha256='bad' where endpoint='bootstrap-static' "
        "and capture_id='capture-10'",
        "update snapshot_capture set manifest_sha256='bad' where capture_id='capture-10'",
        "update stg_live_player_version set status='i' where capture_id='capture-10'",
        "update stg_live_team_version set team_code=101 "
        "where capture_id='capture-10' and team_id=1",
    ],
)
def test_reject_tampered_evidence(sql: str) -> None:
    with pytest.raises(ValueError, match=r"identity|digest|status|bootstrap"):
        _run(sql=sql)
