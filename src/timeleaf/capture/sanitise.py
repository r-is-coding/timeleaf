"""Make third-party article HTML safe and plain (docs/adr/0005-private-reading-room.md).

Captured HTML is untrusted. It goes through two passes:

1. ``_tidy`` (lxml) changes structure that an allow-list cannot express: embedded tweets, videos and
   iframes become a plain "Embedded post: <url>" line; ``h1`` becomes ``h2``; links that only wrap an
   image, and same-page links, are unwrapped; footnote markers become ``sup``; relative URLs are made
   absolute; subscribe buttons are dropped. Nothing here is relied on for safety.
2. ``nh3`` (ammonia) is the security boundary: an explicit allow-list of tags and attributes, http(s)
   links only, ``rel="noopener noreferrer"`` on every link. Everything else is removed.

``clean_local`` runs the same allow-list again when a page is rendered, with one difference: images
must then be files in the library ("3-1.webp"), never addresses on other servers.
"""

from __future__ import annotations

import contextlib
import html as htmllib
import json
import re
from collections.abc import Callable
from typing import Literal, cast
from urllib.parse import urlsplit

import lxml.html
import nh3
from lxml.etree import ParserError

from timeleaf.models import IMAGE_FILE

TAGS = frozenset(
    {
        "p",
        "h2",
        "h3",
        "h4",
        "ul",
        "ol",
        "li",
        "blockquote",
        "figure",
        "figcaption",
        "img",
        "a",
        "em",
        "strong",
        "i",
        "b",
        "code",
        "pre",
        "sup",
        "sub",
        "hr",
        "br",
        "table",
        "thead",
        "tbody",
        "tr",
        "th",
        "td",
    }
)
ATTRIBUTES = {"a": frozenset({"href"}), "img": frozenset({"src", "alt", "width", "height"})}
# Removed together with everything inside them (other unknown tags are unwrapped, keeping their text).
DROP_WITH_CONTENT = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "math",
        "iframe",
        "frame",
        "frameset",
        "object",
        "embed",
        "applet",
        "video",
        "audio",
        "canvas",
        "form",
        "button",
        "select",
        "textarea",
        "title",
    }
)
REL = "noopener noreferrer"

EMBED_TAGS = frozenset({"iframe", "video", "audio", "object", "embed"})
# A class token that names an embed: a known service as a whole word or prefix ("youtube-wrap",
# "twitter-tweet"), or "embed" as a whole word, prefix or suffix ("embed", "embedded-post",
# "native-video-embed"). Not any class that merely contains the letters "embed".
_EMBED_CLASS = re.compile(
    r"^(tweet|twitter|youtube|vimeo|instagram|tiktok|bluesky|spotify|soundcloud|apple-podcast|embed|embedded)"
    r"(-|$)|-embed$",
    re.I,
)
_JUNK_CLASS = re.compile(
    r"^(subscription-widget|subscribe-widget|button-wrapper|captioned-button|share-dialog|post-ufi)", re.I
)
_LOCAL_IMAGE = re.compile(IMAGE_FILE)
_IMG_WITHOUT_SRC = re.compile(r"<img(?![^>]*\ssrc=)[^>]*>")
# nh3's output is normalised: a link that lost its href is exactly this, and links cannot nest.
_A_WITHOUT_HREF = re.compile(rf'<a rel="{REL}">((?:(?!</a>).)*)</a>', re.S)
_TAG = re.compile(r"<[^>]+>")
_VOID5 = re.compile(r"<(embed|source|track|wbr)\b([^>]*?)/?>", re.I)


def is_http(url: str) -> bool:
    try:
        parts = urlsplit(url.strip())
        parts.port  # noqa: B018 - raises ValueError for a malformed port
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def parse(html: str) -> lxml.html.HtmlElement:
    """An HTML fragment as a whole document, so ``.body`` holds the fragment."""
    return cast(lxml.html.HtmlElement, lxml.html.document_fromstring(f"<html><body>{html}</body></html>"))


def _classes(el: lxml.html.HtmlElement) -> list[str]:
    return (el.get("class") or "").split()


def _embed_url(el: lxml.html.HtmlElement) -> str | None:
    """Where an embed points: its own src, its data attributes, or the first link inside it."""
    candidates = [el.get("src"), el.get("data-url"), el.get("data-href")]
    attrs = el.get("data-attrs")
    if attrs:
        try:
            data = json.loads(attrs)
        except ValueError:
            data = None
        if isinstance(data, dict):
            candidates.append(data.get("url") if isinstance(data.get("url"), str) else None)
            vid = data.get("videoId")
            if isinstance(vid, str) and re.fullmatch(r"[\w-]{6,20}", vid):
                candidates.append(f"https://www.youtube.com/watch?v={vid}")
    for inner in el.iter("iframe", "a", "source"):
        candidates.append(inner.get("src") or inner.get("href"))
    return next((c.strip() for c in candidates if c and is_http(c)), None)


def _is_embed(el: lxml.html.HtmlElement) -> bool:
    return el.tag in EMBED_TAGS or any(_EMBED_CLASS.search(c) for c in _classes(el))


def _replace_with_link(el: lxml.html.HtmlElement, url: str | None) -> None:
    parent = el.getparent()
    if parent is None:  # pragma: no cover - the body element is never an embed
        return
    if not url:
        el.drop_tree()
        return
    p = lxml.html.Element("p")
    p.text = "Embedded post: "
    a = lxml.html.Element("a", href=url)
    a.text = url
    p.append(a)
    p.tail = el.tail
    el.tail = None
    parent.replace(el, p)


def _has_ancestor_in(el: lxml.html.HtmlElement, done: set[lxml.html.HtmlElement]) -> bool:
    return any(a in done for a in el.iterancestors())


def _tidy(html: str, base_url: str) -> str:
    # libxml2 does not know these HTML5 void elements and would nest what follows inside them.
    html = _VOID5.sub(r"<\1\2></\1>", html)
    try:
        doc = parse(html)
    except (ParserError, ValueError):  # pragma: no cover - libxml2 recovers from nearly anything
        return html  # nh3 still makes it safe; it just keeps its original structure
    body = doc.body
    for el in list(doc.iter("script", "style", "noscript", "template", "base", "meta", "link")):
        cast(lxml.html.HtmlElement, el).drop_tree()
    done: set[lxml.html.HtmlElement] = set()
    for el in list(body.iter()):
        if not isinstance(el.tag, str) or el is body or _has_ancestor_in(el, done):
            continue
        if any(_JUNK_CLASS.search(c) for c in _classes(el)):
            done.add(el)
            el.drop_tree()
        elif _is_embed(el):
            done.add(el)
            _replace_with_link(el, _embed_url(el))
    for el in body.iter("h1", "h5", "h6"):
        el.tag = "h2" if el.tag == "h1" else "h4"
    for img in body.iter("img"):
        if not img.get("src"):
            alt = img.get("data-src") or (img.get("srcset") or "").split(" ")[0]
            if alt:
                img.set("src", alt)
    for a in list(body.iter("a")):
        href = (a.get("href") or "").strip()
        if href.startswith("#"):
            if "footnote-anchor" in _classes(a):
                a.tag = "sup"
            else:
                a.drop_tag()
        elif not a.text_content().strip() and a.find(".//img") is not None:
            a.drop_tag()  # a link that only wraps a picture: keep the picture
    with contextlib.suppress(ValueError):  # only for a malformed base URL
        body.make_links_absolute(base_url, resolve_base_href=False, handle_failures="discard")
    return str(lxml.html.tostring(body, encoding="unicode"))


def _remote_filter(tag: str, attr: str, value: str) -> str | None:
    if attr in ("href", "src"):
        return value if is_http(value) else None
    if attr in ("width", "height"):
        return value if value.isdigit() and len(value) <= 5 else None
    return value


def _local_filter(tag: str, attr: str, value: str) -> str | None:
    if tag == "img" and attr == "src":
        return value if _LOCAL_IMAGE.fullmatch(value) else None
    return _remote_filter(tag, attr, value)


def _clean(
    html: str,
    attribute_filter: Callable[[str, str, str], str | None],
    relative: Literal["deny", "pass_through"],
) -> str:
    def allow_list(h: str) -> str:
        return nh3.clean(
            h,
            tags=set(TAGS),
            clean_content_tags=set(DROP_WITH_CONTENT),
            # "*" replaces ammonia's default attributes for every tag (lang, title): nothing but the list
            attributes={"*": set(), **{k: set(v) for k, v in ATTRIBUTES.items()}},
            attribute_filter=attribute_filter,
            strip_comments=True,
            link_rel=REL,
            url_schemes={"http", "https"},
            url_relative=relative,
            generic_attribute_prefixes=set(),
        )

    out = _A_WITHOUT_HREF.sub(r"\1", allow_list(html))  # a link whose address was refused is just words
    out = _IMG_WITHOUT_SRC.sub("", out)
    return allow_list(out).strip()  # the last word is always the allow-list's, never a regex's


def sanitise(html: str, base_url: str) -> str:
    """Untrusted article HTML from ``base_url`` -> safe HTML with only the allow-listed elements."""
    return _clean(_tidy(html, base_url), _remote_filter, "deny")


def clean_local(html: str) -> str:
    """The same allow-list for HTML whose images have been replaced by library files."""
    return _clean(html, _local_filter, "pass_through")


def word_count(html: str) -> int:
    return len(htmllib.unescape(_TAG.sub(" ", html)).split())
