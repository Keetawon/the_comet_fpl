"""Pure in-memory requests. Synthetic Graph responses are not permission evidence."""

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs

import httpx
import pytest

from comet_social.facebook import FacebookPublisher, MockPublisher, PublishError

IMAGE = b"\x89PNG\r\n\x1a\nsynthetic"
TEXT = "ก่อนเกมนัดนี้ คิดว่าใครจะยิงก่อนครับ?"
TOKEN = "FAKE-demo-only"
PAGE = "12345"
POST = f"{PAGE}_992"
ME = {"id": PAGE, "can_post": True}


class Stub:
    def __init__(self, *responses: object, guard: Callable[[], None] | None = None) -> None:
        self.responses = iter(responses)
        self.requests: list[httpx.Request] = []
        self.api = FacebookPublisher(
            PAGE,
            TOKEN,
            before_write=guard or (lambda: None),
            transport=httpx.MockTransport(self),
            sleep=lambda _: None,
        )

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        assert req.url.host == "graph.facebook.com"
        assert req.url.scheme == "https"
        assert req.url.path.startswith("/v27.0/")
        assert TOKEN not in str(req.url)
        assert TOKEN.encode() not in req.content
        assert req.headers["Authorization"] == f"Bearer {TOKEN}"
        r = next(self.responses)
        if isinstance(r, Exception):
            raise r
        if isinstance(r, httpx.Response):
            return r
        return httpx.Response(200, json=r)


def test_single_photo_takes_two_ids_and_multipart_thai_caption() -> None:
    stub = Stub(ME, {"id": "900", "post_id": POST})
    receipt = stub.api.publish([IMAGE], TEXT, ["ภาพคู่แข่ง"])
    assert receipt["post_id"] == POST
    assert receipt["photo_ids"] == ["900"]
    assert receipt["simulated"] is False
    request = stub.requests[-1]
    assert request.url.path == f"/v27.0/{PAGE}/photos"
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert IMAGE in request.content
    assert TEXT.encode() in request.content
    assert "ภาพคู่แข่ง".encode() in request.content
    assert TOKEN not in repr(receipt)


def test_publish_without_dispatch_guard_is_disabled() -> None:
    stub = Stub(ME)
    stub.api.before_write = None
    with pytest.raises(PublishError, match="writes_disabled"):
        stub.api.publish([IMAGE], TEXT, [TEXT])
    assert all(req.method == "GET" for req in stub.requests)


@pytest.mark.parametrize("account", [{"id": "456"}, {"id": PAGE}, {"id": PAGE, "can_post": 1}])
def test_connection_binding_and_permissions_fail_closed(account: dict[str, object]) -> None:
    stub = Stub(account)
    with pytest.raises(PublishError):
        stub.api.publish([IMAGE], TEXT, [TEXT])
    assert len(stub.requests) == 1
    assert stub.requests[0].method == "GET"


@pytest.mark.parametrize(
    ("status", "code", "message", "retryable"),
    [
        (400, 190, "token_invalid", False),
        (403, 200, "permission_denied", False),
        (429, 4, "rate_limited", True),
        (400, 613, "rate_limited", True),
        (400, 324, "invalid_parameter", False),
    ],
)
def test_explicit_rejections_are_sanitized_and_never_retried_in_adapter(
    status: int, code: int, message: str, retryable: bool
) -> None:
    stub = Stub(ME, httpx.Response(status, json={"error": {"code": code, "message": TOKEN}}))
    with pytest.raises(PublishError, match=message) as error:
        stub.api.publish([IMAGE], TEXT, [TEXT])
    assert len(stub.requests) == 2
    assert error.value.retryable == retryable
    assert not error.value.ambiguous
    assert TOKEN not in str(error.value)


@pytest.mark.parametrize(
    "loss",
    [
        httpx.ReadTimeout(TOKEN),
        httpx.Response(504, json={"error": {"code": 2}}),
        httpx.Response(200, text="<html>gateway</html>"),
        httpx.Response(200, json={}, headers={"facebook-api-version": "v28.0"}),
        httpx.Response(302, headers={"location": "https://example.org"}),
        {"id": "22"},
        {"id": "22", "post_id": "999_1"},
    ],
)
def test_ambiguous_write_holds_without_second_request(loss: object) -> None:
    stub = Stub(ME, loss)
    with pytest.raises(PublishError) as error:
        stub.api.publish([IMAGE], TEXT, [TEXT])
    assert len(stub.requests) == 2
    assert error.value.ambiguous
    assert not error.value.retryable
    assert TOKEN not in str(error.value)


def test_safe_reads_retry_transient_errors_without_following_redirects() -> None:
    stub = Stub(httpx.Response(502), httpx.ConnectTimeout(TOKEN), ME)
    assert stub.api.validate_connection() == {"page_id": PAGE}
    assert len(stub.requests) == 3
    redirect = Stub(httpx.Response(307, headers={"location": "https://example.org"}))
    with pytest.raises(PublishError):
        redirect.api.validate_connection()
    assert len(redirect.requests) == 1


def test_partial_album_keeps_receipt_and_never_posts_to_feed() -> None:
    stub = Stub(ME, {"id": "7"}, httpx.WriteTimeout(TOKEN))
    with pytest.raises(PublishError) as exc:
        stub.api.publish([IMAGE] * 2, TEXT, [TEXT] * 2)
    assert exc.value.receipt == {"photo_ids": ["7"]}
    assert exc.value.ambiguous
    assert not any(r.url.path.endswith("/feed") for r in stub.requests)


def test_album_can_be_stopped_between_staging_and_publishing() -> None:
    checks = iter([True, True, False])

    def dispatch() -> None:
        if not next(checks):
            raise PublishError("paused")

    stub = Stub(ME, {"id": "8"}, {"id": "9"}, guard=dispatch)
    with pytest.raises(PublishError, match="paused") as exc:
        stub.api.publish([IMAGE] * 2, TEXT, [TEXT] * 2)
    assert not exc.value.ambiguous
    assert exc.value.receipt["photo_ids"] == ["8", "9"]
    assert len(stub.requests) == 3


@pytest.mark.parametrize("native", [True, False])
def test_five_fixtures_plus_cover_make_one_ordered_feed_request(native: bool) -> None:
    ids = [str(i) for i in range(1, 7)]
    stub = Stub(ME, *[{"id": p} for p in ids], {"id": POST})
    args = ([IMAGE] * 6, TEXT, [TEXT] * 6)
    if native:
        receipt = stub.api.schedule_post(*args, datetime.now(UTC) + timedelta(hours=2))
    else:
        receipt = stub.api.publish(*args)
    assert receipt["photo_ids"] == ids
    assert receipt["post_id"] == POST
    for req in stub.requests[1:-1]:
        assert b"false" in req.content
        assert (b"temporary" in req.content) == native
    last = stub.requests[-1]
    assert last.url.path.endswith("/feed")
    form = parse_qs(last.content.decode())
    assert form["message"] == [TEXT]
    assert ("scheduled_publish_time" in form) == native
    if native:
        assert form["unpublished_content_type"] == ["SCHEDULED"]
    assert [json.loads(form[f"attached_media[{i}]"][0])["media_fbid"] for i in range(6)] == ids


def test_status_and_followup_bind_page_post_without_persisting_text_or_token() -> None:
    data = {
        "id": POST,
        "from": {"id": PAGE},
        "is_published": True,
        "message": TEXT,
        "permalink_url": f"https://www.facebook.com/story?access_token={TOKEN}",
        "created_time": "2026-12-21T14:00:00+0000",
    }
    stub = Stub(data, data, ME, {"id": "33_44"})
    status = stub.api.get_post_status(POST)
    assert status["published_at"] == "2026-12-21T14:00:00+00:00"
    assert status["caption_sha256"] == hashlib.sha256(TEXT.encode()).hexdigest()
    assert TEXT not in repr(status) and TOKEN not in repr(status)
    assert stub.api.publish_comment(POST, "ติดตามครับ")["comment_id"] == "33_44"
    assert stub.requests[-1].url.path.endswith(f"/{POST}/comments")
    with pytest.raises(PublishError):
        Stub({**data, "from": {"id": "456"}}).api.get_post_status(POST)
    with pytest.raises(PublishError):
        Stub().api.get_post_status(POST + "?access_token=42")


def test_missing_alt_and_invalid_schedule_fail_before_network() -> None:
    stub = Stub()
    with pytest.raises(PublishError):
        stub.api.publish([IMAGE], TEXT, [])
    with pytest.raises(PublishError):
        stub.api.schedule_post([IMAGE], TEXT, [TEXT], datetime.now(UTC))
    assert not stub.requests


def test_no_credentials_needed_for_simulated_recovery() -> None:
    mock = MockPublisher(fail="ambiguous")
    with pytest.raises(PublishError) as exc:
        mock.publish([IMAGE], TEXT, [TEXT])
    assert exc.value.ambiguous
    (post_id,) = mock.posts
    assert mock.get_post_status(post_id)["simulated"] is True
    with pytest.raises(PublishError, match="duplicate"):
        mock.publish([IMAGE], TEXT, [TEXT])
