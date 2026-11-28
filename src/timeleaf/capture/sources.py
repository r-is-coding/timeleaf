"""Where a piece's full text comes from: Substack's post API, LessWrong's GraphQL, or the page itself.

Each function returns ``Raw`` (unsanitised HTML plus what is known about the piece), or None when this
source does not apply or did not answer. ``web`` returns a reason instead of None, because it is last.
"""

from __future__ import annotations

import html
import re
import warnings
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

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
    via: Literal["substack", "lesswrong", "web"]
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
