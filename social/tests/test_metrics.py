"""Synthetic aggregates only. No credentials or live Graph traffic."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from comet_social import metrics
from comet_social.facebook import FacebookPublisher, MockPublisher, PublishError

NOW = datetime(2026, 12, 25, 15, tzinfo=UTC)
STAMP = NOW - timedelta(hours=73)
POST = "123_87"
KEY = "mock_100_fixture"


@pytest.fixture
def db() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    metrics.init_db(connection)
    metrics.init_db(connection)
    return connection


def test_linked_post_captures_available_zero_and_missing_aggregates(
    db: sqlite3.Connection,
) -> None:
    def respond(req: httpx.Request) -> httpx.Response:
        assert req.method == "GET"
        if req.url.path.endswith("/me"):
            return httpx.Response(200, json={"id": "123"})
        if req.url.path.endswith("/insights"):
            name = req.url.params["metric"]
            if name == "post_total_media_view_unique":
                return httpx.Response(400, json={"error": {"code": 100}})
            return httpx.Response(
                200,
                json={
                    "data": [{"name": name, "period": "lifetime", "values": [{"value": 0}]}],
                    "paging": {"next": "https://example.org?access_token=secret"},
                },
            )
        assert req.url.path.endswith("/" + POST)
        assert "limit(0)" in req.url.params["fields"]
        return httpx.Response(
            200,
            json={
                "id": POST,
                "reactions": {"data": [{"name": "SECRET_NAME"}], "summary": {"total_count": 7}},
                "comments": {"data": [{"message": "SECRET_BODY"}]},
                "shares": {"count": False},
            },
        )

    api = FacebookPublisher("123", "test-token", transport=httpx.MockTransport(respond))
    item = metrics.collect(db, api, POST, NOW, published_at=STAMP)
    assert item["missing"] == 3
    report = metrics.report(db)
    assert report["cohorts"][0]["eligible"] == 0
    fields = {s["field"]: s for s in report["captures"][0]["samples"]}
    assert fields["post_media_view"]["value"] == 0
    assert fields["post_total_media_view_unique"]["unavailable"] == "invalid_parameter"
    assert fields["reactions"]["value"] == 7
    assert fields["comments"]["value"] is None
    assert fields["shares"]["value"] is None
    assert "secret" not in json.dumps(report).lower()
    assert "secret" not in "\n".join(db.iterdump()).lower()


def test_aggregate_polls_preserve_age_and_skip_replays(db: sqlite3.Connection) -> None:
    mock = MockPublisher()
    mock.posts[KEY] = {"published": True}
    for hours, status in [
        (2, "not_due"),
        (25, "captured"),
        (26, "already_captured"),
        (73, "captured"),
        (73, "already_captured"),
        (177, "captured"),
    ]:
        receipt = metrics.collect(db, mock, KEY, STAMP + timedelta(hours=hours), published_at=STAMP)
        assert receipt["status"] == status
    report = metrics.report(db)
    assert len(report["captures"]) == 3
    assert [row["poll"] for row in report["cohorts"]] == ["24h", "72h"]
    assert report["cohorts"][1]["median_interactions_per_1000_viewers"] == 12.5
    assert report["cohorts"][1]["simulated"]
    # No reputing a late seven-day sample as comparable.
    assert report["captures"][0]["age_hours"] == 177


@pytest.mark.parametrize("bad", [None, 0])
def test_missing_or_zero_denominator_keeps_rate_unknown(
    db: sqlite3.Connection, bad: int | None
) -> None:
    class NoDenominator(MockPublisher):
        def get_post_insights(self, post_id: str) -> dict[str, Any]:
            result = super().get_post_insights(post_id)
            result["post_total_media_view_unique"] = [{"value": bad}]
            return result

    mock = NoDenominator()
    mock.posts[KEY] = {"published": True}
    metrics.collect(db, mock, KEY, NOW, published_at=STAMP)
    report = metrics.report(db)
    assert report["cohorts"][0]["median_interactions_per_1000_viewers"] is None


def test_duplicate_metrics_roll_back_entire_capture(db: sqlite3.Connection) -> None:
    class Duplicate(MockPublisher):
        def get_post_insights(self, post_id: str) -> dict[str, Any]:
            return {"views": [{"value": 3}, {"value": 4}]}

    with pytest.raises(sqlite3.IntegrityError):
        metrics.collect(db, Duplicate(), KEY, NOW)
    assert not metrics.report(db)["captures"]
    assert db.execute("SELECT COUNT(*) FROM social_captures").fetchone()[0] == 0


def test_page_insights_are_dated_separately_and_polled_daily(db: sqlite3.Connection) -> None:
    def respond(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/me"):
            return httpx.Response(200, json={"id": "123"})
        assert req.url.path.endswith("/123/insights")
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "name": req.url.params["metric"],
                        "period": "day",
                        "values": [{"value": 15, "end_time": "2026-12-24T00:00:00-0800"}],
                    }
                ]
            },
        )

    api = FacebookPublisher("123", "test-token", transport=httpx.MockTransport(respond))
    assert metrics.collect(db, api, None, NOW)["status"] == "captured"
    assert metrics.collect(db, api, None, NOW)["status"] == "already_captured"
    report = metrics.report(db)
    assert not report["cohorts"]
    assert report["captures"][0]["samples"][0]["end_time"] == "2026-12-24T08:00:00+00:00"


def test_permission_loss_is_visible_and_does_not_consume_poll(db: sqlite3.Connection) -> None:
    def denied(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"code": 190}})

    api = FacebookPublisher("123", "test-token", transport=httpx.MockTransport(denied))
    with pytest.raises(PublishError, match="token_invalid"):
        metrics.collect(db, api, POST, NOW)
    assert not metrics.report(db)["captures"]


def test_naive_poll_fails_before_transport(db: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="timezone"):
        metrics.collect(db, MockPublisher(), KEY, NOW.replace(tzinfo=None))
