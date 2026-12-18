"""Other websites through their feeds, the EA Forum, and X seen second-hand (proposal 0010)."""

from __future__ import annotations

import datetime as dt

import httpx

from timeleaf.blind import blind_text, platforms
from timeleaf.fetch import feeds
from timeleaf.fetch.collect import x_quotes
from timeleaf.fetch.http import Http
from timeleaf.models import Feed, Post, Reader, SectionSpec, Sources

SINCE = dt.datetime(2026, 12, 10, tzinfo=dt.UTC)
LONG = " ".join(["word"] * 400)

RSS = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>Effective Altruism Forum</title>
<item><title><![CDATA[A new post]]></title><link>https://forum.effectivealtruism.org/posts/abc/a-new-post</link>
<dc:creator>Ada</dc:creator><pubDate>Wed, 16 Dec 2026 17:13:00 GMT</pubDate>
<description><![CDATA[Published on December 16, 2026 5:13 PM GMT<br/><br/><p>{LONG} <a href="https://example.org/paper">a paper</a></p>]]></description></item>
<item><title>Too old</title><link>https://forum.effectivealtruism.org/posts/old</link>
<pubDate>Mon, 01 Dec 2026 10:00:00 GMT</pubDate><description>old</description></item>
<item><title>No link</title><pubDate>Wed, 16 Dec 2026 10:00:00 GMT</pubDate></item>
</channel></rss>""".encode()  # noqa: E501 - one feed document

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Epoch AI</title>
<entry><title>Compute trends</title><link rel="alternate" href="https://epoch.ai/data-insights/compute"/>
<updated>2026-12-16T00:00:00.000Z</updated><author><name>Epoch AI</name></author>
<summary>Short summary.</summary></entry>
</feed>"""

BOMB = b"""<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>
<rss><channel><item><title>&lol2;</title><link>https://example.org/x</link>
<pubDate>Wed, 16 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"""


def test_rss_entries_in_the_window_become_seed_posts() -> None:
    (p,) = feeds.parse(RSS, "EA Forum", SINCE)
    assert (p.title, p.publication, p.date, p.authors) == ("A new post", "EA Forum", "2026-12-16", ["Ada"])
    assert p.url == "https://forum.effectivealtruism.org/posts/abc/a-new-post"
    assert p.words == 402 and p.excerpt.startswith("word word")  # the Forum's "Published on" stamp is cut
    assert p.links == ["https://example.org/paper"]


def test_atom_entries_and_summaries_claim_no_length() -> None:
    (p,) = feeds.parse(ATOM, "Epoch AI", SINCE)
    assert (p.title, p.url, p.authors) == (
        "Compute trends",
        "https://epoch.ai/data-insights/compute",
        ["Epoch AI"],
    )
    assert p.words is None  # a summary, not the piece


def test_broken_or_hostile_xml_gives_nothing_harmful() -> None:
    assert feeds.parse(b"not xml at all", "X", SINCE) == []
    assert feeds.parse(b"", "X", SINCE) == []
    for p in feeds.parse(BOMB, "X", SINCE):
        assert "lol" not in (p.title or "")  # entities are never expanded


def test_read_fetches_one_feed_and_counts_a_failure() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "forum.effectivealtruism.org":
            return httpx.Response(200, content=RSS, headers={"content-type": "application/rss+xml"})
        return httpx.Response(404)

    http = Http(httpx.Client(transport=httpx.MockTransport(answer)), retries=1, sleep=lambda _s: None)
    assert len(feeds.read(http, feeds.EAFORUM_FEED, "EA Forum", SINCE)) == 1
    assert feeds.read(http, "https://gone.example/feed", "Gone", SINCE) == []
    assert http.health.ok == 1 and len(http.health.failed) == 1


def test_x_is_seen_second_hand_through_the_newsletters_links() -> None:
    a = Post(
        publication="Transformer",
        links=[
            "https://x.com/alice/status/1?s=20",
            "https://twitter.com/bob/status/2",
            "https://x.com/alice",  # a profile, not a post
        ],
    )
    b = Post(publication="AI Safety Newsletter", links=["https://www.x.com/Alice/status/1"])
    got = x_quotes([a, b])
    assert [(q.url, q.handle, q.by) for q in got] == [
        ("https://x.com/alice/status/1?s=20", "alice", ["AI Safety Newsletter", "Transformer"]),
        ("https://twitter.com/bob/status/2", "bob", ["Transformer"]),
    ]


def _reader() -> Reader:
    return Reader(id="r", paper_name="P", sections=[SectionSpec(id="s", title="S", note="n", kind="news")])


def test_the_colophon_says_what_is_now_seen() -> None:
    before = Sources(x_quoted=False)
    assert blind_text(before, _reader()).startswith(
        "This edition cannot see the EA Forum, X, or sites other than Substack and LessWrong."
    )
    after = Sources(
        eaforum=True,
        feeds=[Feed(name="METR", url="https://metr.org/feed.xml"), Feed(name="E", url="https://e.org/f")],
    )
    assert platforms(after) == ["Substack", "LessWrong", "the EA Forum", "2 other websites' feeds"]
    assert blind_text(after, _reader()).startswith(
        "This edition cannot see posts on X other than those the newsletters link to or sites other "
        "than Substack, LessWrong, the EA Forum, and 2 other websites' feeds."
    )
