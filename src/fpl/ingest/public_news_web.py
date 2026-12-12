"""Bounded public team-news collection. Extracted evidence stays in the private store."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any, Literal
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree

import httpx
from pydantic import Field, model_validator

from fpl.storage.public_news import ExactModel, SourceObservation, canonical

MAX_RESPONSE_BYTES = 1_000_000
MAX_ARTICLES_PER_SOURCE = 12
MAX_TEXT = 12_000
TEASER_CHARS = 450
PULSE = "https://footballapi.pulselive.com/content/PremierLeague/"
SPORTS_MOLE_HOST = "sportsmole.co.uk"
EXCLUDED = {
    "hayters.com",
    "bournemouthecho.co.uk",
    "premierinjuries.com",
    "theguardian.com",
    "fantasyfootballscout.co.uk",
    "x.com",
    "twitter.com",
}
SIGNAL = re.compile(
    r"\b(team news|press conference|presser|every word|injur(?:y|ies|ed)|fitness|"
    r"squad update|ruled out|doubt\w*|illness|suspend\w*|fit|assessed|pre[- ]|ahead of)\b",
    re.I,
)
STRONG_SIGNAL = re.compile(
    r"\b(injur(?:y|ies|ed)|fitness|suspens\w*|suspend\w*|doubt\w*|assess\w*|illness|"
    r"unavailable|sidelined|banned|ruled out|miss(?:es|ing|ed| out)?|fit(?: again| to)?|"
    r"available|back in training|picked up a knock|return(?:s|ed|ing)? (?:to|from)|absen\w*)\b",
    re.I,
)
NOISE = re.compile(
    r"\b(u18|u21|under[ -](?:18|21)|wsl|women|ladies|tickets?|hospitality|quiz|kits?|shirts?|"
    r"lionesses|loan watch|supporters groups|academy|goal ruled out|disallowed goal)\b",
    re.I,
)
FIRST_TEAM = re.compile(r"\b(?:premier league|men(?:'s)? first team|epl first team)\b", re.I)
WEAK_HEADLINE = re.compile(r"\b(?:ahead of|pre[- ]|press conference)\b", re.I)
STRONG_HEADLINE = re.compile(
    r"\b(team news|injur(?:y|ies|ed)|fitness|squad update|ruled out|doubt\w*|illness|"
    r"suspend\w*|assess\w*|fit|miss(?:es|ing|ed)? training|sidelined)\b",
    re.I,
)
PREVIEW = re.compile(r"^/football/.+/preview/([^/]+)-prediction-team-news-lineups_(\d+)\.html$")
ARTICLE = re.compile(r"/(?:news|article[s]?|sport/football)/[^/]", re.I)


class WebClub(ExactModel):
    team_code: int = Field(gt=0)
    team_name: str = Field(min_length=1, max_length=100)
    official_name: str = Field(min_length=1, max_length=100)
    official_hosts: list[str] = Field(min_length=1)
    preview_slugs: list[str] = Field(min_length=1)
    reuse_approved: bool = True


class WebSource(ExactModel):
    source_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,90}$")
    name: str = Field(min_length=1, max_length=100)
    adapter: Literal["pulselive", "club_html", "rss", "sportsmole_preview"]
    tier: Literal["primary", "fallback"] = "primary"
    url: str
    club: str | None = None
    playlist_url: str | None = None
    reuse_approved: bool = True

    @model_validator(mode="after")
    def layout(self) -> WebSource:
        if (self.adapter in {"club_html", "rss"}) != (self.club is not None):
            raise ValueError("club HTML and RSS require a configured club")
        if (self.adapter == "sportsmole_preview") != (self.tier == "fallback"):
            raise ValueError("preview source must use fallback tier")
        if self.playlist_url and self.adapter != "pulselive":
            raise ValueError("playlist applies only to PulseLive")
        urls = [self.url, self.playlist_url] if self.playlist_url else [self.url]
        for url in urls:
            canonical_url(url)
            if self.adapter == "pulselive" and not url.startswith(PULSE):
                raise ValueError("PulseLive source must use the official league feed")
            if self.tier == "fallback" and host(url) != SPORTS_MOLE_HOST:
                raise ValueError("preview source must use Sports Mole")
        return self


class WebError(ValueError):
    """Safe fixed diagnostic for a failed public read or changed source format."""


def host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def canonical_url(url: str) -> str:
    parts = urlsplit(url)
    hostname = parts.hostname or ""
    if (
        parts.scheme != "https"
        or parts.username is not None
        or parts.password is not None
        or parts.port not in (None, 443)
        or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", hostname)
        or hostname.split(".")[-1]
        in {"local", "internal", "localhost", "test", "invalid", "example"}
        or any(hostname == domain or hostname.endswith("." + domain) for domain in EXCLUDED)
        or "\\" in url
        or any(ord(c) < 33 for c in url)
        or len(url) > 2000
    ):
        raise WebError("invalid public HTTPS source URL")
    return parts._replace(netloc=hostname, query="", fragment="").geturl()


def _fetch(client: httpx.Client, url: str, *, hosts: set[str]) -> tuple[str, str]:
    deadline = time.monotonic() + 12
    headers = {"User-Agent": "TheCometFPL-News/1.0 (public football news; thecometfpl.com)"}
    for _ in range(4):
        canonical_url(url)
        if host(url) not in hosts:
            raise WebError("unexpected publisher host")
        if url.startswith(PULSE):
            headers["Origin"] = "https://www.premierleague.com"
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WebError("web response exceeded deadline")
        with client.stream(
            "GET", url, headers=headers, timeout=min(5.0, remaining), follow_redirects=False
        ) as response:
            if response.is_redirect and response.has_redirect_location:
                url = str(response.url.join(response.headers["location"]))
                continue
            if not response.is_success:
                raise WebError(f"HTTP {response.status_code}")
            raw = bytearray()
            for chunk in response.iter_bytes(chunk_size=16384):
                raw.extend(chunk)
                if len(raw) > MAX_RESPONSE_BYTES or time.monotonic() >= deadline:
                    raise WebError("web response exceeded size or deadline")
            return canonical_url(url), bytes(raw).decode(
                response.encoding or "utf-8", errors="replace"
            )
    raise WebError("too many publisher redirects")


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or len(value) > 100:
        return None
    try:
        try:
            stamp = datetime.fromisoformat(value.strip())
        except ValueError:
            stamp = parsedate_to_datetime(value)
        return stamp.astimezone(UTC) if stamp.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _qualifies(title: str, url: str) -> bool:
    subject = f"{title} {unquote(urlsplit(url).path)}".replace("-", " ")
    return bool(SIGNAL.search(subject) and (not NOISE.search(subject) or FIRST_TEAM.search(title)))


def _space(text: str) -> str:
    return " ".join(text.split())


_SKIP = {"script", "style", "nav", "footer", "aside", "noscript", "template"}
_BLOCKS = {"title", "p", "h1", "h2", "h3", "h4", "li", "blockquote", "a"}


class _Page(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__(convert_charrefs=True)
        self.metadata: dict[str, str] = {}
        self.links: list[tuple[str, str]] = []
        self.blocks: list[tuple[str, str, bool]] = []
        self.structured: list[dict[str, Any]] = []
        self.plain: list[str] = []
        self._stack: list[tuple[str, list[str]]] = []
        self._scope: list[str] = []
        self._link: str | None = None
        self._skip: list[str] = []
        self._ld: list[str] | None = None
        self.canonical: str | None = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = dict(attrs)
        if tag in _SKIP:
            if not self._skip and tag == "script" and data.get("type") == "application/ld+json":
                self._ld = []
            self._skip.append(tag)
            return
        if self._skip:
            return
        if tag in {"main", "article"}:
            self._scope.append(tag)
        if tag in _BLOCKS:
            self._stack.append((tag, []))
        if tag == "a":
            self._link = data.get("href")
        elif tag == "meta":
            key, value = data.get("property") or data.get("name"), data.get("content")
            if key and value:
                self.metadata.setdefault(key.lower(), value)
        elif tag == "link" and data.get("rel") == "canonical":
            self.canonical = data.get("href")
        elif tag == "time" and data.get("itemprop") == "datePublished" and data.get("datetime"):
            self.metadata.setdefault("time", data["datetime"] or "")

    def handle_data(self, data: str) -> None:
        if self._skip:
            if self._ld is not None:
                self._ld.append(data)
            return
        self.plain.append(data)
        for _, parts in self._stack:
            parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._skip:
            if tag == self._skip[-1]:
                self._skip.pop()
                if not self._skip and self._ld is not None:
                    with suppress(ValueError, RecursionError):
                        self.structured.extend(_schema_nodes(json.loads("".join(self._ld))))
                    self._ld = None
            return
        if self._stack and tag == self._stack[-1][0]:
            _, parts = self._stack.pop()
            value = _space("".join(parts))
            if tag == "a":
                if self._link:
                    self.links.append((self._link, value))
                self._link = None
            elif value:
                self.blocks.append((tag, value, "article" in self._scope or "main" in self._scope))
        if self._scope and tag == self._scope[-1]:
            self._scope.pop()


def _schema_nodes(value: object) -> Iterator[dict[str, Any]]:
    if isinstance(value, list):
        for row in value:
            if isinstance(row, dict):
                yield row
    elif isinstance(value, dict):
        yield value
        if isinstance(graph := value.get("@graph"), list):
            yield from _schema_nodes(graph)


def _plain(value: object) -> str:
    return _space(" ".join(_Page(value).plain))[:MAX_TEXT] if isinstance(value, str) else ""


def _published(page: _Page) -> datetime | None:
    # dateModified describes an edit and cannot substitute for publication time.
    for node in page.structured:
        if (stamp := _timestamp(node.get("datePublished"))) is not None:
            return stamp
    for name in ("article:published_time", "datepublished", "pubdate", "time"):
        if (stamp := _timestamp(page.metadata.get(name))) is not None:
            return stamp
    return None


def _article(client: httpx.Client, url: str, *, hosts: set[str]) -> tuple[str, _Page]:
    final, html = _fetch(client, url, hosts=hosts)
    page = _Page(html)
    if page.canonical:
        link = canonical_url(urljoin(final, page.canonical))
        if host(link) in hosts and urlsplit(link).path not in {"", "/", "/news", "/en/news"}:
            final = link
    if host(final) == "manutd.com" and not any(
        tag == "p" and scoped for tag, _, scoped in page.blocks
    ):
        # The club embeds its structured article body in a Next.js flight record.
        # Decode JSON data only; scripts never execute and unrelated payloads are ignored.
        page.blocks.extend(("p", line, True) for line in _united_body(html))
    return final, page


def _article_text(page: _Page) -> str:
    for node in page.structured:
        if node.get("articleBody") and (text := _plain(node["articleBody"])):
            return text
    body = [value for tag, value, scoped in page.blocks if scoped and tag == "p"]
    if not body and page.structured:
        body = [value for tag, value, _ in page.blocks if tag == "p"]
    return "\n".join(body)[:MAX_TEXT]


def _united_body(html: str) -> Iterator[str]:
    pattern = r'<script[^>]*>self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)</script>'
    for match in re.finditer(pattern, html):
        for line in json.loads(match[1]).splitlines():
            _, _, payload = line.partition(":")
            if '"bodyCopy"' in payload:
                try:
                    for node in _objects(json.loads(payload)):
                        rich_text = node.get("bodyCopy")
                        if not isinstance(rich_text, dict) or not isinstance(
                            rich_text.get("json"), dict
                        ):
                            continue
                        for paragraph in rich_text["json"].get("content", []):
                            if (
                                isinstance(paragraph, dict)
                                and paragraph.get("nodeType") == "paragraph"
                            ):
                                fragments = [
                                    part["value"]
                                    for part in _objects(paragraph.get("content"))
                                    if part.get("nodeType") == "text"
                                    and isinstance(part.get("value"), str)
                                ]
                                if text := _space("".join(fragments)):
                                    yield text
                except (ValueError, RecursionError):
                    continue


def _objects(value: object) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _objects(item)
    elif isinstance(value, list):
        for item in value:
            yield from _objects(item)


@dataclass(frozen=True)
class Candidate:
    url: str
    title: str
    club: str
    published: datetime | None = None
    text: str = ""
    publisher_id: str = ""
    publisher_name: str = ""


def _rss(raw: str, source: WebSource, club: str) -> list[Candidate]:
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", raw, re.I):
        raise WebError("unsupported RSS declarations")
    root = ElementTree.fromstring(raw)
    if root.tag != "rss" or root.find("channel") is None:
        raise WebError("expected XML RSS channel")
    candidates = []
    for row in root.findall("./channel/item"):
        url = row.findtext("link") or ""
        title = _plain(row.findtext("title"))
        stamp = _timestamp(row.findtext("pubDate"))
        if stamp and _qualifies(title, url) and host(url) == host(source.url):
            candidates.append(Candidate(url, title, club, stamp))
    return candidates


def _pulse_items(raw: str, key: str) -> list[dict[str, Any]]:
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get(key), list):
        raise WebError("unexpected PulseLive response")
    return [row for row in data[key] if isinstance(row, dict)]


def _pulse_candidates(
    rows: list[dict[str, Any]], source: WebSource, clubs: dict[str, WebClub]
) -> list[Candidate]:
    candidates = []
    for row in rows:
        title, item_id = _plain(row.get("title")), row.get("id")
        if type(item_id) is not int:
            continue
        stamp = _timestamp(row.get("date"))
        tags = row.get("tags")
        if not isinstance(tags, list):
            continue
        codes = {
            tag["label"][8:]
            for tag in tags
            if isinstance(tag, dict)
            and isinstance(tag.get("label"), str)
            and re.fullmatch(r"OptaID_t\d+", tag["label"])
        }
        url = row.get("hotlinkUrl") or f"https://www.premierleague.com/en/news/{item_id}"
        if not isinstance(url, str) or not stamp:
            continue
        matched = [
            (club, team)
            for club, team in clubs.items()
            if str(team.team_code) in codes
            and (not row.get("hotlinkUrl") or host(url) in team.official_hosts)
        ]
        if len(matched) != 1:
            continue
        club, team = matched[0]
        text = _plain(row.get("body") or row.get("description"))
        if not _qualifies(title, url):
            continue
        if row.get("hotlinkUrl"):
            if not team.reuse_approved:
                continue
            if not ARTICLE.search(urlsplit(url).path) and host(url) != "link.chelseafc.com":
                continue
            candidates.append(
                Candidate(
                    url,
                    title,
                    club,
                    stamp,
                    text,
                    f"official_{club.lower()}",
                    team.official_name,
                )
            )
        else:
            candidates.append(
                Candidate(url, title, club, stamp, text, source.source_id, source.name)
            )
    return candidates


@dataclass
class WebRead:
    candidates: list[Candidate] = field(default_factory=list)
    skipped_articles: int = 0
    error: str | None = None

    @property
    def issue(self) -> str | None:
        if not self.skipped_articles:
            return self.error
        skipped = f"Skipped {self.skipped_articles} unreadable article(s)."
        return f"{self.error}. {skipped}" if self.error else skipped


def _pulse(
    client: httpx.Client, source: WebSource, clubs: dict[str, WebClub], report: WebRead
) -> Iterator[list[Candidate]]:
    hosts = {host(PULSE)}
    _, raw = _fetch(client, source.url, hosts=hosts)
    yield _pulse_candidates(_pulse_items(raw, "content"), source, clubs)
    if source.playlist_url:
        _, raw = _fetch(client, source.playlist_url, hosts=hosts)
        candidates = []
        for item in _pulse_items(raw, "items")[:MAX_ARTICLES_PER_SOURCE]:
            item_id = item.get("id")
            if str(item.get("type", "")).lower() != "text" or type(item_id) is not int:
                continue
            try:
                _, detail = _fetch(client, f"{PULSE}text/EN/{item_id}", hosts=hosts)
                row = json.loads(detail)
                if not isinstance(row, dict):
                    raise WebError("unexpected PulseLive article")
                candidates.extend(_pulse_candidates([row], source, clubs))
            except (ValueError, httpx.HTTPError):
                report.skipped_articles += 1
        yield candidates


def _club_candidates(raw: str, source: WebSource, club: str) -> list[Candidate]:
    result = []
    for href, title in _Page(raw).links:
        url = urljoin(source.url, href)
        if (
            host(url) == host(source.url)
            and ARTICLE.search(urlsplit(url).path)
            and _qualifies(title, url)
        ):
            result.append(Candidate(url, title, club))
    return result


def _preview_parts(page: _Page, away: WebClub) -> tuple[str, str] | None:
    selection: list[str] = []
    started = False
    for tag, value, _ in page.blocks:
        if not started:
            started = tag == "h2" and value.casefold() == "team news"
            continue
        if tag == "h2" or "possible starting lineup" in value.lower():
            break
        if tag in {"h3", "h4", "p"}:
            selection.append(value)
    labels = sorted(
        {
            away.team_name.casefold(),
            *(slug.replace("-", " ") for slug in away.preview_slugs),
            away.official_name.casefold(),
        },
        key=len,
        reverse=True,
    )
    away_start = re.compile(
        r"^(?:(?:as for|for|meanwhile|in contrast|on the other hand)[, ]+)?(?:the )?(?:"
        + "|".join(map(re.escape, labels))
        + r"|visitors|away side)\b",
        re.I,
    )
    for idx, line in enumerate(selection):
        if away_start.match(line):
            first, second = " ".join(selection[:idx]), " ".join(selection[idx:])
            if first and second:
                return first[:MAX_TEXT], second[:MAX_TEXT]
            break
    return None


def _preview_candidates(
    client: httpx.Client,
    source: WebSource,
    raw: str,
    clubs: dict[str, WebClub],
    missing: set[str],
    report: WebRead,
) -> Iterator[Candidate]:
    by_slug = {slug: club for club, spec in clubs.items() for slug in spec.preview_slugs}
    links = {}
    for href, _ in _Page(raw).links:
        url = urljoin(source.url, href)
        match = PREVIEW.fullmatch(urlsplit(url).path)
        if not match or host(url) != host(source.url):
            continue
        home, _, away = match[1].partition("-vs-")
        if home in by_slug and away in by_slug and {by_slug[home], by_slug[away]} & missing:
            links[int(match[2])] = (url, by_slug[home], by_slug[away])
    for _, (url, home_code, away_code) in sorted(links.items(), reverse=True)[
        :MAX_ARTICLES_PER_SOURCE
    ]:
        try:
            final, page = _article(client, url, hosts={host(source.url)})
        except (ValueError, httpx.HTTPError):
            report.skipped_articles += 1
            continue
        stamp = _published(page)
        parts = _preview_parts(page, clubs[away_code])
        if parts and stamp:
            for club, content in zip((home_code, away_code), parts, strict=True):
                if club in missing and STRONG_SIGNAL.search(content):
                    yield Candidate(
                        final, f"{clubs[club].team_name} | Team news", club, stamp, content
                    )


def fetch_source(
    client: httpx.Client,
    source: WebSource,
    clubs: dict[str, WebClub],
    missing: set[str],
    *,
    since: datetime,
    now: datetime,
    report: WebRead,
) -> Iterator[Candidate]:
    if source.adapter == "sportsmole_preview" and not missing:
        return
    if source.adapter == "pulselive":
        # Keep results from the feed even if the independent injury rail fails.
        batches = _pulse(client, source, clubs, report)
    else:
        _, raw = _fetch(client, source.url, hosts={host(source.url)})
        if source.adapter == "sportsmole_preview":
            yield from _preview_candidates(client, source, raw, clubs, missing, report)
            return
        assert source.club is not None
        batches = iter(
            [
                _rss(raw, source, source.club)
                if source.adapter == "rss"
                else _club_candidates(raw, source, source.club)
            ]
        )
    seen: set[str] = set()
    for batch in batches:
        ordered = sorted(batch, key=lambda item: item.published or since, reverse=True)
        attempted: dict[str, int] = defaultdict(int)
        for item in ordered:
            if item.published is not None and not since <= item.published <= now:
                continue
            try:
                url = canonical_url(item.url)
                if url in seen or attempted[item.club] >= MAX_ARTICLES_PER_SOURCE:
                    continue
                seen.add(url)
                attempted[item.club] += 1
                text = item.text
                published = item.published
                syndicated = source.adapter == "pulselive" and item.publisher_id != source.source_id
                needs_article = (
                    not STRONG_SIGNAL.search(text[:1600]) or host(url) == "link.chelseafc.com"
                )
                # A club teaser can announce an injury update without giving the verdict.
                if needs_article or (syndicated and len(text) < TEASER_CHARS):
                    hosts = (
                        set(clubs[item.club].official_hosts)
                        if syndicated
                        else {host(source.url), host(url)}
                    )
                    try:
                        url, page = _article(client, item.url, hosts=hosts)
                    except (ValueError, httpx.HTTPError):
                        if needs_article:
                            raise
                        report.skipped_articles += 1
                    else:
                        title = page.metadata.get("og:title", "")
                        if NOISE.search(title) and not FIRST_TEAM.search(title):
                            continue
                        if syndicated and not ARTICLE.search(urlsplit(url).path):
                            continue
                        published = _published(page) or published
                        article = _article_text(page)
                        if needs_article or (
                            len(article) > len(text) and STRONG_SIGNAL.search(article)
                        ):
                            text = article
                headline = f"{item.title} {unquote(urlsplit(url).path).replace('-', ' ')}"
                # Broad discovery cues are cheap, but an incidental aside in a preview,
                # opinion column or commercial article isn't a team-news observation.
                scoped = STRONG_HEADLINE.search(headline) or (
                    WEAK_HEADLINE.search(headline) and STRONG_SIGNAL.search(text[:450])
                )
                if published and since <= published <= now and len(text) >= 55 and scoped:
                    if not STRONG_SIGNAL.search(text):
                        continue
                    yield replace(
                        item,
                        url=url,
                        published=published,
                        text=text[:MAX_TEXT],
                        publisher_id=item.publisher_id or source.source_id,
                        publisher_name=item.publisher_name or source.name,
                    )
            except (ValueError, httpx.HTTPError):
                report.skipped_articles += 1


def web_observation(
    item: Candidate,
    source: WebSource,
    club: WebClub,
    season: str,
    captured: datetime,
) -> tuple[SourceObservation, bytes]:
    url = canonical_url(item.url)
    source_id, name = item.publisher_id or source.source_id, item.publisher_name or source.name
    # Include immutable attribution/date in the hash so changed text or metadata is a new version.
    raw = canonical(
        {
            "url": url,
            "publisher": name,
            "source_id": source_id,
            "title": item.title,
            "published_at": item.published.isoformat() if item.published else None,
            "text": item.text,
            "team_code": club.team_code,
            "team_name": club.team_name,
            "season": season,
        }
    )
    record_id = hashlib.sha256(f"{season}:{club.team_code}:{url}".encode()).hexdigest()
    return SourceObservation(
        source_id=source_id,
        source_name=name,
        source_kind="web",
        source_record_id=record_id,
        source_url=url,
        source_published_at=item.published,
        captured_at=captured,
        known_at=captured,
        content_sha256=hashlib.sha256(raw).hexdigest(),
        text=item.text,
        team_code=club.team_code,
        team_name=club.team_name,
        season=season,
    ), raw


def candidate_rank(item: Candidate) -> tuple[datetime, str]:
    return item.published or datetime.min.replace(tzinfo=UTC), item.url


def run_web(
    client: httpx.Client,
    sources: list[WebSource],
    clubs: dict[str, WebClub],
    lookback: int,
    clock: Callable[[], datetime],
    retained_primary: set[str],
) -> tuple[list[tuple[WebSource, Candidate]], dict[str, WebRead]]:
    now = clock()
    since = now - timedelta(hours=lookback)
    selected: dict[str, dict[str, tuple[WebSource, Candidate]]] = defaultdict(dict)
    reports: dict[str, WebRead] = {}

    def read(source: WebSource, missing: set[str]) -> WebRead:
        report = WebRead()
        try:
            report.candidates.extend(
                item
                for item in fetch_source(
                    client, source, clubs, missing, since=since, now=now, report=report
                )
                if item.published is not None and since <= item.published <= now
            )
        except (
            ValueError,
            TypeError,
            LookupError,
            RecursionError,
            httpx.HTTPError,
            ElementTree.ParseError,
        ) as exc:
            report.error = (
                str(exc) if isinstance(exc, WebError) else "web source unavailable or malformed"
            )
        return report

    def merge(source: WebSource, report: WebRead) -> None:
        reports[source.source_id] = report
        for item in report.candidates:
            # Dedupe across the club index, syndication and tracking links.
            key = host(item.url) + urlsplit(item.url).path.rstrip("/")
            old = selected[item.club].get(key)
            if old is None or candidate_rank(item) > candidate_rank(old[1]):
                selected[item.club][key] = (source, item)

    primary = [source for source in sources if source.tier == "primary"]
    # Submit at most one feed per publisher host at a time. Process outcomes in
    # configuration order so concurrent network timing cannot affect selection.
    by_host: dict[str, list[WebSource]] = defaultdict(list)
    for source in primary:
        by_host[host(source.url)].append(source)

    def read_group(
        group: list[WebSource],
    ) -> list[tuple[WebSource, WebRead]]:
        return [(source, read(source, set())) for source in group]

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = {
            source.source_id: result
            for group in pool.map(read_group, by_host.values())
            for source, result in group
        }
    for source in primary:
        merge(source, results[source.source_id])
    for source in sources:
        if source.tier == "fallback":
            merge(source, read(source, set(clubs) - set(selected) - retained_primary))
    selected_rows = []
    for _, articles in sorted(selected.items()):
        ranked = sorted(articles.values(), key=lambda pair: candidate_rank(pair[1]), reverse=True)
        selected_rows.extend(ranked[: 1 if ranked[0][0].tier == "fallback" else 2])
    return selected_rows, reports
