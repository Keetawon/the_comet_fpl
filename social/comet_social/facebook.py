"""Single-Page Graph client. No queue, approval, or database policy belongs here.

Only a worker with an explicit dispatch guard may write. Every write is attempted
at most once. A receipt records acceptance. Insights may arrive later.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

VERSION = "v27.0"
MAX_PHOTOS = 10  # local operational bound, not a claim about the platform maximum
_NUMERIC = re.compile(r"[1-9][0-9]{0,39}")
_LIMITS = {4, 17, 32, 613, 80001, 80005}
_MAX_BODY = 1_000_000
_PNG = b"\x89PNG\r\n\x1a\n"
_POST_METRICS = ("post_media_view", "post_total_media_view_unique")
_PAGE_METRICS = ("page_media_view", "page_total_media_view_unique")


class PublishError(RuntimeError):
    """Safe to persist. Never include request URLs, provider messages or secrets."""

    def __init__(
        self,
        reason: str,
        *,
        ambiguous: bool = False,
        retryable: bool = False,
        receipt: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(reason)
        self.ambiguous = ambiguous
        self.retryable = retryable and not ambiguous
        self.receipt = receipt or {}


class Publisher(Protocol):
    page_id: str
    version: str
    simulated: bool

    def validate_connection(self) -> dict[str, Any]: ...
    def validate_permissions(self) -> dict[str, Any]: ...
    def publish(
        self, images: list[bytes], caption: str, alt_texts: list[str]
    ) -> dict[str, Any]: ...
    def get_post_status(self, post_id: str) -> dict[str, Any]: ...
    def get_post_insights(self, post_id: str) -> dict[str, Any]: ...
    def get_page_insights(self) -> dict[str, Any]: ...


def _utc(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            raise PublishError("invalid_timestamp") from None
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise PublishError("invalid_timestamp")
    return value.astimezone(UTC)


def _validate_content(images: list[bytes], caption: str, alt_texts: list[str]) -> None:
    if not 1 <= len(images) <= MAX_PHOTOS or len(images) != len(alt_texts):
        raise PublishError("invalid_album_size")
    if any(not i.startswith(_PNG) or len(i) > 10_000_000 for i in images):
        raise PublishError("invalid_photo")
    if any(not text.strip() or "\x00" in text for text in [caption, *alt_texts]):
        raise PublishError("invalid_copy")


def _post_id(page_id: str, value: Any, *, write: bool = False) -> str:
    if (
        not isinstance(value, str)
        or not value.startswith(page_id + "_")
        or not _NUMERIC.fullmatch(value[len(page_id) + 1 :])
    ):
        raise PublishError("unverified_post_id", ambiguous=write)
    return value


def _count(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value < 2**63 else None


def _category(status: int, code: Any, *, write: bool) -> PublishError:
    # A 5xx or an unknown write failure may hide success even with a JSON body.
    if status >= 500 or status == 408:
        return PublishError("graph_outage", ambiguous=write, retryable=not write)
    if status == 401 or code in (102, 190):
        return PublishError("token_invalid")
    if status == 403 or code in (10, 200, 283, 368):
        return PublishError("permission_denied")
    if code in _LIMITS or status == 429:
        return PublishError("rate_limited", retryable=True)
    if code in (100, 324, 3001):
        return PublishError("invalid_parameter")
    return PublishError("graph_rejected", ambiguous=write)


class FacebookPublisher:
    simulated = False

    def __init__(
        self,
        page_id: str,
        token: str,
        version: str = VERSION,
        *,
        before_write: Callable[[], None] | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if (
            not isinstance(page_id, str)
            or not _NUMERIC.fullmatch(page_id)
            or version != VERSION
            or not isinstance(token, str)
            or not re.fullmatch(r"[!-~]{1,8192}", token)
        ):
            raise PublishError("invalid_facebook_configuration")
        self.page_id = page_id
        self.version = version
        self.before_write = before_write
        self._token = token
        self._transport = transport
        self._sleep = sleep

    def _request(
        self, path: str, fields: dict[str, str], *, write: bool = False, image: bytes | None = None
    ) -> dict[str, Any]:
        url = f"https://graph.facebook.com/{self.version}/{path}"
        if write and self.before_write is None:
            raise PublishError("writes_disabled")
        with httpx.Client(
            headers={"Authorization": f"Bearer {self._token}"},
            transport=self._transport,
            trust_env=False,
            timeout=httpx.Timeout(20, connect=5),
            follow_redirects=False,
        ) as client:
            for attempt in range(3):
                if write and self.before_write is not None:
                    self.before_write()
                try:
                    with client.stream(
                        "POST" if write else "GET",
                        url,
                        params=None if write else fields,
                        data=fields if write else None,
                        files={"source": ("matchday.png", image, "image/png")} if image else None,
                    ) as response:
                        if response.headers.get("facebook-api-version", VERSION) != self.version:
                            raise PublishError("api_version_mismatch", ambiguous=write)
                        body = bytearray()
                        for block in response.iter_bytes(chunk_size=65536):
                            body.extend(block)
                            if len(body) > _MAX_BODY:
                                raise PublishError("oversized_response", ambiguous=write)
                        try:
                            data = json.loads(body)
                        except (ValueError, RecursionError):
                            data = None
                        if (
                            response.status_code == 200
                            and isinstance(data, dict)
                            and "error" not in data
                        ):
                            return data
                        detail = data.get("error") if isinstance(data, dict) else None
                        code = detail.get("code") if isinstance(detail, dict) else None
                        error = _category(
                            response.status_code, code if type(code) is int else None, write=write
                        )
                except httpx.HTTPError:
                    error = PublishError("transport_error", ambiguous=write, retryable=not write)
                # Never replay a write here. Let the scheduler defer throttled reads.
                if write or not error.retryable or attempt == 2 or str(error) == "rate_limited":
                    raise error from None
                self._sleep(2**attempt + random.random())
        raise AssertionError("unreachable")

    def validate_connection(self) -> dict[str, Any]:
        account = self._request("me", {"fields": "id"})
        if account.get("id") != self.page_id:
            raise PublishError("wrong_page")
        return {"page_id": self.page_id}

    def validate_permissions(self) -> dict[str, Any]:
        # A Page token's /me node is a Page. /me/permissions is a User edge.
        account = self._request("me", {"fields": "id,can_post"})
        if account.get("id") != self.page_id:
            raise PublishError("wrong_page")
        if account.get("can_post") is not True:
            raise PublishError("permission_denied")
        return {"page_id": self.page_id, "can_post": True}

    def _photo(
        self, image: bytes, alt: str, *, caption: str | None = None, temporary: bool = False
    ) -> dict[str, Any]:
        form = {"alt_text_custom": alt, "published": "false" if caption is None else "true"}
        if temporary:
            form["temporary"] = "true"
        if caption is not None:
            form["caption"] = caption
        payload = self._request(f"{self.page_id}/photos", form, write=True, image=image)
        photo_id = payload.get("id")
        if not isinstance(photo_id, str) or not _NUMERIC.fullmatch(photo_id):
            raise PublishError("unverified_photo_id", ambiguous=True)
        return payload

    def upload_photo(self, image: bytes, alt_text: str) -> str:
        """Stage a single unpublished photo. Never upload partial public albums."""
        _validate_content([image], "staging", [alt_text])
        self.validate_permissions()
        return str(self._photo(image, alt_text)["id"])

    def _receipt(self, raw_id: Any, photo_ids: list[str]) -> dict[str, Any]:
        post_id = _post_id(self.page_id, raw_id, write=True)
        return {
            "page_id": self.page_id,
            "post_id": post_id,
            "photo_ids": photo_ids,
            "url": f"https://www.facebook.com/{self.page_id}/posts/{post_id.split('_')[1]}",
            "simulated": False,
        }

    def publish_single_photo(self, image: bytes, caption: str, alt_text: str) -> dict[str, Any]:
        _validate_content([image], caption, [alt_text])
        self.validate_permissions()
        data = self._photo(image, alt_text, caption=caption)
        try:
            return self._receipt(data.get("post_id"), [data["id"]])
        except PublishError as exc:
            exc.receipt = {"photo_ids": [data["id"]]}
            raise

    def _feed(
        self, images: list[bytes], caption: str, alt_texts: list[str], scheduled: int | None
    ) -> dict[str, Any]:
        _validate_content(images, caption, alt_texts)
        self.validate_permissions()
        ids: list[str] = []
        data = {"message": caption}
        if scheduled is not None:
            data.update(
                published="false",
                scheduled_publish_time=str(scheduled),
                unpublished_content_type="SCHEDULED",
            )
        try:
            for index, (image, alt) in enumerate(zip(images, alt_texts, strict=True)):
                media = self._photo(image, alt, temporary=scheduled is not None)
                if media["id"] in ids or media.get("post_id"):
                    raise PublishError("unexpected_staging_result", ambiguous=True)
                ids.append(media["id"])
                data[f"attached_media[{index}]"] = json.dumps({"media_fbid": media["id"]})
            result = self._request(f"{self.page_id}/feed", data, write=True)
            return self._receipt(result.get("id"), ids)
        except PublishError as exc:
            exc.receipt = {"photo_ids": ids}
            raise

    def publish_multi_photo(
        self, images: list[bytes], caption: str, alt_texts: list[str]
    ) -> dict[str, Any]:
        if len(images) < 2:
            raise PublishError("invalid_album_size")
        return self._feed(images, caption, alt_texts, None)

    def publish(self, images: list[bytes], caption: str, alt_texts: list[str]) -> dict[str, Any]:
        _validate_content(images, caption, alt_texts)
        if len(images) == 1:
            return self.publish_single_photo(images[0], caption, alt_texts[0])
        return self.publish_multi_photo(images, caption, alt_texts)

    def schedule_post(
        self, images: list[bytes], caption: str, alt_texts: list[str], when: datetime
    ) -> dict[str, Any]:
        """Explicit native scheduling. Matchday waits for dispatch-time checks instead."""
        scheduled = int(_utc(when).timestamp())
        if not 600 <= scheduled - time.time() <= 30 * 86400:
            raise PublishError("invalid_schedule_window")
        return {**self._feed(images, caption, alt_texts, scheduled), "scheduled_at": scheduled}

    def publish_comment(self, post_id: str, message: str) -> dict[str, str]:
        if not message.strip() or not self.get_post_status(post_id)["published"]:
            raise PublishError("invalid_comment")
        self.validate_connection()
        data = self._request(f"{post_id}/comments", {"message": message}, write=True)
        value = data.get("id")
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{1,40}(?:_[0-9]{1,40}){0,2}", value
        ):
            raise PublishError("unverified_comment_id", ambiguous=True)
        return {"post_id": post_id, "comment_id": value}

    def get_post_status(self, post_id: str) -> dict[str, Any]:
        _post_id(self.page_id, post_id)
        data = self._request(
            post_id, {"fields": "id,from,is_published,permalink_url,created_time,message"}
        )
        owner = data.get("from")
        if (
            data.get("id") != post_id
            or not isinstance(owner, dict)
            or owner.get("id") != self.page_id
            or type(data.get("is_published")) is not bool
        ):
            raise PublishError("unverified_post")
        url = data.get("permalink_url")
        if not isinstance(url, str) or not re.fullmatch(
            r"https://(?:www\.)?facebook\.com/[\w./-]+", url
        ):
            url = None
        caption = data.get("message")
        return {
            "page_id": self.page_id,
            "post_id": post_id,
            "published": data["is_published"],
            "published_at": _utc(data.get("created_time")).isoformat()
            if data["is_published"]
            else None,
            "url": url,
            "caption_sha256": hashlib.sha256(caption.encode()).hexdigest()
            if isinstance(caption, str)
            else None,
        }

    def _insight(self, target: str, name: str, period: str) -> list[dict[str, Any]]:
        """One explicit metric per request. Ignore provider paging URLs and personal data."""
        data = self._request(f"{target}/insights", {"metric": name, "period": period})
        rows = data.get("data")
        if rows == []:
            return []
        if (
            not isinstance(rows, list)
            or len(rows) != 1
            or not isinstance(rows[0], dict)
            or rows[0].get("name") != name
            or rows[0].get("period") != period
            or not isinstance(rows[0].get("values"), list)
        ):
            raise PublishError("invalid_metric")
        values = rows[0]["values"]
        if period == "lifetime" and len(values) > 1:
            raise PublishError("invalid_metric")
        result = []
        seen = set()
        for item in values:
            if not isinstance(item, dict):
                raise PublishError("invalid_metric")
            end = item.get("end_time")
            if period == "day" or end is not None:
                end = _utc(end).isoformat()
            if end in seen:
                raise PublishError("invalid_metric")
            seen.add(end)
            result.append({"value": _count(item.get("value")), "end_time": end})
        return result

    def _samples(self, target: str, page: bool) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for name in _PAGE_METRICS if page else _POST_METRICS:
            try:
                result[name] = self._insight(target, name, "day" if page else "lifetime")
            except PublishError as exc:
                if exc.retryable or str(exc) == "token_invalid":
                    raise
                result[name] = {"error": str(exc)}
        if not page:
            try:
                data = self._request(
                    target,
                    {
                        "fields": (
                            "id,reactions.limit(0).summary(total_count),"
                            "comments.filter(stream).limit(0).summary(total_count),shares"
                        )
                    },
                )
                if data.get("id") != target:
                    raise PublishError("unverified_post")
                for key in ("reactions", "comments", "shares"):
                    raw = data.get(key)
                    raw = raw if isinstance(raw, dict) else {}
                    node = raw if key == "shares" else raw.get("summary")
                    value = (
                        node.get("count" if key == "shares" else "total_count")
                        if isinstance(node, dict)
                        else None
                    )
                    result[key] = [{"value": _count(value), "end_time": None}]
            except PublishError as exc:
                if exc.retryable or str(exc) == "token_invalid":
                    raise
                for key in ("reactions", "comments", "shares"):
                    result[key] = {"error": str(exc)}
        return result

    def get_post_insights(self, post_id: str) -> dict[str, Any]:
        _post_id(self.page_id, post_id)
        self.validate_connection()
        return self._samples(post_id, False)

    def get_page_insights(self) -> dict[str, Any]:
        self.validate_connection()
        return self._samples(self.page_id, True)


class MockPublisher:
    """Network-free. An ambiguous fixture records success but loses the response."""

    simulated = True
    version = "mock"

    def __init__(
        self,
        page_id: str = "100",
        fail: str | None = None,
        *,
        before_write: Callable[[], None] | None = None,
    ) -> None:
        self.page_id = page_id
        self.fail = fail
        self.before_write = before_write
        self.posts: dict[str, dict[str, Any]] = {}

    def validate_connection(self) -> dict[str, Any]:
        return {"page_id": self.page_id, "simulated": True}

    def validate_permissions(self) -> dict[str, Any]:
        if self.fail == "permission":
            self.fail = None
            raise PublishError("permission_denied")
        return {**self.validate_connection(), "can_post": True}

    def upload_photo(self, image: bytes, alt_text: str) -> str:
        _validate_content([image], "staging", [alt_text])
        self.validate_permissions()
        return f"mock_photo_{hashlib.sha256(image).hexdigest()[:16]}"

    def publish_single_photo(self, image: bytes, caption: str, alt_text: str) -> dict[str, Any]:
        return self.publish([image], caption, [alt_text])

    def publish_multi_photo(
        self, images: list[bytes], caption: str, alt_texts: list[str]
    ) -> dict[str, Any]:
        if len(images) < 2:
            raise PublishError("invalid_album_size")
        return self.publish(images, caption, alt_texts)

    def schedule_post(
        self, images: list[bytes], caption: str, alt_texts: list[str], when: datetime
    ) -> dict[str, Any]:
        scheduled = int(_utc(when).timestamp())
        if not 600 <= scheduled - time.time() <= 30 * 86400:
            raise PublishError("invalid_schedule_window")
        receipt = self.publish(images, caption, alt_texts)
        self.posts[receipt["post_id"]].update(published=False, published_at=None)
        return {**receipt, "scheduled_at": scheduled}

    def publish_comment(self, post_id: str, message: str) -> dict[str, str]:
        if not message.strip() or not self.get_post_status(post_id)["published"]:
            raise PublishError("invalid_comment")
        return {
            "post_id": post_id,
            "comment_id": f"mock_{hashlib.sha256(message.encode()).hexdigest()[:16]}",
        }

    def publish(self, images: list[bytes], caption: str, alt_texts: list[str]) -> dict[str, Any]:
        _validate_content(images, caption, alt_texts)
        self.validate_permissions()
        if self.before_write:
            self.before_write()
        failure, self.fail = self.fail, None
        if failure == "retryable":
            raise PublishError("rate_limited", retryable=True)
        if failure not in (None, "ambiguous"):
            raise PublishError("mock_rejection")
        digest = hashlib.sha256(caption.encode())
        for image in images:
            digest.update(image)
        post_id = f"mock_{self.page_id}_{digest.hexdigest()[:16]}"
        if post_id in self.posts:
            raise PublishError("duplicate_mock_post")
        receipt = {
            "page_id": self.page_id,
            "post_id": post_id,
            "simulated": True,
            "photo_ids": [f"{post_id}_{i}" for i in range(len(images))],
            "url": None,
        }
        self.posts[post_id] = {
            **receipt,
            "published": True,
            "published_at": datetime.now(UTC).isoformat(),
            "caption_sha256": hashlib.sha256(caption.encode()).hexdigest(),
        }
        if failure == "ambiguous":
            raise PublishError("transport_error", ambiguous=True)
        return receipt

    def get_post_status(self, post_id: str) -> dict[str, Any]:
        if post_id not in self.posts:
            raise PublishError("unverified_post")
        return self.posts[post_id].copy()

    def get_post_insights(self, post_id: str) -> dict[str, Any]:
        self.get_post_status(post_id)
        return {
            key: [{"value": count, "end_time": None}]
            for key, count in zip(
                (*_POST_METRICS, "reactions", "comments", "shares"),
                (3200, 2000, 18, 5, 2),
                strict=True,
            )
        }

    def get_page_insights(self) -> dict[str, Any]:
        return {key: [] for key in _PAGE_METRICS}
