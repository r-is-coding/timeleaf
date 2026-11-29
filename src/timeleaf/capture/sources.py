"""Where a piece's full text comes from: a Substack feed or post API, LessWrong's GraphQL, or the page.

Each function returns ``Raw`` (unsanitised HTML plus what is known about the piece), or None when this
source does not apply or did not answer. ``web`` returns a reason instead of None, because it is last.
"""

from __future__ import annotations

import html
import re
import warnings
from collections import Counter
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from lxml import etree

from timeleaf.fetch.http import Http

with warnings.catch_warnings():
    # trafilatura's downloader (which we do not use; Http fetches) warns that SOCKS proxies need PySocks
    warnings.filterwarnings("ignore", message="SOCKS support")
    import trafilatura

LESSWRONG = "https://www.lesswrong.com/graphql"
LW_HOSTS = {"www.lesswrong.com", "lesswrong.com"}
# Same field style as fetch/lesswrong.py: `contents { ... }` (checked against the live API 2026-11-27).
LW_QUERY = (
    '{post(input:{selector:{_id:"%s"}}){result{title postedAt pageUrl user{displayName} '
    "coauthors{displayName} contents{html}}}}"
)
_SUBSTACK_PATH = re.compile(r"^/p/([A-Za-z0-9][\w-]*)/?$")
_LW_PATH = re.compile(r"^/posts/([A-Za-z0-9]{8,24})(/|$)")
PAID = {"only_paid", "founding"}
MAX_PAGE_BYTES = 5 * 1024 * 1024
MIN_WORDS = 40


@dataclass
class Raw:
    via: Literal["substack-rss", "substack", "lesswrong", "web"]
    html: str
    base_url: str
    title: str | None = None
    subtitle: str | None = None
    authors: list[str] = field(default_factory=list)
    date: str | None = None
    publication: str | None = None
    paywalled: bool = False
    cover: str | None = None


def _str(v: Any) -> str | None:
    return v.strip() or None if isinstance(v, str) else None


def substack_slug(url: str) -> str | None:
    m = _SUBSTACK_PATH.match(urlsplit(url).path)
    return m.group(1) if m else None


# --------------------------------------------------------------------------- Substack feeds
#
# GitHub's runners are refused by everything under substack.com (HTTP 403 on 11 of 12 runners, for
# feeds and the API alike, 2026-11-29), while a publication's feed answers Cloudflare and home
# connections and carries each free post whole. So the feed is asked first, and on a refused
# network the deploy fetches those feeds beforehand through Timeleaf's relay on Cloudflare
# (tools/feed-relay, ADR 0007). Substack judges the client that calls the relay: curl gets the feed,
# Python's client a 403 (tested 2026-11-29), so that step uses curl and capture reads its files.


def substack_hosts(urls: list[str]) -> list[str]:
    """The ``<name>.substack.com`` hosts of the Substack posts among ``urls``, sorted, each once."""
    hosts = set()
    for url in urls:
        host = (urlsplit(url).hostname or "").lower()
        if substack_slug(url) and RELAY_HOST.fullmatch(host):
            hosts.add(host)
    return sorted(hosts)


FEED_ACCEPT = "application/rss+xml, application/xml;q=0.9, text/xml;q=0.8"
FEED_MIMES = {"application/rss+xml", "application/xml", "text/xml"}
RELAY_HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.substack\.com")
ADVANCE = "fetched in advance"
_CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
_CREATOR = "{http://purl.org/dc/elements/1.1/}creator"
# How a feed ends a paid post: the free part, then a paragraph that is only a link back to the post.
_READ_MORE = re.compile(r'<p>\s*<a\s+href="([^"]+)"\s*>\s*Read more\s*</a>\s*</p>\s*$', re.I)
_TAGS = re.compile(r"<[^>]+>")


@dataclass
class Feeds:
    """Substack feeds, fetched once per host per run.

    ``folder`` holds feeds fetched in advance as ``<host>.xml`` (in the deploy, through Timeleaf's relay,
    by a step that parses nothing; proposal 0006). One is used only for ``<name>.substack.com`` and only
    after that host refused this machine with a 403. A feed the relay could not get is simply missing.
    """

    http: Http
    folder: Path | None = None
    _seen: dict[str, list[etree._Element]] = field(default_factory=dict)
    # What each feed came to, for the run's log: ("direct" or "fetched in advance", "ok" or the error).
    outcomes: Counter[tuple[str, str]] = field(default_factory=Counter)

    def _ask(self, url: str) -> bytes | None:
        got = self.http.get(url, accept=FEED_ACCEPT, max_bytes=MAX_PAGE_BYTES)
        if got is None:
            self.outcomes["direct", self.http.last_error or "failed"] += 1
            return None
        if got.mime not in FEED_MIMES:
            self.outcomes["direct", "not a feed"] += 1
            return None
        self.outcomes["direct", "ok"] += 1
        return got.content

    def _read(self, host: str) -> bytes | None:
        assert self.folder is not None
        path = self.folder / f"{host}.xml"
        try:
            if not path.is_file() or path.stat().st_size > MAX_PAGE_BYTES:
                self.outcomes[ADVANCE, "missing"] += 1
                return None
            data = path.read_bytes()
        except OSError:
            self.outcomes[ADVANCE, "missing"] += 1
            return None
        self.outcomes[ADVANCE, "ok"] += 1
        return data

    def _fetch(self, scheme: str, host: str) -> bytes | None:
        data = self._ask(f"{scheme}://{host}/feed")
        refused = data is None and self.http.last_error == "HTTP 403"
        if refused and self.folder is not None and RELAY_HOST.fullmatch(host):
            data = self._read(host)
        return data

    def summary(self) -> str:
        """One line for the log: counts and status codes, never an address."""
        if not self.outcomes:
            return ""
        parts = []
        for route in ("direct", ADVANCE):
            got = sorted((what, n) for (r, what), n in self.outcomes.items() if r == route)
            if got:
                parts.append(f"{route}: " + ", ".join(f"{n} {what}" for what, n in got))
        if self.folder is None:
            parts.append("none fetched in advance")
        return "Feeds asked. " + "; ".join(parts)

    def items(self, scheme: str, host: str) -> list[etree._Element]:
        host = host.lower()
        if host not in self._seen:
            data = self._fetch(scheme, host)
            self._seen[host] = parse_feed(data) if data is not None else []
        return self._seen[host]


def parse_feed(data: bytes) -> list[etree._Element]:
    """The feed's ``<item>`` elements; none if this is not an RSS feed.

    A feed is somebody else's file: no entities are expanded, nothing is loaded from the network or
    from a DTD, and lxml's size limits stay on.
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = etree.fromstring(data, parser)
    except (etree.XMLSyntaxError, ValueError):
        return []
    channel = root.find("channel") if root.tag == "rss" else None
    return channel.findall("item") if channel is not None else []


def _feed_date(value: str | None) -> str | None:
    try:
        return parsedate_to_datetime(value or "").date().isoformat()
    except (TypeError, ValueError):
        return None


def _letters(fragment: str) -> str:
    """Only the letters and digits of a piece of HTML, for comparing two renderings of one text."""
    return "".join(ch for ch in html.unescape(_TAGS.sub("", fragment)).lower() if ch.isalnum())


def substack_feed(feeds: Feeds, url: str) -> Raw | None:
    """A Substack post out of its publication's feed (the newest 20 posts or so), or None.

    Free posts are whole in the feed, and after the sanitiser they are the same page as the post
    API's ``body_html`` (checked byte for byte on four publications, 2026-11-29). A paid post has
    only its free part, which is all we keep (PRINCIPLES value 11).
    """
    slug = substack_slug(url)
    parts = urlsplit(url)
    if not slug or parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    for item in feeds.items(parts.scheme, parts.netloc):
        link = _str(item.findtext("link"))
        if not link or urlsplit(link).path.rstrip("/") != f"/p/{slug}":
            continue
        body = _str(item.findtext(_CONTENT))
        if not body:
            return None
        paywalled = False
        more = _READ_MORE.search(body)
        if more and urlsplit(html.unescape(more.group(1))).path.rstrip("/") == f"/p/{slug}":
            body, paywalled = body[: more.start()], True
        # With no subtitle, Substack puts the start of the text in <description>: not a subtitle.
        # (Feeds escape the description twice: "&amp;#8217;" in the file, "&#8217;" once parsed.)
        subtitle = _str(html.unescape(item.findtext("description") or ""))
        if subtitle and _letters(body).startswith(_letters(subtitle)):
            subtitle = None
        cover = item.find("enclosure")
        picture = cover is not None and (cover.get("type") or "").startswith("image/")
        channel = item.getparent()
        return Raw(
            via="substack-rss",
            html=body,
            base_url=link,
            title=_str(item.findtext("title")),
            subtitle=subtitle,
            authors=[n for n in (_str(item.findtext(_CREATOR)),) if n],
            date=_feed_date(item.findtext("pubDate")),
            publication=_str(channel.findtext("title")) if channel is not None else None,
            paywalled=paywalled,
            cover=_str(cover.get("url")) if cover is not None and picture else None,
        )
    return None


def _publication(p: dict[str, Any]) -> str | None:
    pub = p.get("publication")
    if isinstance(pub, dict) and _str(pub.get("name")):
        return _str(pub.get("name"))
    pid = p.get("publication_id")
    for b in p.get("publishedBylines") or []:
        for pu in (b or {}).get("publicationUsers") or []:
            pub = (pu or {}).get("publication") or {}
            if pub.get("id") == pid and _str(pub.get("name")):
                return _str(pub.get("name"))
    return None


def substack(http: Http, url: str) -> Raw | None:
    """Any Substack, on substack.com or its own domain: ``GET https://<host>/api/v1/posts/<slug>``.

    For paid posts, Substack returns only the free part; that is all we keep (PRINCIPLES value 11).
    """
    slug = substack_slug(url)
    if not slug:
        return None
    parts = urlsplit(url)
    j = http.json(f"{parts.scheme}://{parts.netloc}/api/v1/posts/{slug}")
    p = j.get("post", j) if isinstance(j, dict) else None
    if not isinstance(p, dict):
        return None
    body = p.get("body_html")
    if not isinstance(body, str) or not body.strip():
        teaser = _str(p.get("truncated_body_text"))
        if not teaser:
            return None
        body = f"<p>{html.escape(teaser)}</p>"  # plain text: never markup
    return Raw(
        via="substack",
        html=body,
        base_url=_str(p.get("canonical_url")) or url,
        title=_str(p.get("title")),
        subtitle=_str(p.get("subtitle")),
        authors=[n for b in p.get("publishedBylines") or [] if (n := _str((b or {}).get("name")))],
        date=(_str(p.get("post_date")) or "")[:10] or None,
        publication=_publication(p),
        paywalled=p.get("audience") in PAID,
        cover=_str(p.get("cover_image")),
    )


def lesswrong_id(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.netloc.lower() not in LW_HOSTS:
        return None
    m = _LW_PATH.match(parts.path)
    return m.group(1) if m else None


def lesswrong(http: Http, url: str) -> Raw | None:
    post_id = lesswrong_id(url)
    if not post_id:
        return None
    j = http.json(LESSWRONG, {"query": LW_QUERY % post_id})
    r = ((((j or {}).get("data") or {}).get("post") or {}).get("result")) if isinstance(j, dict) else None
    if not isinstance(r, dict):
        return None
    body = _str((r.get("contents") or {}).get("html"))
    if not body:
        return None
    people = [r.get("user") or {}, *(r.get("coauthors") or [])]
    return Raw(
        via="lesswrong",
        html=body,
        base_url=url,
        title=_str(r.get("title")),
        authors=[n for u in people if (n := _str((u or {}).get("displayName")))],
        date=(_str(r.get("postedAt")) or "")[:10] or None,
        publication="LessWrong",
    )


def web(http: Http, url: str) -> Raw | str:
    """Any other page: fetch it once and extract the article with trafilatura."""
    got = http.get(url, accept="text/html,application/xhtml+xml", max_bytes=MAX_PAGE_BYTES)
    if got is None:
        return "the page did not load"
    if got.mime not in ("text/html", "application/xhtml+xml"):
        return f"not a web page ({got.mime or 'unknown type'})"
    page = got.content.decode(_charset(got.content_type), errors="replace")
    body = trafilatura.extract(
        page,
        url=got.url,
        output_format="html",
        include_images=True,
        include_links=True,
        include_formatting=True,
        include_comments=False,
        include_tables=True,
    )
    if not body or len(re.sub(r"<[^>]+>", " ", body).split()) < MIN_WORDS:
        return "no article text found on the page"
    meta = trafilatura.extract_metadata(page, default_url=got.url)
    authors = [a.strip() for a in re.split(r";|,| and ", meta.author or "") if a.strip()] if meta else []
    return Raw(
        via="web",
        html=body,
        base_url=got.url,
        title=_str(meta.title) if meta else None,
        authors=authors,
        date=_str(meta.date) if meta else None,
        publication=_str(meta.sitename) if meta else None,
    )


def _charset(content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type, re.I)
    if m:
        try:
            "".encode(m.group(1))
            return m.group(1)
        except LookupError:
            pass
    return "utf-8"
