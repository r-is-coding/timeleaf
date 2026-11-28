"""The reading room's capture: sources, sanitiser, pictures and the library. No network: MockTransport only.

Every article here is invented (tests/fixtures/capture/); pictures are generated PNGs.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from typer.testing import CliRunner

from tests.conftest import FIXTURES, ROOT
from timeleaf.capture import edition_folder, library_of, load_captures
from timeleaf.capture.images import MAX_BYTES, ImageStore, localise, to_webp
from timeleaf.capture.library import capture_edition
from timeleaf.capture.sanitise import clean_local, sanitise, word_count
from timeleaf.capture.sources import lesswrong_id, substack_slug
from timeleaf.fetch.http import Http
from timeleaf.models import Colophon, Edition, Item, Section

CAPTURE = FIXTURES / "capture"
NOW = dt.datetime(2026, 11, 27, 7, 0, tzinfo=dt.UTC)
CDN = (
    "substackcdn.com/image/fetch/f_auto/"
    "https%3A%2F%2Fsubstack-post-media.s3.amazonaws.com%2Fpublic%2Fimages%2Fleeks_1200x800.png"
)

LW_RESPONSE = {
    "data": {
        "post": {
            "result": {
                "title": "A Made-Up LessWrong Post",
                "postedAt": "2026-11-23T10:00:00.000Z",
                "pageUrl": "https://www.lesswrong.com/posts/AbCdEfGh12345678/a-made-up-post",
                "user": {"displayName": "Cy Example"},
                "coauthors": [{"displayName": "Di Example"}],
                "contents": {
                    "html": "<p>"
                    + " ".join(["An invented LessWrong post about calibration and gardens."] * 8)
                    + "</p><p>Second paragraph.</p>"
                },
            }
        }
    }
}


def png(width: int = 40, height: int = 20, *, mode: str = "RGB", exif: bool = False) -> bytes:
    im = Image.new(mode, (width, height), "red" if mode == "RGB" else None)
    out = io.BytesIO()
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "Secret Camera Maker"  # Make
        ex[0x0112] = 1  # Orientation
        im.save(out, "PNG", exif=ex)
    else:
        im.save(out, "PNG")
    return out.getvalue()


Route = tuple[int, str, Any]  # status, content type, body (bytes, str or JSON-able)


def mock(routes: dict[str, Route], seen: list[str] | None = None) -> Http:
    """Keys are host + path (+ ?query). Anything else is a 404."""

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.host + request.url.raw_path.decode()
        if seen is not None:
            seen.append(key)
        if key not in routes:
            return httpx.Response(404, text="not found")
        status, ctype, body = routes[key]
        if isinstance(body, (dict, list)):
            return httpx.Response(status, json=body)
        content = body.encode() if isinstance(body, str) else body
        return httpx.Response(status, headers={"content-type": ctype}, content=content)

    return Http(httpx.Client(transport=httpx.MockTransport(handler)), min_interval=0, sleep=lambda _s: None)


def routes() -> dict[str, Route]:
    post = json.loads((CAPTURE / "substack_post.json").read_text(encoding="utf-8"))
    paid = json.loads((CAPTURE / "substack_paid.json").read_text(encoding="utf-8"))
    return {
        "fieldnotes.example/api/v1/posts/on-small-gardens": (200, "application/json", post),
        "ada.substack.com/api/v1/posts/the-paid-one": (200, "application/json", paid),
        "www.lesswrong.com/graphql": (200, "application/json", LW_RESPONSE),
        "weeder.example/on-weeding": (
            200,
            "text/html; charset=utf-8",
            (CAPTURE / "article.html").read_text(encoding="utf-8"),
        ),
        "weeder.example/img/hoe.png": (200, "image/png", png(1600, 800, exif=True)),
        CDN: (200, "image/png", png(80, 40)),
        "substack-post-media.s3.amazonaws.com/public/images/cover.png": (200, "image/png", png(30, 30)),
        "notes.example/a-pdf": (200, "application/pdf", b"%PDF-1.4"),
        "short.example/p/tiny": (200, "text/html", "<html><body><p>Too short.</p></body></html>"),
    }


def edition(*urls: str | None) -> Edition:
    items = [
        Item(kind="essay", kicker="K", title=f"Item {k}", url=u, body="Our summary.", why="Because.")
        for k, u in enumerate(urls, 1)
    ]
    return Edition(
        number=1,
        date=dt.date(2026, 11, 27),
        range="20–27 November 2026",
        lede="An invented week.",
        sections=[Section(id="s", title="Garden desk", note="n", items=items)],
        colophon=Colophon(checked="c", blind="b"),
    )


URLS = (
    "https://fieldnotes.example/p/on-small-gardens",  # 1 Substack on its own domain
    "https://ada.substack.com/p/the-paid-one",  # 2 paywalled
    "https://www.lesswrong.com/posts/AbCdEfGh12345678/a-made-up-post",  # 3 LessWrong
    "https://weeder.example/on-weeding",  # 4 any other page
    "https://gone.example/missing",  # 5 404
    "https://fieldnotes.example/p/on-small-gardens",  # 6 the same piece again
    None,  # 7 no link: nothing to capture
    "https://notes.example/a-pdf",  # 8 not a web page
    "https://short.example/p/tiny",  # 9 too little text (not a Substack, so the page is tried)
)


@pytest.fixture
def captured(tmp_path: Path) -> tuple[Path, list[Any], list[str]]:
    seen: list[str] = []
    folder = tmp_path / "library/2026-11-27"
    caps = capture_edition(edition(*URLS), folder, mock(routes(), seen), now=NOW)
    return folder, caps, seen


# --------------------------------------------------------------------------- sanitiser


def test_hostile_html_comes_out_inert() -> None:
    """Scripts, handlers, javascript: links, styles, iframes, svg and friends must all be gone."""
    dirty = (CAPTURE / "hostile.html").read_text(encoding="utf-8")
    out = sanitise(dirty, "https://host.example/p/post")
    # the only "script" left is escaped text inside an alt attribute, checked separately below
    low = out.replace('alt="x&gt;&lt;script&gt;alert(1)&lt;/script&gt;"', 'alt=""').lower()
    for bad in (
        "<script",
        "alert(",
        "steal(",
        "javascript:",
        "vbscript:",
        "data:",
        "style=",
        "class=",
        "id=",
        "onerror",
        "onclick",
        "onload",
        "<iframe",
        "srcdoc",
        "<svg",
        "<math",
        "<object",
        "<embed",
        "<form",
        "<input",
        "<button",
        "<style",
        "<link",
        "<meta",
        "<base",
        "<details",
        "<h1",
        "target=",
        "title=",
        "lang=",
        "dir=",
        "xlink",
    ):
        assert bad not in low, f"{bad!r} survived: {out}"
    assert not re.search(r"(src|action|data)=\"[^\"]*evil", low)  # an embed may only become a link
    tags = set(re.findall(r"<([a-z0-9]+)", low))
    assert tags <= {"h2", "p", "b", "img", "a", "table", "tbody", "tr", "td", "sup", "em", "strong"}, tags
    # every surviving link is http(s), absolute, and opens without a referrer or opener
    for a in re.findall(r"<a\b[^>]*>", out):
        assert 'rel="noopener noreferrer"' in a
        href = re.search(r'href="([^"]*)"', a)
        assert href is None or href.group(1).startswith(("https://", "http://"))
    assert '<a href="https://ok.example/page" rel="noopener noreferrer">' in out
    # a refused address leaves only the words
    assert '<a rel="noopener noreferrer">' not in out and "\na javascript link\n" in out
    assert 'href="https://host.example/relative/path"' in out
    # embeds become a plain line with a link; the h1 becomes an h2; footnote markers stay as numbers
    assert "Embedded post: <a" in out and "https://www.youtube.com/embed/abcdefghijk" in out
    assert "https://x.com/someone/status/123" in out
    assert "<h2>A headline that is an h1</h2>" in out
    assert "<sup>1</sup>" in out and "same-page link" in out and "#top" not in out
    # images: only http(s) sources and allowed attributes
    assert re.findall(r"<img[^>]*>", out) == [
        '<img src="https://cdn.example/a.png" alt="A picture">',
        '<img src="https://cdn.example/b.png" alt="x&gt;<script>alert(1)</script>">'.replace(
            "<script>alert(1)</script>", "&lt;script&gt;alert(1)&lt;/script&gt;"
        ),
        '<img src="https://cdn.example/c.png" alt="srcset">',
    ]
    for words in ("an entity-prefixed link", "a space-prefixed link", "a tab-split link", "a decimal-entity"):
        assert f"\n{words}" in out, words  # the words stay, the javascript: address does not
    assert 'href="https://evil.example/path"' in out  # protocol-relative: an ordinary https link
    assert "A note whose class merely contains the letters." in out  # not mistaken for an embed
    # a second pass changes nothing, and the local pass refuses remote images
    assert sanitise(out, "https://host.example/") == out
    assert "<img" not in clean_local(out)


def test_clean_local_keeps_only_library_images() -> None:
    html = (
        '<p><img src="3-1.webp" alt="ok" width="10" height="5"><img src="3-cover.webp" alt="">'
        '<img src="../../secret.webp"><img src="https://cdn.example/x.webp"><img src="3-1.webp.js">'
        '<a href="/read/2026-11-27/2/">internal</a> <a href="https://ok.example/">out</a></p>'
    )
    out = clean_local(html)
    assert re.findall(r'src="([^"]+)"', out) == ["3-1.webp", "3-cover.webp"]
    assert 'href="/read' not in out and 'href="https://ok.example/"' in out


def test_word_count() -> None:
    assert word_count("<p>One <b>two</b>&nbsp;three</p><p>four</p>") == 4
    assert word_count("") == 0


def test_cover_is_recognised_in_the_text_even_through_the_image_proxy() -> None:
    from timeleaf.capture.library import _same_picture

    raw = "https://substack-post-media.s3.amazonaws.com/public/images/abc_1266x692.jpeg"
    proxied = "https://substackcdn.com/image/fetch/$s_!x!,f_auto/" + raw.replace(":", "%3A").replace(
        "/", "%2F"
    )
    body = "https://substackcdn.com/image/fetch/$s_!x!,w_1456/" + raw.replace(":", "%3A").replace("/", "%2F")
    assert _same_picture(raw, body) and _same_picture(proxied, body)
    assert not _same_picture(raw.replace("abc", "other"), body)


def test_url_shapes() -> None:
    assert substack_slug("https://www.astralcodexten.com/p/anima-bicameral") == "anima-bicameral"
    assert substack_slug("https://x.substack.com/p/a-b-c/") == "a-b-c"
    assert substack_slug("https://x.example/posts/a") is None
    assert substack_slug("https://x.substack.com/p/a/comments") is None
    assert lesswrong_id("https://www.lesswrong.com/posts/nWRps3zxN7isngSsT/joseph") == "nWRps3zxN7isngSsT"
    assert lesswrong_id("https://lesswrong.com/posts/nWRps3zxN7isngSsT") == "nWRps3zxN7isngSsT"
    assert lesswrong_id("https://example.com/posts/nWRps3zxN7isngSsT/x") is None


# --------------------------------------------------------------------------- pictures


def test_to_webp_resizes_and_strips_metadata() -> None:
    got = to_webp(png(2400, 600, exif=True))
    assert got is not None
    data, w, h = got
    assert (w, h) == (1200, 300)
    with Image.open(io.BytesIO(data)) as im:
        assert im.format == "WEBP" and im.size == (1200, 300)
        assert not im.getexif() and "exif" not in im.info and "xmp" not in im.info
    assert b"Secret Camera Maker" not in data


def test_to_webp_modes_and_refusals() -> None:
    small = to_webp(png(10, 10))
    assert small is not None and small[1:] == (10, 10)
    # palette with transparency, greyscale, CMYK
    p = Image.new("P", (8, 8))
    p.info["transparency"] = 0
    for im in (p, Image.new("L", (8, 8)), Image.new("CMYK", (8, 8))):
        buf = io.BytesIO()
        im.save(buf, "PNG" if im.mode != "CMYK" else "JPEG")
        assert to_webp(buf.getvalue()) is not None, im.mode
    assert to_webp(b"not an image") is None
    assert to_webp(b"<svg xmlns='http://www.w3.org/2000/svg'/>") is None
    huge = io.BytesIO()
    Image.new("1", (8000, 6000)).save(huge, "PNG")  # 48 megapixels: refused before decoding
    assert to_webp(huge.getvalue()) is None


def test_localise_skips_bad_pictures_and_caps_the_count(tmp_path: Path) -> None:
    big = b"\x89PNG" + b"\0" * (MAX_BYTES + 1)
    r: dict[str, Route] = {
        "a.example/1.png": (200, "image/png", png()),
        "a.example/2.png": (200, "image/png", png(50, 50)),
        "a.example/page.png": (200, "text/html", "<html></html>"),
        "a.example/big.png": (200, "image/png", big),
        "a.example/bad.png": (200, "image/png", b"garbage"),
        "a.example/vector.svg": (200, "image/svg+xml", "<svg/>"),
    }
    html = "".join(
        f'<p><img src="https://a.example/{n}" alt="{n}"></p>'
        for n in ("1.png", "page.png", "big.png", "bad.png", "vector.svg", "missing.png", "1.png", "2.png")
    )
    store = ImageStore(mock(r), tmp_path)
    out, images = localise(html, 7, store, max_images=2)
    assert [i.file for i in images] == ["7-1.webp", "7-2.webp"]
    assert [i.alt for i in images] == ["1.png", "1.png"]  # the same picture twice, downloaded once
    assert re.findall(r'<img src="([^"]+)"', out) == ["7-1.webp", "7-2.webp"]
    assert "https://" not in out and 'width="40" height="20"' in out
    assert sorted(p.name for p in tmp_path.iterdir()) == ["7-1.webp", "7-2.webp"]
    assert localise("<p>no pictures</p>", 1, store) == ("<p>no pictures</p>", [])


def test_streamed_picture_over_the_limit_is_abandoned(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        chunks = (b"\0" * (1024 * 1024) for _ in range(12))  # no content-length: streamed
        return httpx.Response(200, headers={"content-type": "image/png"}, content=chunks)

    http = Http(httpx.Client(transport=httpx.MockTransport(handler)), min_interval=0, sleep=lambda _s: None)
    assert http.get("https://a.example/x.png", max_bytes=MAX_BYTES) is None
    assert http.health.failed == ["https://a.example/x.png (too large)"]


def test_http_get_retries_and_falls_back(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers["user-agent"][:8])
        if len(calls) == 1:
            return httpx.Response(403)
        if len(calls) == 2:
            return httpx.Response(503)
        if len(calls) == 3:
            raise httpx.ConnectError("boom")
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<p>hi</p>")

    http = Http(
        httpx.Client(transport=httpx.MockTransport(handler)), retries=4, min_interval=0, sleep=lambda _s: None
    )
    got = http.get("https://a.example/")
    assert got is not None and got.content == b"<p>hi</p>" and got.mime == "text/html"
    assert calls[0] == "timeleaf" and calls[1] == "Mozilla/" and http.health.user_agent_fallback
    assert http.get("https://a.example/") is not None
    http = Http(
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))),
        retries=2,
        min_interval=0,
        sleep=lambda _s: None,
    )
    assert http.get("https://a.example/") is None and http.health.failed == ["https://a.example/ (HTTP 503)"]


# --------------------------------------------------------------------------- the library


def test_capture_edition(captured: tuple[Path, list[Any], list[str]]) -> None:
    folder, caps, _ = captured
    by_n = {c.n: c for c in caps}
    assert sorted(by_n) == [1, 2, 3, 4, 5, 6, 8, 9]  # item 7 has no link
    assert sorted(p.name for p in folder.glob("*.json")) == [f"{n}.json" for n in (1, 2, 3, 4, 5, 6, 8, 9)]
    assert load_captures(folder) == by_n

    s = by_n[1]
    assert (s.status, s.via, s.title, s.subtitle) == (
        "ok",
        "substack",
        "On Small Gardens",
        "What a polytunnel taught me about patience",
    )
    assert (s.authors, s.date, s.publication, s.paywalled) == (
        ["Ada Example"],
        "2026-11-24",
        "Field Notes",
        False,
    )
    assert [i.file for i in s.images] == ["1-1.webp"] and s.images[0].alt == "A bed of leeks"
    assert s.cover is None  # the cover is the first picture already
    assert "<h2>Patience</h2>" in s.html and "<figcaption>Leeks, in November.</figcaption>" in s.html
    assert '<img src="1-1.webp" width="80" height="40" alt="A bed of leeks">' in s.html
    assert 'Embedded post: <a href="https://www.youtube.com/watch?v=dQw4w9WgXcQ"' in s.html
    assert "Subscribe now" not in s.html and "<sup>1</sup>" in s.html
    assert s.words > 40

    paid = by_n[2]
    assert paid.status == "ok" and paid.paywalled and paid.publication == "Ada's Allotment"
    assert paid.cover is not None and paid.cover.file == "2-cover.webp" and paid.words < 40

    lw = by_n[3]
    assert (lw.via, lw.publication, lw.authors, lw.date) == (
        "lesswrong",
        "LessWrong",
        ["Cy Example", "Di Example"],
        "2026-11-23",
    )

    web = by_n[4]
    assert (web.via, web.title, web.authors, web.publication, web.date) == (
        "web",
        "On Weeding",
        ["Bo Example"],
        "The Weeder",
        "2026-11-20",
    )
    assert web.images[0].width == 1200 and web.images[0].alt == "A hoe against a wall"
    assert "window.tracker" not in web.html and "Copyright" not in web.html

    assert (by_n[5].status, by_n[5].reason) == ("failed", "the page did not load")
    assert by_n[6].status == "ok" and by_n[6].html == s.html.replace("1-1.webp", "6-1.webp")
    assert by_n[8].reason == "not a web page (application/pdf)"
    assert by_n[9].reason == "no article text found on the page"
    files = {p.name for p in folder.glob("*.webp")}
    assert files == {"1-1.webp", "2-cover.webp", "4-1.webp", "6-1.webp"}


def test_the_same_piece_is_fetched_once(captured: tuple[Path, list[Any], list[str]]) -> None:
    _, _, seen = captured
    assert seen.count("fieldnotes.example/api/v1/posts/on-small-gardens") == 1
    assert seen.count(CDN) == 1


def test_capture_keeps_what_it_has_unless_forced(
    captured: tuple[Path, list[Any], list[str]],
) -> None:
    folder, _, _ = captured
    seen: list[str] = []
    again = capture_edition(edition(*URLS), folder, mock(routes(), seen), now=NOW)
    assert {c.n for c in again if c.status == "ok"} == {1, 2, 3, 4, 6}
    # only the failures are tried again
    assert "fieldnotes.example/api/v1/posts/on-small-gardens" not in seen
    assert "gone.example/missing" in seen
    seen.clear()
    capture_edition(edition(*URLS), folder, mock(routes(), seen), now=NOW, force=True)
    assert "fieldnotes.example/api/v1/posts/on-small-gardens" in seen


def test_substack_falls_back_to_the_page_and_reports_too_little_text(tmp_path: Path) -> None:
    short = {"blog.example/api/v1/posts/x": (200, "application/json", {"post": {"body_html": "<p>Hi.</p>"}})}
    empty = {"blog.example/api/v1/posts/x": (200, "application/json", {"truncated_body_text": " "})}
    teaser = {
        "blog.example/api/v1/posts/x": (
            200,
            "application/json",
            {"audience": "only_paid", "truncated_body_text": "Just <the> teaser."},
        )
    }
    url = "https://blog.example/p/x"
    caps = capture_edition(edition(url), tmp_path / "a", mock(short), now=NOW)
    assert (caps[0].status, caps[0].via, caps[0].reason) == ("failed", "substack", "too little text")
    caps = capture_edition(edition(url), tmp_path / "b", mock(empty), now=NOW)
    assert caps[0].reason == "the page did not load"  # no Substack body, so the page was tried
    caps = capture_edition(edition(url), tmp_path / "c", mock(teaser), now=NOW)
    assert caps[0].status == "ok" and caps[0].paywalled and caps[0].html == "<p>Just &lt;the&gt; teaser.</p>"


def test_lesswrong_without_a_body_falls_back(tmp_path: Path) -> None:
    r: dict[str, Route] = {"www.lesswrong.com/graphql": (200, "application/json", {"data": {"post": None}})}
    url = "https://www.lesswrong.com/posts/AbCdEfGh12345678/x"
    caps = capture_edition(edition(url), tmp_path, mock(r), now=NOW)
    assert caps[0].status == "failed" and caps[0].reason == "the page did not load"
    r["www.lesswrong.com/graphql"] = (
        200,
        "application/json",
        {"data": {"post": {"result": {"contents": {}}}}},
    )
    caps = capture_edition(edition(url), tmp_path, mock(r), now=NOW)
    assert caps[0].status == "failed"


def test_broken_library_files_count_as_missing(tmp_path: Path) -> None:
    assert load_captures(tmp_path / "nothing") == {}
    (tmp_path / "1.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "notes.json").write_text("{}", encoding="utf-8")
    (tmp_path / "2.json").write_text(
        json.dumps({"n": 3, "url": "https://a.example/", "status": "failed", "captured": NOW.isoformat()}),
        encoding="utf-8",
    )
    assert load_captures(tmp_path) == {}


# --------------------------------------------------------------------------- robustness and safety


def test_malformed_urls_never_raise(tmp_path: Path) -> None:
    from timeleaf.capture.sanitise import is_http

    assert not is_http("http://[") and not is_http("https://a:99999/x.png") and not is_http("https:///x")
    http = mock({})
    assert http.get("http://[") is None and http.json("http://[") is None
    body = (
        '<p>Words.</p><div class="tweet" data-url="http://["><p>t</p></div>'
        '<p><img src="https://a:99999/x.png" alt="bad port"><img src="http://[/x.png"></p>'
    )
    out = sanitise(body, "https://h.example/")
    assert "Embedded post" not in out and "<img" not in out
    assert localise('<p><img src="https://a:99999/x.png"></p>', 1, ImageStore(http, tmp_path)) == (
        "<p></p>",
        [],
    )


def test_one_bad_item_never_stops_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from timeleaf.capture import library

    real = library.build_capture

    def flaky(raw: Any, n: int, *args: Any, **kw: Any) -> Any:
        if n == 1:
            raise RuntimeError("secret detail that must not be logged")
        return real(raw, n, *args, **kw)

    monkeypatch.setattr(library, "build_capture", flaky)
    caps = capture_edition(edition(URLS[0], URLS[3]), tmp_path, mock(routes()), now=NOW)
    assert (caps[0].status, caps[0].reason) == ("failed", "RuntimeError")
    assert caps[1].status == "ok"
    assert not list(tmp_path.glob(".new-*"))


def test_force_never_loses_a_good_capture(captured: tuple[Path, list[Any], list[str]]) -> None:
    folder, caps, _ = captured
    before = (folder / "1.json").read_text(encoding="utf-8")
    again = capture_edition(edition(*URLS), folder, mock({}), now=NOW, force=True)  # every request fails
    assert again[0] == caps[0] and (folder / "1.json").read_text(encoding="utf-8") == before
    assert (folder / "1-1.webp").is_file() and (folder / "4-1.webp").is_file()
    assert not list(folder.glob(".new-*"))


def test_no_browser_user_agent_when_asked() -> None:
    agents: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        agents.append(request.headers["user-agent"])
        return httpx.Response(403)

    http = Http(
        httpx.Client(transport=httpx.MockTransport(handler)),
        min_interval=0,
        sleep=lambda _s: None,
        ua_fallback=False,
    )
    assert http.get("https://a.example/") is None and http.json("https://a.example/") is None
    assert len(agents) == 2 and all(a.startswith("timeleaf/") for a in agents)
    assert not http.health.user_agent_fallback


def _guarded(handler: Callable[[httpx.Request], httpx.Response]) -> Http:
    from timeleaf.fetch.http import guard_public

    client = httpx.Client(
        transport=httpx.MockTransport(handler), follow_redirects=True, event_hooks={"request": [guard_public]}
    )
    return Http(client, min_interval=0, sleep=lambda _s: None, ua_fallback=False)


def test_ssrf_guard_refuses_private_addresses_and_odd_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    names = {"pub.example": "93.184.216.34", "inside.example": "10.0.0.5"}

    def fake_getaddrinfo(host: str, *_a: Any, **_k: Any) -> list[Any]:
        if host not in names:
            raise socket.gaierror("unknown")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (names[host], 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    reached: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        reached.append(str(request.url))
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"ok")

    http = _guarded(handler)
    for url in (
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://inside.example/",
        "http://nowhere.example/",
        "https://pub.example:8443/",
        "https://pub.example/redirect",  # the redirect hop is checked too
    ):
        assert http.get(url) is None, url
    assert reached == ["https://pub.example/redirect"]
    assert all(f.endswith("(refused address)") for f in http.health.failed)
    got = http.get("https://pub.example/ok")
    assert got is not None and got.content == b"ok"


def test_pictures_have_one_try_a_deadline_and_failing_hosts_are_skipped(tmp_path: Path) -> None:
    from timeleaf.fetch.http import public_client

    assert public_client().event_hooks["request"]
    seen: list[str] = []
    store = ImageStore(mock({}, seen), tmp_path)
    for k in range(4):
        assert store.save(f"https://down.example/{k}.png", f"1-{k + 1}.webp") is None
    assert seen == ["down.example/0.png", "down.example/1.png"]

    def slow(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/png"}, content=iter([b"a", b"b"]))

    http = Http(httpx.Client(transport=httpx.MockTransport(slow)), min_interval=0, sleep=lambda _s: None)
    assert http.get("https://a.example/x.png", seconds=-1) is None
    assert http.health.failed == ["https://a.example/x.png (too slow)"]


def test_only_common_picture_formats_are_decoded() -> None:
    eps = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\nshowpage\n"
    assert to_webp(eps) is None
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "BMP")
    assert to_webp(buf.getvalue()) is None
    gif = io.BytesIO()
    Image.new("P", (4, 4)).save(gif, "GIF")
    assert to_webp(gif.getvalue()) is not None


# --------------------------------------------------------------------------- command line


def test_capture_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from timeleaf.cli import app
    from timeleaf.fetch import http as http_mod

    readers = tmp_path / "readers"
    (readers / "juniper/editions").mkdir(parents=True)
    for f in ("reader.json", "sources.json", "profile.md"):
        (readers / "juniper" / f).write_text(
            (FIXTURES / "readers/juniper" / f).read_text(encoding="utf-8"), encoding="utf-8"
        )
    site = str(ROOT / "config/site.json")
    args = ["--readers", str(readers), "--site", site]
    factory: Callable[..., Http] = lambda *_a, **_kw: mock(routes())  # noqa: E731
    monkeypatch.setattr(http_mod, "Http", factory)

    r = CliRunner().invoke(app, ["capture", *args])
    assert r.exit_code == 1 and "no editions to capture" in r.output

    e = edition(*URLS)
    (readers / "juniper/editions/2026-11-27.json").write_text(e.model_dump_json(), encoding="utf-8")
    r = CliRunner().invoke(app, ["capture", *args])
    assert r.exit_code == 0, r.output
    assert "item 1: ok via substack" in r.output and "item 2: ok via substack" in r.output
    assert "(free part only)" in r.output and "item 5: failed (the page did not load)" in r.output
    assert "Captured 5 of 8 item(s) of edition 1" in r.output
    # titles and addresses never reach the log: workflow logs of a public repository are public
    assert "On Small Gardens" not in r.output and "fieldnotes" not in r.output
    folder = edition_folder(library_of(readers / "juniper"), e)
    assert len(load_captures(folder)) == 8

    only_bad = edition("https://gone.example/a")
    path = tmp_path / "bad.json"
    path.write_text(only_bad.model_dump_json(), encoding="utf-8")
    r = CliRunner().invoke(app, ["capture", str(path), "--force", *args])
    assert r.exit_code == 1 and "Captured 0 of 1" in r.output


def test_library_is_git_ignored() -> None:
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "**/library/" in ignore.splitlines()
    assert "_private/" in ignore.splitlines()
