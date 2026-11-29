"""Substack pieces out of their publication's feed, and the relay that fetches feeds where GitHub is
refused (docs/proposals/0006-articles-via-rss.md). No network: invented feeds, a MockTransport."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from tests.conftest import FIXTURES, ROOT
from tests.test_capture import NOW, Route, edition, mock
from timeleaf.capture.library import capture_edition, fetch_raw
from timeleaf.capture.sanitise import sanitise
from timeleaf.capture.sources import RELAY_KEY_HEADER, Feeds, parse_feed, substack_feed
from timeleaf.fetch.http import Http

RSS = "application/rss+xml; charset=utf-8"
WORDS = " ".join(["An invented paragraph about leeks, frost and patience."] * 12)
FOOTER = '<p class="button-wrapper"><a class="button primary" href="https://ada.substack.com/subscribe">Subscribe</a></p>'
RELAY = "https://timeleaf-feeds.pages.dev"
KEY = "placeholder-relay-value-" * 2  # not a secret: an invented value, long enough to be accepted


def item(
    slug: str,
    body: str,
    *,
    host: str = "ada.substack.com",
    title: str = "On Leeks",
    description: str = "A winter vegetable, considered",
    creator: str = "Ada Example",
    extra: str = "",
) -> str:
    return (
        f"<item><title><![CDATA[{title}]]></title><description><![CDATA[{description}]]></description>"
        f"<link>https://{host}/p/{slug}</link><guid>https://{host}/p/{slug}</guid>"
        f"<dc:creator><![CDATA[{creator}]]></dc:creator><pubDate>Tue, 24 Nov 2026 14:30:00 GMT</pubDate>"
        f"{extra}<content:encoded><![CDATA[{body}]]></content:encoded></item>"
    )


def feed(*items: str, title: str = "Ada's Garden", head: str = "") -> str:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>{head}<rss xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:content="http://purl.org/rss/1.0/modules/content/" version="2.0"><channel>'
        f"<title><![CDATA[{title}]]></title><link>https://ada.substack.com</link>{''.join(items)}</channel></rss>"
    )


def read_more(slug: str, host: str = "ada.substack.com") -> str:
    link = f'<a href="https://{host}/p/{slug}">\n              Read more\n          </a>'
    return f"\n      <p>\n          {link}\n      </p>\n   "


COVER_URL = "https://substack-post-media.s3.amazonaws.com/public/images/cover.png"
COVER = f'<enclosure url="{COVER_URL}" length="0" type="image/png"/>'
FREE = f"<p>{WORDS}</p><p>Second paragraph.</p>{FOOTER}"


def capture(routes: dict[str, Route], url: str, tmp_path: Path, seen: list[str] | None = None) -> Any:
    return capture_edition(edition(url), tmp_path / "lib", mock(routes, seen), now=NOW)[0]


def test_a_free_post_is_read_whole_from_the_feed_and_the_api_is_not_asked(tmp_path: Path) -> None:
    seen: list[str] = []
    routes: dict[str, Route] = {
        "ada.substack.com/feed": (200, RSS, feed(item("other", FREE), item("on-leeks", FREE, extra=COVER))),
        "substack-post-media.s3.amazonaws.com/public/images/cover.png": (404, "text/plain", ""),
    }
    c = capture(routes, "https://ada.substack.com/p/on-leeks", tmp_path, seen)
    assert (c.status, c.via, c.paywalled) == ("ok", "substack-rss", False)
    assert (c.title, c.subtitle, c.authors) == ("On Leeks", "A winter vegetable, considered", ["Ada Example"])
    assert (c.date, c.publication) == ("2026-11-24", "Ada's Garden")
    assert "Second paragraph." in c.html and "Subscribe" not in c.html, "the feed's footer is not kept"
    assert not any("/api/" in s for s in seen)
    assert seen[0] == "ada.substack.com/feed"


def test_the_feed_and_the_api_give_the_same_page() -> None:
    """Checked on four live publications on 2026-11-29; kept here on the fixture so it stays true."""
    import json

    post = json.loads((FIXTURES / "capture/substack_post.json").read_text(encoding="utf-8"))
    body = post.get("post", post)["body_html"]
    url = "https://fieldnotes.example/p/on-small-gardens"
    http = mock(
        {
            "fieldnotes.example/feed": (
                200,
                RSS,
                feed(item("on-small-gardens", body + FOOTER, host="fieldnotes.example")),
            )
        }
    )
    raw = substack_feed(Feeds(http), url)
    assert raw is not None and raw.via == "substack-rss"
    assert sanitise(raw.html, raw.base_url) == sanitise(body, url)


def test_a_substack_on_its_own_domain_and_one_feed_request_per_publication(tmp_path: Path) -> None:
    seen: list[str] = []
    routes: dict[str, Route] = {
        "www.garden.example/feed": (
            200,
            RSS,
            feed(item("a", FREE, host="www.garden.example"), item("b", FREE, host="www.garden.example")),
        )
    }
    e = edition(
        "https://www.garden.example/p/a", "https://www.garden.example/p/b", "https://WWW.garden.example/p/a/"
    )
    caps = capture_edition(e, tmp_path / "lib", mock(routes, seen), now=NOW)
    assert [c.via for c in caps] == ["substack-rss"] * 3
    assert seen.count("www.garden.example/feed") == 1


def test_a_paid_post_keeps_its_free_part_and_says_so(tmp_path: Path) -> None:
    teaser = "<p>Only the free part, short.</p>"
    routes: dict[str, Route] = {
        "ada.substack.com/feed": (
            200,
            RSS,
            feed(
                item("paid", teaser + read_more("paid")),
                # A free post that happens to link to another post with the same words is not paid.
                item("free", f"<p>{WORDS}</p>" + read_more("paid")),
            ),
        )
    }
    c = capture(routes, "https://ada.substack.com/p/paid", tmp_path / "a")
    assert (c.status, c.via, c.paywalled) == ("ok", "substack-rss", True)
    assert c.html == teaser and "Read more" not in c.html
    c = capture(routes, "https://ada.substack.com/p/free", tmp_path / "b")
    assert c.paywalled is False and "Read more" in c.html


def test_the_start_of_the_text_is_not_a_subtitle() -> None:
    body = "<p>In the evening, the <em>leeks</em> said they &#8216;hoped&#8217; for frost, and more.</p>"
    described = "In the evening, the leeks said they &#8216;hoped&#8217; for fr..."
    http = mock(
        {
            "ada.substack.com/feed": (
                200,
                RSS,
                feed(
                    item("a", body, description=described),
                    item("b", body, description="Leeks &#8212; a study", creator=" "),
                ),
            )
        }
    )
    feeds = Feeds(http)
    a, b = (
        substack_feed(feeds, "https://ada.substack.com/p/a"),
        substack_feed(feeds, "https://ada.substack.com/p/b"),
    )
    assert a is not None and a.subtitle is None
    assert b is not None and b.subtitle == "Leeks — a study" and b.authors == []


@pytest.mark.parametrize(
    "answer",
    [
        (404, "text/plain", "no feed"),
        (200, RSS, feed(item("something-else", FREE))),  # too old for the feed
        (200, RSS, feed(item("on-leeks", ""))),  # a podcast episode: no text in the feed
        (200, RSS, "<rss><channel><item>"),  # cut off
        (200, RSS, "not xml at all"),
        (200, RSS, '<feed xmlns="http://www.w3.org/2005/Atom"><entry/></feed>'),
        (200, RSS, "<rss version='2.0'></rss>"),
        (200, "text/html", feed(item("on-leeks", FREE))),  # a bot check page is not a feed
        (200, RSS, feed(item("on-leeks", FREE)) + " " * (5 * 1024 * 1024)),  # over the size limit
    ],
)
def test_without_a_usable_feed_the_post_api_is_asked_as_before(answer: Route, tmp_path: Path) -> None:
    api = {"title": "From the API", "body_html": f"<p>{WORDS}</p>", "audience": "everyone"}
    routes: dict[str, Route] = {
        "ada.substack.com/feed": answer,
        "ada.substack.com/api/v1/posts/on-leeks": (200, "application/json", api),
    }
    c = capture(routes, "https://ada.substack.com/p/on-leeks", tmp_path)
    assert (c.status, c.via, c.title) == ("ok", "substack", "From the API")


def test_a_feed_cannot_expand_entities_or_read_files() -> None:
    bomb = (
        '<!DOCTYPE rss [<!ENTITY a "leek leek leek leek leek leek leek leek leek leek">'
        '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;"><!ENTITY f SYSTEM "file:///etc/passwd">]>'
    )
    doc = feed(item("x", "<p>safe</p>", title="T"), head=bomb).replace("<![CDATA[T]]>", "&b;&f;")
    items = parse_feed(doc.encode())
    assert len(items) == 1
    assert "leek" not in (items[0].findtext("title") or "") and "root:" not in (
        items[0].findtext("title") or ""
    )
    assert parse_feed(b"") == [] and parse_feed(b"\x00\xff") == []


def test_urls_that_are_not_substack_posts_ask_for_no_feed() -> None:
    seen: list[str] = []
    feeds = Feeds(mock({}, seen))
    for url in ("https://ada.substack.com/about", "ftp://ada.substack.com/p/x", "https:///p/x", "not a url"):
        assert substack_feed(feeds, url) is None
    assert seen == []


# --------------------------------------------------------------------------- the relay


def refusing(
    seen: list[tuple[str, str | None]], *, direct: int = 403, relay: Route | None = None, **kw: Any
) -> Http:
    """GitHub's view: the publication refuses us; the relay (if it is asked) answers ``relay``."""

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host + request.url.raw_path.decode(), request.headers.get(RELAY_KEY_HEADER)))
        assert request.headers["user-agent"].startswith("timeleaf/"), "never as a browser"
        if request.url.host == "timeleaf-feeds.pages.dev" and relay is not None:
            return httpx.Response(
                relay[0], headers={"content-type": relay[1]}, content=str(relay[2]).encode()
            )
        if request.url.path == "/feed":
            return httpx.Response(direct, text="refused")
        return httpx.Response(403, text="refused")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Http(client, min_interval=0, sleep=lambda _s: None, ua_fallback=False, **kw)


def test_a_refused_substack_feed_is_asked_through_the_relay_with_the_key() -> None:
    seen: list[tuple[str, str | None]] = []
    http = refusing(seen, relay=(200, RSS, feed(item("on-leeks", FREE))))
    feeds = Feeds(http, relay=RELAY + "/", key=KEY)
    raw = substack_feed(feeds, "https://ada.substack.com/p/on-leeks")
    assert raw is not None and raw.via == "substack-rss" and raw.title == "On Leeks"
    assert seen == [
        ("ada.substack.com/feed", None),  # the key never goes to Substack
        ("timeleaf-feeds.pages.dev/feed?host=ada.substack.com", KEY),
    ]
    assert substack_feed(feeds, "https://ada.substack.com/p/on-leeks") is not None and len(seen) == 2
    assert feeds.summary() == "Feeds asked. direct: 1 HTTP 403; relay: 1 ok"
    assert KEY not in " ".join(http.health.failed)


def test_the_relay_is_only_for_substack_com_only_after_a_403_and_only_if_configured() -> None:
    answer = (200, RSS, feed(item("on-leeks", FREE)))
    for url, feeds_kw, direct in (
        ("https://www.garden.example/p/on-leeks", {"relay": RELAY, "key": KEY}, 403),  # not *.substack.com
        ("https://ada.substack.com.evil.example/p/on-leeks", {"relay": RELAY, "key": KEY}, 403),
        ("https://ada.substack.com/p/on-leeks", {"relay": RELAY, "key": KEY}, 429),  # busy is not refused
        ("https://ada.substack.com/p/on-leeks", {"relay": RELAY, "key": KEY}, 404),
        ("https://ada.substack.com/p/on-leeks", {}, 403),  # no relay configured
        ("https://ada.substack.com/p/on-leeks", {"relay": RELAY}, 403),  # no key
        ("https://ada.substack.com/p/on-leeks", {"key": KEY}, 403),  # no address
    ):
        seen: list[tuple[str, str | None]] = []
        http = refusing(seen, direct=direct, relay=answer, retries=1)
        assert substack_feed(Feeds(http, **feeds_kw), url) is None, url
        assert not any("pages.dev" in s for s, _ in seen), (url, feeds_kw, direct)
        assert all(k is None for _, k in seen)


@pytest.mark.parametrize("status", [403, 429, 404, 502])
def test_a_no_from_the_relay_is_a_no(status: int, tmp_path: Path) -> None:
    """The relay passes Substack's refusal on. Capture then falls back as before, and ends at a link."""
    seen: list[tuple[str, str | None]] = []
    http = refusing(seen, relay=(status, "text/plain", "The feed answered"), retries=1)
    c = capture_edition(
        edition("https://ada.substack.com/p/on-leeks"),
        tmp_path / "lib",
        http,
        now=NOW,
        feeds=Feeds(http, relay=RELAY, key=KEY),
    )[0]
    assert (c.status, c.reason) == ("failed", "the page did not load")
    asked = [s for s, _ in seen]
    feeds = Feeds(http, relay=RELAY, key=KEY)
    assert substack_feed(feeds, "https://ada.substack.com/p/on-leeks") is None
    assert feeds.summary() == f"Feeds asked. direct: 1 HTTP 403; relay: 1 HTTP {status}"
    assert "ada" not in feeds.summary() and "pages.dev" not in feeds.summary()
    assert asked.count("timeleaf-feeds.pages.dev/feed?host=ada.substack.com") == 1
    assert asked[-2:] == ["ada.substack.com/api/v1/posts/on-leeks", "ada.substack.com/p/on-leeks"]


def test_the_summary_says_when_there_is_no_relay_and_what_was_not_a_feed() -> None:
    http = mock({"a.example/feed": (200, "text/html", "<html>"), "b.example/feed": (200, RSS, feed())})
    feeds = Feeds(http)
    assert feeds.summary() == ""
    for host in ("a.example", "b.example", "c.example"):
        feeds.items("https", host)
    assert feeds.summary() == "Feeds asked. direct: 1 HTTP 404, 1 not a feed, 1 ok; no relay configured"


def test_fetch_raw_works_without_being_given_feeds() -> None:
    http = mock({"ada.substack.com/feed": (200, RSS, feed(item("on-leeks", FREE)))})
    raw = fetch_raw(http, "https://ada.substack.com/p/on-leeks")
    assert not isinstance(raw, str) and raw.via == "substack-rss"


def test_http_remembers_why_the_last_request_failed_and_sends_extra_headers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/no":
            return httpx.Response(403)
        if request.url.path == "/yes":
            assert request.headers["x-extra"] == "1"
        assert request.headers["user-agent"].startswith("timeleaf/")
        return httpx.Response(200, json={"ok": True}, headers={"content-type": "application/json"})

    http = Http(httpx.Client(transport=httpx.MockTransport(handler)), min_interval=0, ua_fallback=False)
    assert http.last_error is None
    assert http.get("https://a.example/no") is None and http.last_error == "HTTP 403"
    # Caller's headers cannot replace the honest User-Agent.
    assert http.get("https://a.example/yes", headers={"X-Extra": "1", "User-Agent": "Mozilla"}) is not None
    assert http.last_error is None
    assert http.json("https://a.example/no") is None and http.last_error == "HTTP 403"
    assert http.json("https://a.example/json") == {"ok": True} and http.last_error is None


def test_capture_command_reads_the_relay_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from timeleaf.capture import library
    from timeleaf.cli import app

    readers = tmp_path / "readers"
    (readers / "juniper/editions").mkdir(parents=True)
    for f in ("reader.json", "sources.json", "profile.md"):
        (readers / "juniper" / f).write_text(
            (FIXTURES / "readers/juniper" / f).read_text(encoding="utf-8"), encoding="utf-8"
        )
    (readers / "juniper/editions/2026-11-27.json").write_text(
        edition("https://ada.substack.com/p/on-leeks").model_dump_json(), encoding="utf-8"
    )
    got: list[Feeds] = []

    def fake(*_a: Any, feeds: Feeds, **_kw: Any) -> list[Any]:
        got.append(feeds)
        return []

    monkeypatch.setattr(library, "capture_edition", fake)
    args = ["capture", "--readers", str(readers), "--site", str(ROOT / "config/site.json")]
    monkeypatch.setenv("TIMELEAF_FEED_RELAY", f" {RELAY} ")
    monkeypatch.setenv("TIMELEAF_FEED_RELAY_KEY", KEY)
    r = CliRunner().invoke(app, args)
    assert r.exit_code == 0 and KEY not in r.output and RELAY not in r.output
    monkeypatch.setenv("TIMELEAF_FEED_RELAY", "")
    monkeypatch.delenv("TIMELEAF_FEED_RELAY_KEY")
    assert CliRunner().invoke(app, args).exit_code == 0
    assert [(f.relay, f.key) for f in got] == [(RELAY, KEY), (None, None)]
