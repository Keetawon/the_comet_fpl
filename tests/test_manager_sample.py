"""Offline tests for the manager-sample capture and the transfer-behaviour aggregates."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from fpl.config import LiveApiSource
from fpl.ingest.fpl_api import (
    ApiNotFoundError,
    ApiResponseError,
    FplApiClient,
    LeagueStandingRow,
    ManagerHistory,
    ManagerTransfer,
)
from fpl.ingest.manager_sample import (
    ENTRIES_FILE,
    MANIFEST_FILE,
    SAMPLE_FILE,
    ManagerSampleError,
    capture_manager_sample,
    fetch_entry_record,
    fetch_top_entries,
    game_context,
    load_capture,
    read_entry_records,
    sample_entry_ids,
)
from fpl.jobs.capture_manager_sample import parse_gameweeks
from fpl.jobs.summarise_manager_transfers import summarise_captures
from fpl.transform.manager_transfers import (
    GameContext,
    extract_manager,
    game_from_capture,
    net_moves,
    simulate_free_transfers,
    summarise_group,
    timing_bucket,
    week_bucket,
)

CONFIG = LiveApiSource(
    base_url="https://fpl.test/api",
    endpoints={
        "bootstrap_static": "bootstrap-static/",
        "fixtures": "fixtures/",
        "element_summary": "element-summary/{element_id}/",
        "event_live": "event/{gw}/live/",
        "entry": "entry/{manager_id}/",
        "entry_event_picks": "entry/{manager_id}/event/{event}/picks/",
        "entry_transfers": "entry/{manager_id}/transfers/",
        "entry_history": "entry/{manager_id}/history/",
        "league_classic_standings": (
            "leagues-classic/{league_id}/standings/?page_standings={page}"
        ),
    },
    min_request_interval_seconds=0.0,
    timeout_seconds=5.0,
    max_retries=0,
    retry_backoff_base_seconds=0.0,
)
NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)
DEADLINES = {
    gw: datetime(2026, 8, 21, 17, 30, tzinfo=UTC) + timedelta(days=7 * (gw - 1))
    for gw in (1, 2, 3, 4)
}
# Positions: 1 GK, 2 DEF, 3 MID, 4 FWD.
POSITIONS = {10: 2, 11: 2, 12: 3, 13: 3, 14: 4, 15: 2, 16: 3, 17: 3, 18: 2, 19: 4}


def _bootstrap() -> dict[str, Any]:
    return {
        "total_players": 50,
        "events": [
            {"id": gw, "name": f"Gameweek {gw}", "deadline_time": DEADLINES[gw].isoformat()}
            for gw in sorted(DEADLINES)
        ],
        "teams": [
            {"id": 1, "name": "Alpha", "short_name": "ALP"},
            {"id": 2, "name": "Beta", "short_name": "BET"},
        ],
        "elements": [
            {"id": e, "code": 1000 + e, "web_name": f"P{e}", "element_type": pos, "team": 1 + e % 2}
            for e, pos in POSITIONS.items()
        ]
        + [{"id": 99, "code": 1099, "web_name": "Boss", "element_type": 5, "team": 1}],
        "chips": [
            {"id": 1, "name": "wildcard", "start_event": 2, "stop_event": 19, "number": 1},
            {"id": 2, "name": "bboost", "start_event": 1, "stop_event": 19, "number": 1},
        ],
        "game_config": {},
        "game_settings": {},
    }


def _row(event: int, used: int = 0, cost: int = 0, points: int = 50) -> dict[str, Any]:
    return {
        "event": event,
        "points": points,
        "total_points": points * event,
        "rank": 1,
        "overall_rank": 1,
        "bank": 0,
        "value": 1000,
        "event_transfers": used,
        "event_transfers_cost": cost,
        "points_on_bench": 0,
    }


def _history(rows: list[dict[str, Any]], chips: Sequence[tuple[int, str]] = ()) -> dict[str, Any]:
    return {
        "current": rows,
        "past": [],
        "chips": [
            {"name": name, "event": event, "time": DEADLINES[event].isoformat()}
            for event, name in chips
        ],
    }


def _transfer(entry: int, event: int, out: int, inn: int, hours_before: float) -> dict[str, Any]:
    return {
        "element_in": inn,
        "element_in_cost": 50,
        "element_out": out,
        "element_out_cost": 50,
        "entry": entry,
        "event": event,
        "time": (DEADLINES[event] - timedelta(hours=hours_before)).isoformat(),
    }


def _picks(event: int, captain: int) -> dict[str, Any]:
    return {
        "active_chip": None,
        "automatic_subs": [],
        "entry_history": _row(event),
        "picks": [
            {
                "element": element,
                "position": index + 1,
                "multiplier": 2 if element == captain else 1,
                "is_captain": element == captain,
                "is_vice_captain": False,
            }
            for index, element in enumerate(sorted(POSITIONS))
        ],
    }


def _standings(page: int, entries: list[int], has_next: bool) -> dict[str, Any]:
    return {
        "standings": {
            "has_next": has_next,
            "page": page,
            "results": [
                {
                    "entry": entry,
                    "rank": 50 * (page - 1) + index + 1,
                    "total": 900 - entry,
                    "entry_name": "Private Team Name",
                    "player_name": "Private Person",
                }
                for index, entry in enumerate(entries)
            ],
        }
    }


@contextmanager
def _client(routes: dict[str, Any], seen: list[str] | None = None) -> Iterator[FplApiClient]:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/")
        if request.url.query:
            path += "?" + request.url.query.decode()
        if seen is not None:
            seen.append(path)
        payload = routes.get(path)
        if callable(payload):
            payload = payload()
        if payload is None:
            return httpx.Response(404, json={"detail": "Not found."})
        if isinstance(payload, int):
            return httpx.Response(payload)
        return httpx.Response(200, json=payload)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        yield FplApiClient(config=CONFIG, client=http)


# --------------------------------------------------------------------------- client


def test_http_404_is_a_not_found_subclass_of_response_error() -> None:
    with _client({}) as client, pytest.raises(ApiNotFoundError) as caught:
        client.get_json("entry/1/history/")
    assert isinstance(caught.value, ApiResponseError)


def test_top_entries_page_until_n_and_never_model_names() -> None:
    seen: list[str] = []
    routes = {
        "leagues-classic/314/standings/?page_standings=1": _standings(1, [101, 102], True),
        "leagues-classic/314/standings/?page_standings=2": _standings(2, [103, 104], True),
    }
    with _client(routes, seen) as client:
        top = fetch_top_entries(client, 3)
    assert [row.entry for row in top] == [101, 102, 103]
    assert [row.rank for row in top] == [1, 2, 51]
    assert len(seen) == 2  # never asked for a page it did not need
    assert "player_name" not in LeagueStandingRow.model_fields
    assert "entry_name" not in LeagueStandingRow.model_fields


def test_top_entries_stop_at_the_last_page_and_reject_overlap() -> None:
    routes = {
        "leagues-classic/314/standings/?page_standings=1": _standings(1, [101, 102], True),
        "leagues-classic/314/standings/?page_standings=2": _standings(2, [103], False),
    }
    with _client(routes) as client:
        assert [row.entry for row in fetch_top_entries(client, 10)] == [101, 102, 103]
    routes["leagues-classic/314/standings/?page_standings=2"] = _standings(2, [102], False)
    with _client(routes) as client, pytest.raises(ApiResponseError, match="overlapped"):
        fetch_top_entries(client, 10)


def test_random_ids_are_seeded_distinct_and_bounded() -> None:
    first = sample_entry_ids(1000, 50, seed=7)
    assert first == sample_entry_ids(1000, 50, seed=7)
    assert first != sample_entry_ids(1000, 50, seed=8)
    assert len(set(first)) == 50
    assert all(1 <= entry <= 1000 for entry in first)
    with pytest.raises(ValueError, match="distinct"):
        sample_entry_ids(10, 11, seed=7)


def test_game_context_keeps_players_only_and_requires_total_players() -> None:
    game = game_context(_bootstrap(), captured_at=NOW)
    assert game["season"] == "2026-27"
    assert game["total_players"] == 50
    assert 99 not in {e["id"] for e in game["elements"]}
    assert game["chips"][0] == {"name": "bboost", "start_event": 1, "stop_event": 19}
    broken = _bootstrap()
    del broken["total_players"]
    with pytest.raises(ApiResponseError, match="total_players"):
        game_context(broken, captured_at=NOW)


def test_entry_record_missing_dormant_and_played_picks_only() -> None:
    seen: list[str] = []
    routes = {
        "entry/2/history/": _history([]),
        "entry/3/history/": _history([_row(2), _row(3)]),
        "entry/3/transfers/": [],
        "entry/3/event/2/picks/": _picks(2, 12),
        "entry/3/event/3/picks/": _picks(3, 14),
    }
    with _client(routes, seen) as client:
        assert fetch_entry_record(client, 1, [1, 2]) == {"entry": 1, "status": "missing"}
        dormant = fetch_entry_record(client, 2, [1, 2])
        played = fetch_entry_record(client, 3, [1, 2, 3])
    assert dormant["status"] == "ok" and dormant["transfers"] == [] and dormant["picks"] == {}
    assert "entry/2/transfers/" not in seen
    assert sorted(played["picks"]) == ["2", "3"]
    assert "entry/3/event/1/picks/" not in seen


# --------------------------------------------------------------------------- capture


def _entry_routes(entry: int) -> dict[str, Any]:
    return {
        f"entry/{entry}/history/": _history([_row(1), _row(2, used=1)]),
        f"entry/{entry}/transfers/": [_transfer(entry, 2, 10, 11, 3.0)],
        f"entry/{entry}/event/2/picks/": _picks(2, 14),
    }


def test_capture_resumes_repairs_tail_retries_errors_and_freezes_sample(
    tmp_path: Path,
) -> None:
    out = tmp_path / "data" / "top"
    routes: dict[str, Any] = {
        "bootstrap-static/": _bootstrap(),
        "leagues-classic/314/standings/?page_standings=1": _standings(1, [101, 102, 103], False),
        **_entry_routes(101),
        **_entry_routes(103),
        "entry/102/history/": 500,
    }
    kwargs: dict[str, Any] = {"kind": "top", "n": 3, "picks_events": [2], "now": lambda: NOW}
    with _client(routes) as client:
        first = capture_manager_sample(client, out, **kwargs)
    assert (first.ok, first.missing, first.error) == (2, 0, 1)
    assert json.loads((out / MANIFEST_FILE).read_text())["complete"] is False

    # An interrupted write leaves a partial line; the standings have also moved since.
    with (out / ENTRIES_FILE).open("a") as handle:
        handle.write('{"entry": 103, "status": "o')
    routes.update(_entry_routes(102))
    routes["leagues-classic/314/standings/?page_standings=1"] = _standings(1, [999], False)
    seen: list[str] = []
    with _client(routes, seen) as client:
        second = capture_manager_sample(client, out, **kwargs)
    assert (second.ok, second.missing, second.error, second.fetched_this_run) == (3, 0, 0, 1)
    assert all(path.startswith("entry/102/") for path in seen)  # only the failed entry
    sample = json.loads((out / SAMPLE_FILE).read_text())
    assert [row["entry"] for row in sample["entries"]] == [101, 102, 103]
    assert set(read_entry_records(out / ENTRIES_FILE)) == {101, 102, 103}
    manifest = json.loads((out / MANIFEST_FILE).read_text())
    assert manifest["complete"] is True and manifest["counts"]["ok"] == 3

    with _client(routes) as client, pytest.raises(ManagerSampleError, match="frozen"):
        capture_manager_sample(client, out, **{**kwargs, "n": 2})


def test_capture_refuses_a_publication_directory(tmp_path: Path) -> None:
    with _client({}) as client, pytest.raises(ManagerSampleError, match="publication"):
        capture_manager_sample(
            client, tmp_path / "dashboard" / "x", kind="top", n=1, now=lambda: NOW
        )


def test_load_capture_detects_a_changed_file(tmp_path: Path) -> None:
    out = tmp_path / "random"
    routes = {"bootstrap-static/": _bootstrap()}
    with _client(routes) as client:
        capture_manager_sample(client, out, kind="random", n=3, seed=1, now=lambda: NOW)
    _, manifest, records = load_capture(out)
    assert manifest["params"]["max_entry_id"] == 50
    assert {r["status"] for r in records} == {"missing"}
    with (out / ENTRIES_FILE).open("a") as handle:
        handle.write('{"entry": 1, "status": "missing"}\n')
    with pytest.raises(ManagerSampleError, match="changed"):
        load_capture(out)


def test_parse_gameweeks() -> None:
    assert parse_gameweeks("11-13,15") == [11, 12, 13, 15]
    assert parse_gameweeks("") == []
    with pytest.raises(ValueError, match="outside"):
        parse_gameweeks("0-3")


# --------------------------------------------------------------------------- transform


def test_free_transfers_bank_cap_squad_chips_and_violations() -> None:
    rows = [
        _row(1, used=0),  # first event: unlimited
        _row(2, used=0),  # holds 1 -> 2
        _row(3, used=3, cost=4),  # holds 2, one hit -> 1
        _row(4, used=6, cost=0),  # wildcard: holds 1, keeps it, no +1
        _row(5, used=0),  # holds 1 -> 2
        _row(6, used=0),  # 2 -> 3
        _row(7, used=0),  # 3 -> 4
        _row(8, used=0),  # 4 -> 5
        _row(9, used=0),  # 5 capped
        _row(10, used=2, cost=4),  # holds 5: a recorded hit the rule does not explain
    ]
    trace = simulate_free_transfers(ManagerHistory.model_validate(_history([])), {4: "wildcard"})
    assert trace.available == {}
    history = ManagerHistory.model_validate({"current": rows, "past": [], "chips": []})
    trace = simulate_free_transfers(history, {4: "wildcard"})
    assert trace.available == {1: None, 2: 1, 3: 2, 4: 1, 5: 1, 6: 2, 7: 3, 8: 4, 9: 5, 10: 5}
    assert trace.violations == (10,)


def _transfers(*moves: tuple[int, int]) -> list[ManagerTransfer]:
    base = datetime(2026, 9, 1, tzinfo=UTC)
    return [
        ManagerTransfer(
            element_out=out,
            element_in=inn,
            element_out_cost=50,
            element_in_cost=50,
            entry=1,
            event=2,
            time=base + timedelta(minutes=index),
        )
        for index, (out, inn) in enumerate(moves)
    ]


def test_net_moves_collapse_chains_and_buy_backs() -> None:
    chained = net_moves(_transfers((10, 11), (11, 12)), POSITIONS)
    assert chained.pairs == ((10, 12),)
    assert (chained.net_out, chained.net_in, chained.gross) == ((10,), (12,), 2)
    assert net_moves(_transfers((10, 11), (11, 10)), POSITIONS).pairs == ()


def test_net_moves_fall_back_to_same_position_pairing() -> None:
    # X (=19) is bought and resold three times, so only one out can follow the chain to it.
    moves = net_moves(
        _transfers((10, 19), (19, 13), (15, 19), (19, 18), (16, 19), (19, 14)), POSITIONS
    )
    assert moves.net_out == (10, 15, 16)
    assert moves.net_in == (13, 18, 14)
    # 10 follows the chain to 14; DEF 15 then takes DEF 18 and MID 16 takes MID 13.
    assert moves.pairs == ((10, 14), (15, 18), (16, 13))


def test_bucket_boundaries() -> None:
    assert [timing_bucket(h) for h in (0.5, 1, 5.9, 6, 23.9, 24, 71.9, 72)] == [
        "<1h",
        "1-6h",
        "1-6h",
        "6-24h",
        "6-24h",
        "1-3d",
        "1-3d",
        ">3d",
    ]
    assert week_bucket("freehit", 2, 9) == "freehit"
    assert week_bucket(None, None, 0) == "new_entry"
    assert week_bucket("bboost", 1, 4) == "3+"
    assert week_bucket(None, 2, 0) == "0"


def _context() -> GameContext:
    return game_from_capture(game_context(_bootstrap(), captured_at=NOW))


def test_group_summary_counts_moves_hits_chips_and_carries_no_entry_ids() -> None:
    context = _context()
    elite = 987_654_321
    records: list[dict[str, Any]] = [
        {
            "entry": elite,
            "status": "ok",
            "history": _history([_row(1), _row(2, used=2, cost=4), _row(3)], [(3, "wildcard")]),
            "transfers": [
                _transfer(elite, 2, 10, 11, 0.5),
                _transfer(elite, 2, 12, 13, 2.0),
                _transfer(elite, 3, 14, 19, 30.0),
            ],
            "picks": {"2": _picks(2, 14)},
        },
        {
            "entry": 123_456_789,
            "status": "ok",
            "history": _history([_row(2), _row(3)]),
            "transfers": [],
            "picks": {"2": _picks(2, 12)},
        },
        {"entry": 555_555_555, "status": "missing"},
    ]
    managers = [
        season
        for record in records
        if (season := extract_manager(record, [2, 3], context, active_from=2)) is not None
    ]
    assert [m.active for m in managers] == [True, False]
    summary = summarise_group(managers, [2, 3], context)
    gw2 = summary["gameweeks"]["2"]
    assert gw2["bucket_n"]["2"] == 1 and gw2["bucket_n"]["new_entry"] == 1
    # The second manager's first event is GW2 (unlimited): new_entry, not a "0" week.
    assert gw2["bucket_pct"]["new_entry"] == 50.0
    assert gw2["hit_pct"] == 50.0 and gw2["avg_hit_cost_when_hit"] == 4.0
    assert [p["element"] for p in gw2["top_in"]] == [11, 13]
    assert gw2["top_sets"][0]["managers"] == 1
    assert gw2["timing"]["pct_of_movers"]["<1h"] == 100.0
    assert gw2["captain_known"] == 2
    assert summary["gameweeks"]["3"]["bucket_n"]["wildcard"] == 1
    assert summary["gameweeks"]["3"]["wildcard_top_in"][0]["label"] == "P19 (BET)"
    assert summary["chips_remaining_pct"] == {"bboost:1-19": 100.0, "wildcard:2-19": 50.0}
    assert summary["free_transfer_rule_violations"] == 0
    dumped = json.dumps(summary)
    for record in records:
        assert str(record["entry"]) not in dumped


def test_summarise_captures_end_to_end_adds_an_active_random_group(tmp_path: Path) -> None:
    routes: dict[str, Any] = {"bootstrap-static/": _bootstrap()}
    ids = sample_entry_ids(50, 4, seed=3)
    for entry in ids[:2]:
        routes.update(_entry_routes(entry))
    routes[f"entry/{ids[2]}/history/"] = _history([_row(1), _row(2)])
    routes[f"entry/{ids[2]}/transfers/"] = []
    routes[f"entry/{ids[2]}/event/2/picks/"] = _picks(2, 12)
    with _client(routes) as client:
        capture_manager_sample(
            client,
            tmp_path / "rnd",
            kind="random",
            n=4,
            seed=3,
            picks_events=[2],
            now=lambda: NOW,
        )
    summary = summarise_captures([("random", tmp_path / "rnd")], 2, 2)
    assert summary["season"] == "2026-27"
    assert summary["sources"]["random"]["records"] == {"ok": 3, "missing": 1, "error": 0}
    assert summary["groups"]["random"]["managers"] == 3
    assert summary["groups"]["random_active"]["managers"] == 2
    assert summary["groups"]["random_active"]["gameweeks"]["2"]["bucket_pct"]["1"] == 100.0


def test_summarise_captures_rejects_mixed_seasons(tmp_path: Path) -> None:
    def capture(name: str, bootstrap: Callable[[], dict[str, Any]]) -> Path:
        with _client({"bootstrap-static/": bootstrap()}) as client:
            capture_manager_sample(
                client, tmp_path / name, kind="random", n=1, seed=1, now=lambda: NOW
            )
        return tmp_path / name

    def older() -> dict[str, Any]:
        payload = _bootstrap()
        for event in payload["events"]:
            event["deadline_time"] = event["deadline_time"].replace("2026", "2025")
        return payload

    first, second = capture("a", _bootstrap), capture("b", older)
    with pytest.raises(ManagerSampleError, match="several seasons"):
        summarise_captures([("a", first), ("b", second)], 2, 2)
