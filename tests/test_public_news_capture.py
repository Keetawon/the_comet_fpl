"""Offline news capture contracts; no evaluation outcomes or external API calls."""

from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from fpl.ingest.public_news import (
    MAX_RESPONSE_BYTES,
    OPENAI_MODEL,
    PROMPT_SHA256,
    CaptureError,
    NewsCaptureConfig,
    XSource,
    capture_fpl_snapshot,
    run_capture,
    summarize_observation,
)
from fpl.jobs.capture_public_news import main
from fpl.storage.public_news import CaptureStatus, NewsStore, SourceObservation, canonical

NOW = datetime(2026, 9, 19, 12, tzinfo=UTC)
SUMMARY = {
    "title_en": "Manager hopes for a return",
    "title_th": "ผู้จัดการหวังว่านักเตะจะกลับมา",
    "summary_en": "The manager hopes the player returns next week; no return was confirmed.",
    "summary_th": "ผู้จัดการหวังว่านักเตะจะกลับมาสัปดาห์หน้า แต่ยังไม่ได้ยืนยัน",
    "category": "injury",
    "has_substantive_update": True,
}


def source(**values: Any) -> XSource:
    return XSource(
        source_id="club", name="Club", handle="ClubOfficial", reuse_approved=True, **values
    )


def config(**values: Any) -> NewsCaptureConfig:
    return NewsCaptureConfig(enabled=True, x_enabled=True, x_sources=[source()], **values)


def observation(
    text: str = "A", when: datetime = NOW, record_id: str = "100"
) -> tuple[SourceObservation, bytes]:
    raw = canonical({"text": text, "id": record_id})
    return SourceObservation(
        source_id="club",
        source_name="Club",
        source_record_id=record_id,
        source_url=f"https://x.com/ClubOfficial/status/{record_id}",
        source_published_at=NOW - timedelta(days=1),
        captured_at=when,
        known_at=when,
        content_sha256=hashlib.sha256(raw).hexdigest(),
        text=text,
        source_kind="x",
        active=bool(text),
    ), raw


def x_response(*, data: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    posts = (
        data
        if data is not None
        else [
            {
                "id": "100",
                "text": "Manager hopes to have him back.",
                "created_at": "2026-09-18T09:00:00Z",
            }
        ]
    )
    return {"data": posts, "meta": {"result_count": len(posts)}}


def ai_response() -> dict[str, Any]:
    return {
        "status": "completed",
        "output": [
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": json.dumps(SUMMARY)}],
            }
        ],
    }


def fpl_snapshot(
    path: Path,
    *,
    news: str | None = "Knock - being assessed",
    captured: datetime = NOW,
    code: int = 10,
) -> Path:
    path.mkdir()
    payload = {
        "teams": [{"id": 1, "code": 99, "name": "Club"}],
        "elements": [
            {
                "id": 9,
                "code": code,
                "element_type": 3,
                "team": 1,
                "web_name": "Exact player",
                "news": news,
                "news_added": "2026-09-17T12:00:00Z",
                "scout_news_link": "http://127.0.0.1/private-not-fetched",
            },
            {"element_type": 5},
        ],
    }
    raw = gzip.compress(canonical(payload), mtime=0)
    (path / "bootstrap-static.json.gz").write_bytes(raw)
    (path / "SHA256SUMS").write_text(
        hashlib.sha256(raw).hexdigest() + "  bootstrap-static.json.gz\n", encoding="utf-8"
    )
    (path / "manifest.json").write_text(
        json.dumps({"season": "2026-27", "captured_at": captured.isoformat()})
    )
    return path


def test_no_keys_disabled_or_unapproved_never_network(tmp_path: Path) -> None:
    calls: list[str] = []
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: calls.append(str(request.url)))
    ) as client:  # type: ignore[arg-type, return-value]
        store = NewsStore(tmp_path / "news.sqlite")
        assert (
            run_capture(
                NewsCaptureConfig(x_sources=[source()]),
                store,
                client=client,
                env={},
                clock=lambda: NOW,
            )[0].status
            == "disabled"
        )
        assert (
            run_capture(config(), store, client=client, env={}, clock=lambda: NOW)[0].status
            == "missing_key"
        )
        unapproved = NewsCaptureConfig(
            enabled=True,
            x_enabled=True,
            x_sources=[XSource(source_id="club", name="Club", handle="ClubOfficial")],
        )
        assert (
            run_capture(
                unapproved,
                store,
                client=client,
                env={"X_BEARER_TOKEN": "secret"},
                clock=lambda: NOW,
            )[0].status
            == "unapproved"
        )
        assert calls == []


def test_x_incremental_ids_summary_cache_and_secret_boundary(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert "secret" not in str(request.url)
        return httpx.Response(
            200, json=x_response() if request.url.host == "api.x.com" else ai_response()
        )

    store = NewsStore(tmp_path / "news.sqlite")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        for day in (0, 1):
            states = run_capture(
                config(),
                store,
                client=client,
                env={"X_BEARER_TOKEN": "x-secret", "OPENAI_API_KEY": "ai-secret"},
                clock=lambda day=day: NOW + timedelta(days=day),
            )
            assert states[0].status == "ok"
            assert states[0].summary_status == "ok"
    assert [r.url.host for r in requests] == ["api.x.com", "api.openai.com", "api.x.com"]
    assert [r.extensions["timeout"]["read"] for r in requests] == [5.0, 20.0, 5.0]
    assert requests[2].url.params["since_id"] == "100"
    assert "expansions" not in requests[0].url.params
    body = json.loads(requests[1].content)
    assert body["store"] is False
    assert body["model"] == OPENAI_MODEL
    assert "tools" not in body
    assert body["text"]["format"]["strict"] is True
    assert body["text"]["format"]["schema"]["additionalProperties"] is False
    schema = body["text"]["format"]["schema"]
    assert set(schema["required"]) == set(schema["properties"])
    assert all("default" not in prop for prop in schema["properties"].values())
    assert store.recent_observations()[0].known_at == NOW
    assert store.recent_observations()[0].player_code is None
    assert b"x-secret" not in store.path.read_bytes()
    assert b"ai-secret" not in store.path.read_bytes()


@pytest.mark.parametrize("incomplete", [False, True])
def test_paginated_full_text_window_is_atomic_and_can_backfill_older_teams(
    tmp_path: Path, incomplete: bool
) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    old, raw = observation(record_id="100")
    store.append(old, raw)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "200",
                            "text": "Club A truncated...",
                            "created_at": "2026-09-18T10:00:00Z",
                            "note_tweet": {
                                "text": "Club A complete report; player remains doubtful."
                            },
                        }
                    ],
                    "meta": {"result_count": 1, "next_token": "older-page"},
                },
            )
        if incomplete:
            return httpx.Response(400, json={"detail": "test failure"})
        return httpx.Response(
            200,
            json=x_response(
                data=[
                    {
                        "id": "50",
                        "text": "Club B earlier report",
                        "created_at": "2026-09-18T08:00:00Z",
                    },
                ]
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        status = run_capture(
            config(x_max_pages=2, x_lookback_hours=72, summarize=False),
            store,
            client=client,
            env={"X_BEARER_TOKEN": "secret"},
            clock=lambda: NOW,
        )[0]
    assert all("since_id" not in r.url.params for r in requests)
    assert requests[1].url.params["next_token"] == "older-page"
    assert requests[0].url.params["end_time"] == requests[1].url.params["end_time"]
    assert requests[0].url.params["tweet.fields"] == "created_at,note_tweet"
    if incomplete:
        assert status.status == "error" and status.truncated
        assert store.since_id("club") == "100"
        assert len(store.recent_observations()) == 1
    else:
        assert status.status == "ok" and not status.truncated
        posts = {o.source_record_id: o for o in store.recent_observations()}
        assert set(posts) == {"50", "100", "200"}
        assert posts["200"].text == "Club A complete report; player remains doubtful."
    assert store.reserved_microusd("x", "2026-09") == 100_000


def test_page_bound_does_not_commit_a_partial_window_or_advance_cursor(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    response = x_response()
    response["meta"]["next_token"] = "more"
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    ) as client:
        status = run_capture(
            config(summarize=False),
            store,
            client=client,
            env={"X_BEARER_TOKEN": "secret"},
            clock=lambda: NOW,
        )[0]
    assert status.status == "error" and status.truncated
    assert store.since_id("club") is None


def test_restart_after_recent_search_window_omits_expired_cursor(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    original, raw = observation()
    store.append(original, raw)
    later = NOW + timedelta(days=20)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json=x_response(
                data=[
                    {
                        "id": "200",
                        "text": "A new reported update.",
                        "created_at": (later - timedelta(hours=1)).isoformat(),
                    }
                ]
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = run_capture(
            config(summarize=False),
            store,
            client=client,
            env={"X_BEARER_TOKEN": "secret"},
            clock=lambda: later,
        )
    assert result[0].status == "ok"
    assert "since_id" not in requests[0].url.params
    assert {row.source_record_id for row in store.recent_observations()} == {"100", "200"}
    assert store.since_id("club", published_after=later - timedelta(days=7)) == "200"


def test_summary_retry_uses_remaining_shared_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    elapsed = 0.0
    read_timeouts: list[float] = []
    monkeypatch.setattr("fpl.ingest.public_news.time.monotonic", lambda: elapsed)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal elapsed
        read_timeouts.append(request.extensions["timeout"]["read"])
        if len(read_timeouts) == 1:
            elapsed = 21.0
            raise httpx.ReadTimeout("synthetic delayed generation")
        return httpx.Response(200, json=ai_response())

    store = NewsStore(tmp_path / "news.sqlite")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = summarize_observation(
            observation()[0],
            store,
            config(),
            client,
            key="secret",
            clock=lambda: NOW,
            sleep=lambda _: None,
        )
    assert result.summary.title_en == SUMMARY["title_en"]
    assert read_timeouts == [20.0, 9.0]
    with closing(sqlite3.connect(store.path)) as db:
        costs = db.execute("SELECT microusd FROM reservations WHERE provider='openai'").fetchall()
    assert len(costs) == 2 and costs[0] == costs[1]


@pytest.mark.parametrize("handle", ["FFScout", "Account12345678"])
def test_team_news_profile_is_bounded_private_and_preserves_fpl(
    tmp_path: Path, handle: str
) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    fpl_status = capture_fpl_snapshot(
        fpl_snapshot(tmp_path / "fpl"), store, season="2026-27", clock=lambda: NOW
    )
    fpl_rows = store.recent_observations(source_id="fpl")
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.x.com"
        requests.append(request)
        return httpx.Response(200, json=x_response())

    original_source = {
        "source_id": "ffscout",
        "name": "Fantasy Football Scout",
        "handle": handle,
        "team_code": None,
        "team_name": None,
        "season": None,
        "reuse_approved": True,
    }
    scoped_source = {
        **original_source,
        "source_id": "ffscout_team_news_v1",
        "topic": "team_news",
    }
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        for settings in (original_source, scoped_source):
            statuses = run_capture(
                NewsCaptureConfig(
                    enabled=True,
                    x_enabled=True,
                    summarize=False,
                    x_sources=[XSource.model_validate(settings)],
                    x_max_results=10,
                    x_monthly_budget_usd=0.10,
                    openai_monthly_budget_usd=0,
                ),
                store,
                client=client,
                env={"X_BEARER_TOKEN": "x-test", "OPENAI_API_KEY": "ai-test"},
                clock=lambda: NOW,
            )
            assert len(statuses) == 1
            assert statuses[0].status == "ok"
            assert statuses[0].summary_status == "disabled"
            assert statuses[0].summarized == 0
    assert len(requests) == 2
    base_query = f"from:{handle} -is:retweet -is:reply"
    assert requests[0].url.params["query"] == base_query
    query = requests[1].url.params["query"]
    assert query.startswith(base_query + " (") and query.endswith(")")
    assert query.count("from:") == 1
    assert len(query) <= 512
    for term in (
        '"team news"',
        '"press conference"',
        "injury",
        "training",
        "suspension",
        '"starting XI"',
        "lineup",
        "rotation",
        "transfer",
        "signing",
    ):
        assert term in query
    assert all(request.url.params["max_results"] == "10" for request in requests)
    assert "since_id" not in requests[1].url.params
    with closing(sqlite3.connect(store.path)) as db:
        for settings in (original_source, scoped_source):
            row = db.execute(
                "SELECT raw FROM observations WHERE source_id=?", (settings["source_id"],)
            ).fetchone()
            assert row and row[0] == canonical(
                {"post": x_response()["data"][0], "source": settings}
            )
        assert db.execute("SELECT COUNT(*) FROM summaries").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM observations WHERE source_id='fpl'").fetchone()[
            0
        ] == len(fpl_rows)
    assert store.reserved_microusd("openai", "2026-09") == 0
    assert store.reserved_microusd("x", "2026-09") == 100_000
    assert store.recent_observations(source_id="fpl") == fpl_rows
    assert (
        next(state for state in store.latest_statuses() if state.source_id == "fpl") == fpl_status
    )


def test_unsupported_x_topic_is_rejected() -> None:
    with pytest.raises(ValidationError, match="topic"):
        XSource.model_validate(
            {
                "source_id": "ffscout_team_news_v1",
                "name": "Scout",
                "handle": "FFScout",
                "topic": "injury OR from:any",
            }
        )


def test_append_only_aba_missing_and_cutoff(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    first = store.append(*observation())
    unchanged = store.append(*observation(when=NOW + timedelta(hours=1)))
    assert first == unchanged
    second = store.append(*observation("B", NOW + timedelta(hours=2)))
    third = store.append(*observation("A", NOW + timedelta(hours=3)))
    assert third.content_sha256 == first.content_sha256
    assert third.version_id != first.version_id
    assert store.recent_observations(as_of=NOW + timedelta(hours=2))[0] == second
    assert store.recent_observations(as_of=NOW)[0] == first
    assert store.recent_observations(as_of=NOW - timedelta(seconds=1)) == []
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 3
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM observations")
    readonly = NewsStore(store.path, read_only=True)
    assert readonly.recent_observations() == store.recent_observations()
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        readonly.append(*observation("C", NOW + timedelta(hours=4)))
    store.path.rename(tmp_path / "closed-connections.sqlite")


def test_atomic_capture_and_hash_guard(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    with pytest.raises(ValueError, match="hash mismatch"):
        store.append_batch([observation(record_id="1"), (observation(record_id="2")[0], b"bad")])
    assert store.recent_observations() == []
    earlier = observation()[0].model_copy(update={"known_at": NOW - timedelta(days=1)})
    with pytest.raises(ValueError, match="actual capture"):
        store.append(earlier, observation()[1])


def test_budget_reserved_before_call_and_retry_persists(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        assert store.reserved_microusd("x", "2026-09") == 50000
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        status = run_capture(
            config(x_monthly_budget_usd=0.05),
            store,
            client=client,
            env={"X_BEARER_TOKEN": "secret"},
            clock=lambda: NOW,
            sleep=lambda _: None,
        )[0]
        assert status.status == "budget_exhausted"
        assert len(calls) == 1
        reopened = NewsStore(store.path)
        run_capture(
            config(x_monthly_budget_usd=0.05),
            reopened,
            client=client,
            env={"X_BEARER_TOKEN": "secret"},
            clock=lambda: NOW,
        )
        assert len(calls) == 1
    assert store.reserve("x", 50000, cap_microusd=50000, now=NOW + timedelta(days=30))


@pytest.mark.parametrize(
    "response",
    [
        {
            "data": [{"id": "100", "text": "A", "created_at": "2026-09-18T09:00:00Z"}],
            "meta": {"result_count": 2},
        },
        {"data": [], "meta": {"result_count": 0}, "errors": [{"detail": "secret"}]},
        x_response(data=[{"id": "100", "text": "A", "created_at": "2026-09-20T09:00:00Z"}]),
    ],
)
def test_malformed_x_is_safe_status_and_keeps_previous(tmp_path: Path, response: object) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    previous = store.append(*observation())
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    ) as client:
        status = run_capture(
            config(), store, client=client, env={"X_BEARER_TOKEN": "secret"}, clock=lambda: NOW
        )[0]
    assert status.status == "error"
    assert "secret" not in status.model_dump_json()
    assert store.recent_observations() == [previous]


@pytest.mark.parametrize("bad", ["refusal", "tool", "incomplete", "extra", "oversize"])
def test_openai_rejects_invalid_and_refusal_outputs(tmp_path: Path, bad: str) -> None:
    reply = ai_response()
    if bad == "refusal":
        reply["output"][0]["content"].append({"type": "refusal", "refusal": "No"})
    elif bad == "tool":
        reply["output"].append({"type": "function_call"})
    elif bad == "incomplete":
        reply["status"] = "incomplete"
    elif bad == "extra":
        reply["output"][0]["content"][0]["text"] = json.dumps({**SUMMARY, "xp": 5})
    store = NewsStore(tmp_path / "news.sqlite")
    response = (
        httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 1))
        if bad == "oversize"
        else httpx.Response(200, json=reply)
    )
    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as client:
        with pytest.raises(CaptureError):
            summarize_observation(
                observation()[0], store, config(), client, key="secret", clock=lambda: NOW
            )
    assert store.latest_summary(observation()[0].content_sha256, as_of=NOW) is None


def test_fpl_retained_identity_tombstone_and_independent_gpt(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    captured = NOW - timedelta(hours=1)
    capture_fpl_snapshot(
        fpl_snapshot(tmp_path / "first", captured=captured),
        store,
        season="2026-27",
        clock=lambda: NOW,
    )
    row = store.recent_observations()[0]
    assert row.player_code == 10
    assert row.team_code == 99
    assert row.known_at == captured
    assert row.source_published_at == NOW - timedelta(days=2)
    assert row.source_snapshot_id is not None
    assert row.source_url == "https://fantasy.premierleague.com/"
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=ai_response()))
    ) as client:
        result = run_capture(
            NewsCaptureConfig(enabled=True),
            store,
            client=client,
            env={"OPENAI_API_KEY": "secret"},
            clock=lambda: NOW,
        )
        assert result[-1].source_id == "fpl"
        assert result[-1].summary_status == "ok"
    assert store.last_successes(as_of=NOW)["fpl"] == captured
    capture_fpl_snapshot(
        fpl_snapshot(tmp_path / "clear", news=""), store, season="2026-27", clock=lambda: NOW
    )
    assert store.recent_observations()[0].active is False
    assert store.recent_observations(as_of=captured)[0].active is True
    summary = store.summary_for(row.content_sha256, OPENAI_MODEL, PROMPT_SHA256)
    assert summary and summary.summary.summary_th


def test_fpl_missing_is_not_tombstone_and_checksum_rejected(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    with pytest.raises(ValueError, match="absent"):
        capture_fpl_snapshot(
            fpl_snapshot(tmp_path / "missing", news=None),
            store,
            season="2026-27",
            clock=lambda: NOW,
        )
    snapshot = fpl_snapshot(tmp_path / "broken")
    (snapshot / "bootstrap-static.json.gz").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum mismatch"):
        capture_fpl_snapshot(snapshot, store, season="2026-27", clock=lambda: NOW)
    assert store.recent_observations() == []


@pytest.mark.parametrize(
    "changes",
    [
        {"source_id": "fpl"},
        {"handle": "bad) OR from:any"},
        {"team_code": 1},
        {"reuse_approved": "yes"},
    ],
)
def test_config_trust_boundary(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        XSource.model_validate({"source_id": "club", "name": "Club", "handle": "Club", **changes})


def test_cli_disabled_receipt_write_once_and_private_store(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("enabled: false\n")
    args = [
        "--config",
        str(config_path),
        "--store",
        str(tmp_path / "news.sqlite"),
        "--output",
        str(tmp_path / "receipt.json"),
    ]
    assert main(args) == 0
    assert json.loads((tmp_path / "receipt.json").read_text())["sources"][0]["status"] == "disabled"
    with pytest.raises(SystemExit):
        main(args)
    with pytest.raises(SystemExit):
        main(
            [
                "--config",
                str(config_path),
                "--store",
                str(tmp_path / "public" / "news.sqlite"),
                "--output",
                str(tmp_path / "private.json"),
            ]
        )


def test_source_filtered_before_summary_limit(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    original = store.append(*observation("The manager hopes he returns next week."))
    unrelated = []
    for number in range(201):
        row, raw = observation(when=NOW + timedelta(hours=1), record_id=str(number + 1000))
        unrelated.append((row.model_copy(update={"source_id": "unrelated"}), raw))
    store.append_batch(unrelated)
    assert all(row.source_id == "unrelated" for row in store.recent_observations(limit=200))
    assert store.recent_observations(limit=200, source_id="club") == [original]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.x.com":
            return httpx.Response(200, json=x_response(data=[]))
        return httpx.Response(200, json=ai_response())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = run_capture(
            config(),
            store,
            client=client,
            env={"X_BEARER_TOKEN": "secret", "OPENAI_API_KEY": "secret"},
            clock=lambda: NOW + timedelta(hours=2),
        )
    assert result[0].summarized == 1
    assert store.latest_summary(original.content_sha256, as_of=NOW + timedelta(hours=2))


def test_withdrawn_approval_blocks_calls_even_when_disabled(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    store.append(*observation())
    withdrawn = NewsCaptureConfig(x_sources=[source().model_copy(update={"reuse_approved": False})])

    def no_request(_: httpx.Request) -> httpx.Response:
        pytest.fail("withdrawn source must not make a provider request")

    with httpx.Client(transport=httpx.MockTransport(no_request)) as client:
        result = run_capture(
            withdrawn,
            store,
            client=client,
            env={"X_BEARER_TOKEN": "secret", "OPENAI_API_KEY": "secret"},
            clock=lambda: NOW,
        )
    assert result[0].status == "unapproved"
    assert result[0].summary_status == "disabled"
    assert store.latest_statuses(as_of=NOW)[0].status == "unapproved"


def test_capture_status_time_is_completion_not_request_start(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    stamps = iter(NOW + timedelta(seconds=n) for n in range(4))
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=x_response()))
    ) as client:
        result = run_capture(
            config(),
            store,
            client=client,
            env={"X_BEARER_TOKEN": "secret"},
            clock=lambda: next(stamps),
        )
    assert result[0].source_checked_at == NOW + timedelta(seconds=2)
    assert result[0].checked_at == NOW + timedelta(seconds=3)
    assert store.latest_statuses(as_of=NOW) == []
    assert store.recent_observations(as_of=NOW) == []


def test_same_raw_cannot_relabel_player_or_club(tmp_path: Path) -> None:
    store = NewsStore(tmp_path / "news.sqlite")
    row, raw = observation()
    store.append(row, raw)
    with pytest.raises(ValueError, match="conflicting news metadata"):
        store.append(row.model_copy(update={"team_code": 999}), raw)


def test_cli_never_echoes_misplaced_credential(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = tmp_path / "bad.yaml"
    settings.write_text("enabled: false\napi_key: DO-NOT-LOG-THIS-KEY\n")
    with pytest.raises(SystemExit):
        main(
            [
                "--config",
                str(settings),
                "--store",
                str(tmp_path / "news.sqlite"),
                "--output",
                str(tmp_path / "receipt.json"),
            ]
        )
    captured = capsys.readouterr()
    assert "DO-NOT-LOG-THIS-KEY" not in captured.err + captured.out


@pytest.mark.parametrize("web_only", [False, True])
def test_cli_x_opt_in_and_web_only_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, web_only: bool
) -> None:
    from fpl.jobs.capture_public_news import main

    config_file = tmp_path / "news.yaml"
    config_file.write_text(
        "enabled: true\nsummarize: false\n"
        + f"x_enabled: {str(web_only).lower()}\n"
        + "x_sources:\n  - {source_id: scout, handle: FFScout, name: Scout, "
        + "reuse_approved: true}\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text("X_BEARER_TOKEN=fixture-key\n", encoding="utf-8")
    client_class = httpx.Client
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.host == "api.x.com"
        assert request.url.params["max_results"] == "10"
        return httpx.Response(200, json={"meta": {"result_count": 0}})

    monkeypatch.setattr(
        "fpl.jobs.capture_public_news.httpx.Client",
        lambda **kwargs: client_class(transport=httpx.MockTransport(handler), **kwargs),
    )
    store_path = tmp_path / "news.sqlite3"
    for mode, expected in ((["--web-only"] if web_only else [], 0), (["--include-x"], 1)):
        output = tmp_path / f"receipt-{expected}.json"
        assert (
            main(
                [
                    "--config",
                    str(config_file),
                    "--store",
                    str(store_path),
                    "--output",
                    str(output),
                    *mode,
                ]
            )
            == 0
        )
        receipt = json.loads(output.read_text(encoding="utf-8"))
        assert receipt["x_attempts"] == len(requests) == expected
        state = receipt["sources"][0]
        if expected == 0:
            assert (state["status"], state["reason"]) == (
                "disabled",
                "X capture skipped (web-first default)",
            )
        month = datetime.now(UTC).strftime("%Y-%m")
        assert NewsStore(store_path).reserved_microusd("x", month) == expected * 50_000


@pytest.mark.parametrize("away_prefix", ["", "In contrast, "])
def test_hybrid_primary_selection_bounds_and_source_isolation(
    tmp_path: Path, away_prefix: str
) -> None:
    from datetime import timedelta
    from email.utils import format_datetime

    from fpl.ingest.public_news_web import SPORTS_MOLE_HOST, WebClub, WebSource

    clubs = {
        code: WebClub(
            team_code=team_id,
            team_name=name,
            official_name=name,
            official_hosts=[hostname],
            preview_slugs=[slug],
        )
        for code, team_id, name, hostname, slug in [
            ("ARS", 3, "Arsenal", "arsenal.com", "arsenal"),
            ("BOU", 91, "Bournemouth", "afcb.co.uk", "bournemouth"),
        ]
    }
    settings = NewsCaptureConfig(
        enabled=True,
        summarize=False,
        web_clubs=clubs,
        x_sources=[source()],
        web_sources=[
            WebSource(
                source_id="sportsmole",
                name="Sports Mole",
                adapter="sportsmole_preview",
                tier="fallback",
                url=f"https://www.{SPORTS_MOLE_HOST}/football/premier-league/",
            ),
            WebSource(
                source_id="beat",
                name="Local Beat",
                adapter="rss",
                club="ARS",
                url="https://regional-news.com/arsenal?service=rss",
            ),
            WebSource(
                source_id="down",
                name="Broken Beat",
                adapter="rss",
                club="BOU",
                url="https://broken-news.com/rss",
            ),
        ],
    )
    preview = (
        "/football/arsenal/preview/arsenal-vs-bournemouth-prediction-team-news-lineups_42.html"
    )
    calls = []
    date = NOW - timedelta(hours=2)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert "authorization" not in request.headers
        if request.url.host == "broken-news.com":
            return httpx.Response(403)
        if request.url.path == "/arsenal":
            rss = "".join(
                f"<item><title>{title}</title><link>https://regional-news.com/{n}?at_medium=RSS</link>"
                f"<pubDate>{format_datetime(date - timedelta(hours=n))}</pubDate></item>"
                for n, title in enumerate(
                    [
                        "Arsenal U21 team news",
                        "Arsenal injury update",
                        "Arsenal press conference",
                        "Arsenal fitness update",
                        "Arsenal kit quiz",
                        "Team news ahead of London City Lionesses",
                    ]
                )
            )
            return httpx.Response(200, text=f"<rss><channel>{rss}</channel></rss>")
        if request.url.path == "/football/premier-league/":
            return httpx.Response(200, text=f"<a href='{preview}'>Team news</a>")
        if request.url.path == preview:
            return httpx.Response(
                200,
                text=f"""
                <meta property="article:published_time" content="{date.isoformat()}">
                <article><h2>Match preview</h2><p>Match preview marker</p>
                <h2>Team News</h2><p>Arsenal confirmed an unrelated injury.</p>
                <p>{away_prefix}Bournemouth will assess Player A after his recent injury.</p>
                <p><strong>Bournemouth possible starting lineup:</strong></p>
                <p>Starting lineup marker</p><h2>Prediction</h2><p>Prediction marker</p></article>
            """,
            )
        assert request.url.path in {"/1", "/2", "/3"}
        return httpx.Response(
            200,
            text="""
            <article><p>Arsenal confirmed that Player B remains sidelined with an injury.</p>
            <script>omit script text</script><aside><p>omit aside text</p></aside>
            <p>The manager said he expects further assessment before the next match.</p></article>
        """,
        )

    store = NewsStore(tmp_path / "news.sqlite3")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        statuses = run_capture(
            settings, store, client=client, env={"X_BEARER_TOKEN": "ignored"}, clock=lambda: NOW
        )
    assert {"/0", "/4", "/5"}.isdisjoint(calls)
    assert {s.source_id: s.status for s in statuses} == {
        "beat": "ok",
        "sportsmole": "ok",
        "down": "error",
        "club": "disabled",
    }
    rows = store.recent_observations()
    assert {row.source_url for row in rows if row.team_code == 3} == {
        "https://regional-news.com/1",
        "https://regional-news.com/2",
    }
    (fallback,) = (row for row in rows if row.source_id == "sportsmole")
    assert fallback.team_code == 91
    assert "Bournemouth will assess" in fallback.text
    assert all(row.player_code is None for row in rows)
    private_text = " ".join(row.text for row in rows)
    assert "omit" not in private_text and "marker" not in private_text
    assert "unrelated" not in private_text
    assert store.reserved_microusd("x", NOW.strftime("%Y-%m")) == 0

    # A feed outage cannot queue a fallback for a retained qualifying primary.
    calls.clear()
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: (
                httpx.Response(503) if request.url.host == "regional-news.com" else handler(request)
            )
        )
    ) as client:
        run_capture(settings, store, client=client, env={}, clock=lambda: NOW)
    assert [r.team_code for r in store.recent_observations() if r.source_id == "sportsmole"] == [91]


@pytest.mark.parametrize("article_available", [True, False])
@pytest.mark.parametrize("withdraw", ["club", "direct", "league"])
def test_pulselive_syndication_preserves_origin_and_honors_withdrawal(
    tmp_path: Path, withdraw: str, article_available: bool
) -> None:
    from datetime import timedelta

    from fpl.ingest.public_news_web import PULSE, WebClub, WebSource

    club = WebClub(
        team_code=3,
        team_name="Arsenal",
        official_name="Arsenal",
        official_hosts=["arsenal.com"],
        preview_slugs=["arsenal"],
    )
    feed = WebSource(
        source_id="pl",
        name="Premier League",
        adapter="pulselive",
        url=f"{PULSE}text/EN/?page=0",
        playlist_url=f"{PULSE}playlist/EN/7",
    )
    row = {
        "title": "Arsenal team news",
        "date": (NOW - timedelta(hours=1)).isoformat(),
        "tags": [{"label": "OptaID_t3"}],
        "description": "<p>Arsenal confirmed Player A remains unavailable with an injury.</p>",
    }
    article_time = NOW - timedelta(hours=2)

    request_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        request_paths.append(request.url.path)
        if request.url.host == "www.arsenal.com":
            assert request.url.path == "/news/fitness"
            assert "Origin" not in request.headers
            if not article_available:
                return httpx.Response(503)
            return httpx.Response(
                200,
                text='<meta property="article:published_time" '
                f'content="{article_time.isoformat()}">'
                "<article><p>Player A picked up a knock in midweek. "
                "Player B has resumed training with the team.</p></article>",
            )
        assert request.headers["Origin"] == "https://www.premierleague.com"
        if request.url.path.endswith("/text/EN/"):
            return httpx.Response(
                200,
                json={
                    "content": [
                        dict(
                            row,
                            id=1,
                            hotlinkUrl="https://www.arsenal.com/news/fitness?utm_source=rss#top",
                        ),
                        dict(row, id=3, hotlinkUrl="https://www.hayters.com/news/team-news"),
                    ]
                },
            )
        if request.url.path.endswith("/playlist/EN/7"):
            return httpx.Response(200, json={"items": [{"id": 2, "type": "TEXT"}]})
        assert request.url.path.endswith("/text/EN/2")
        return httpx.Response(200, json=dict(row, id=2))

    store = NewsStore(tmp_path / "news.sqlite3")
    config = NewsCaptureConfig(
        enabled=True, summarize=False, web_sources=[feed], web_clubs={"ARS": club}
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        states = run_capture(config, store, client=client, env={}, clock=lambda: NOW)
        (club_report,) = store.recent_observations(source_id="official_ars")
        assert ("Player B" in club_report.text) == article_available
        if article_available:
            assert club_report.source_published_at == article_time
        else:
            assert club_report.source_published_at == NOW - timedelta(hours=1)
            assert "Player A remains unavailable" in club_report.text
            league = next(state for state in states if state.source_id == "pl")
            assert league.status == "ok" and "Skipped 1" in league.reason
        request_paths.clear()
        if withdraw == "league":
            changed = config.model_copy(
                update={"web_sources": [feed.model_copy(update={"reuse_approved": False})]}
            )
            withdrawn_id = "pl"
        elif withdraw == "direct":
            direct = WebSource(
                source_id="official_ars",
                name="Arsenal",
                club="ARS",
                adapter="club_html",
                url="https://www.arsenal.com/news",
                reuse_approved=False,
            )
            changed = config.model_copy(update={"web_sources": [feed, direct]})
            withdrawn_id = "official_ars"
        else:
            changed = config.model_copy(
                update={"web_clubs": {"ARS": club.model_copy(update={"reuse_approved": False})}}
            )
            withdrawn_id = "official_ars"
        latest = run_capture(changed, store, client=client, env={}, clock=lambda: NOW)
    revoked = next(s for s in latest if s.source_id == withdrawn_id)
    assert revoked.status == "unapproved" and revoked.reuse_approved is False
    assert revoked.observations == 0
    assert "/news" not in request_paths and "/news/fitness" not in request_paths
    assert bool(request_paths) == (withdraw != "league")
    assert {
        (row.source_id, row.source_name, row.source_url) for row in store.recent_observations()
    } == {
        ("official_ars", "Arsenal", "https://www.arsenal.com/news/fitness"),
        ("pl", "Premier League", "https://www.premierleague.com/en/news/2"),
    }


@pytest.mark.parametrize("usable", [True, False])
def test_partial_web_article_errors_report_actual_coverage(tmp_path: Path, usable: bool) -> None:
    from email.utils import format_datetime

    from fpl.ingest.public_news_web import WebClub, WebSource

    club = WebClub(
        team_code=3,
        team_name="Arsenal",
        official_name="Arsenal",
        official_hosts=["arsenal.com"],
        preview_slugs=["arsenal"],
    )
    beat = WebSource(
        source_id="beat",
        name="Local Beat",
        adapter="rss",
        club="ARS",
        url="https://local-news.com/rss",
    )
    feed = NewsCaptureConfig(
        enabled=True, summarize=False, web_clubs={"ARS": club}, web_sources=[beat]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rss":
            items = "".join(
                f"<item><title>Arsenal injury latest</title><link>https://local-news.com/{slug}</link>"
                f"<pubDate>{format_datetime(NOW)}</pubDate></item>"
                for slug in ("good", "broken")
            )
            return httpx.Response(200, text=f"<rss><channel>{items}</channel></rss>")
        if request.url.path == "/good" and usable:
            return httpx.Response(
                200,
                text="<article><p>Arsenal confirmed Player A remains unavailable "
                "with an injury.</p></article>",
            )
        return httpx.Response(503)

    store = NewsStore(tmp_path / "news.sqlite3")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = run_capture(feed, store, client=client, env={}, clock=lambda: NOW)
    state = next(row for row in result if row.source_id == "beat")
    assert state.observations == int(usable)
    assert state.reuse_approved is True
    assert state.status == ("ok" if usable else "error")
    assert state.source_checked_at == (NOW if usable else None)
    assert f"Skipped {1 if usable else 2} unreadable article(s)." in state.reason
    assert store.last_successes(as_of=NOW).get("beat") == state.source_checked_at


def test_capture_receipt_counts_concurrent_x_requests_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from fpl.jobs.capture_public_news import main

    client_class = httpx.Client
    monkeypatch.setattr(
        "fpl.jobs.capture_public_news.httpx.Client",
        lambda **kwargs: client_class(
            transport=httpx.MockTransport(lambda request: httpx.Response(204)), **kwargs
        ),
    )

    def concurrent_capture(*args: Any, client: httpx.Client, **kwargs: Any) -> list[CaptureStatus]:
        urls = ["https://api.x.com/test", "https://www.premierleague.com/news/test"] * 60
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(client.get, urls))
        return []

    monkeypatch.setattr("fpl.jobs.capture_public_news.run_capture", concurrent_capture)
    settings = tmp_path / "news.yaml"
    settings.write_text("enabled: true", encoding="utf-8")
    receipt = tmp_path / "receipt.json"
    assert (
        main(
            [
                "--config",
                str(settings),
                "--store",
                str(tmp_path / "news.sqlite3"),
                "--output",
                str(receipt),
            ]
        )
        == 0
    )
    assert json.loads(receipt.read_text(encoding="utf-8"))["x_attempts"] == 60
