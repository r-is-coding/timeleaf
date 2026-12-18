"""RSS and Atom feeds: any website that publishes one (proposal 0010 A and B).

Each entry in the window becomes a seed ``Post`` with ``publication`` set, so everything after the fetch
(co-citation, the source cap, the URL check) treats it like a newsletter post. The EA Forum is read the same
way, through its frontpage feed: its GraphQL API answers automated requests with HTTP 429.

Feeds are third-party XML: parsed with entity expansion, DTDs and network access off.
"""

from __future__ import annotations

import datetime as dt
import re
from email.utils import parsedate_to_datetime

from lxml import etree
from lxml import html as lxml_html

from timeleaf.fetch.http import Http
from timeleaf.models import Post

EAFORUM_NAME = "EA Forum"
EAFORUM_FEED = "https://forum.effectivealtruism.org/feed.xml?view=frontpage-rss&karmaThreshold=30"
EXCERPT = 3500
MAX_BYTES = 8_000_000
FULL_TEXT_WORDS = 150  # below this, the feed carries a summary, not the piece: claim no length
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "content": "http://purl.org/rss/1.0/modules/content/",
    "dc": "http://purl.org/dc/elements/1.1/",
}
_PARSER = etree.XMLParser(
    resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, recover=True
)
_EAFORUM_STAMP = re.compile(r"^\s*Published on [^<]*?(GMT|UTC)\s*")


def _date(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    text = text.strip()
    try:
        d = parsedate_to_datetime(text)  # RSS: RFC 822
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))  # Atom: RFC 3339
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=dt.UTC)


def _text(markup: str) -> tuple[str, list[str]]:
    """Plain text and the links of a piece of HTML from a feed."""
    if not markup.strip():
        return "", []
    try:
        doc = lxml_html.fragment_fromstring(markup, create_parent="div")
    except (etree.ParserError, ValueError):
        return re.sub(r"\s+", " ", markup).strip(), []
    links = [h for h in (a.get("href") or "" for a in doc.iter("a")) if h.startswith(("https://", "http://"))]
    text = re.sub(r"\s+", " ", doc.text_content()).strip()
    return _EAFORUM_STAMP.sub("", text), links


def _first(node: etree._Element, *paths: str) -> str:
    for p in paths:
        found = node.find(p, NS)
        if found is not None:
            value = found.get("href") if p.endswith("link") and found.get("href") else found.text
            if value and value.strip():
                return value.strip()
    return ""


def parse(xml: bytes, name: str, since: dt.datetime) -> list[Post]:
    """The entries of one RSS or Atom document published at or after ``since``."""
    try:
        root = etree.fromstring(xml, _PARSER)
    except etree.XMLSyntaxError:
        return []
    if root is None:
        return []
    entries = root.findall("./channel/item") or root.findall("atom:entry", NS)
    out: list[Post] = []
    for e in entries:
        when = _date(_first(e, "pubDate", "atom:published", "atom:updated", "dc:date"))
        if when is None or when < since:
            continue
        url = _first(e, "link", "atom:link[@rel='alternate']", "atom:link", "guid")
        title = _first(e, "title", "atom:title")
        if not url.startswith(("https://", "http://")) or not title:
            continue
        body = _first(e, "content:encoded", "atom:content", "description", "atom:summary")
        text, links = _text(body)
        words = len(text.split())
        author = _first(e, "dc:creator", "atom:author/atom:name", "author")
        out.append(
            Post(
                title=title,
                url=url,
                date=when.date().isoformat(),
                words=words if words >= FULL_TEXT_WORDS else None,
                authors=[author] if author else [],
                excerpt=text[:EXCERPT],
                publication=name,
                links=links,
            )
        )
    return out


def read(http: Http, url: str, name: str, since: dt.datetime) -> list[Post]:
    """Fetch and parse one feed; an unreachable or broken feed gives nothing (and is counted as failed)."""
    accept = "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.5"
    got = http.get(url, accept=accept, max_bytes=MAX_BYTES)
    return parse(got.content, name, since) if got else []
