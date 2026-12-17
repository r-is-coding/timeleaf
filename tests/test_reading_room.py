"""The private build's reading room, and the guarantee that the public build never contains it.

The library here is invented (an article about gardens laid over edition 1's real item list).
"""

from __future__ import annotations

import datetime as dt
import io
import os
import re
import shutil
from pathlib import Path

import pytest
from PIL import Image
from typer.testing import CliRunner

from tests.conftest import READERS, ROOT
from timeleaf import readers as rd
from timeleaf.build.render import SiteConfig, build
from timeleaf.capture.images import to_webp
from timeleaf.cli import app
from timeleaf.models import Capture, Edition, LibraryImage

EDITIONS = READERS / "richard/editions"
GOLDEN_READ = Path(__file__).parent / "golden" / "read-2026-11-27-1.html"
NOW = dt.datetime(2026, 11, 27, 7, 0, tzinfo=dt.UTC)
SECRET = "The polytunnel hums at night like a sleeping animal"  # only ever in the invented capture


def webp(w: int = 60, h: int = 30) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "green").save(buf, "PNG")
    got = to_webp(buf.getvalue())
    assert got is not None
    return got[0]


def make_library(library: Path, e: Edition) -> Path:
    """Item 1 captured with a picture and a cover, 2 paywalled, 3 failed, 4 for another URL, the rest not."""
    folder = library / e.date.isoformat()
    folder.mkdir(parents=True)
    items = e.items
    (folder / "1-1.webp").write_bytes(webp())
    (folder / "1-cover.webp").write_bytes(webp(90, 30))
    caps = [
        Capture(
            n=1,
            url=items[0].url or "",
            status="ok",
            via="substack",
            captured=NOW,
            title="On Small Gardens",
            subtitle="What a polytunnel taught me",
            authors=["Ada Example"],
            date="2026-11-24",
            publication="Field Notes",
            html=(
                f"<p>{SECRET}.</p>"
                '<figure><img src="1-1.webp" width="60" height="30" alt="Leeks">'
                "<figcaption>Leeks.</figcaption></figure><h2>Soil</h2>"
                '<p>A <a href="https://compost.example/" rel="noopener noreferrer">link</a>'
                '<sup>1</sup>.</p><img src="1-2.webp" alt="missing file"><p onclick="x()">Tampered.</p>'
            ),
            cover=LibraryImage(file="1-cover.webp", source="https://cdn.example/c.png", width=90, height=30),
            images=[
                LibraryImage(
                    file="1-1.webp", source="https://cdn.example/a.png", alt="Leeks", width=60, height=30
                ),
                LibraryImage(file="1-2.webp", source="https://cdn.example/b.png", width=60, height=30),
            ],
            words=1200,
        ),
        Capture(
            n=2,
            url=items[1].url or "",
            status="ok",
            via="substack",
            captured=NOW,
            title="The Paid One",
            publication="Ada's Allotment",
            paywalled=True,
            html="<p>The free part.</p>",
            words=3,
        ),
        Capture(n=3, url=items[2].url or "", status="failed", reason="the page did not load", captured=NOW),
        Capture(n=4, url="https://elsewhere.example/p/x", status="ok", captured=NOW, html="<p>x</p>"),
        Capture(n=5, url=items[4].url or "", status="ok", captured=NOW, html="<p>Five.</p>", words=4600),
    ]
    for c in caps:
        (folder / f"{c.n}.json").write_text(c.model_dump_json(), encoding="utf-8")
    return folder


@pytest.fixture
def site() -> SiteConfig:
    return SiteConfig.model_validate_json((ROOT / "config/site.json").read_text(encoding="utf-8"))


@pytest.fixture
def edition1() -> Edition:
    return Edition.model_validate_json((EDITIONS / "2026-11-27.json").read_text(encoding="utf-8"))


@pytest.fixture
def private(tmp_path: Path, site: SiteConfig, edition1: Edition) -> Path:
    make_library(tmp_path / "library", edition1)
    out = tmp_path / "_private"
    place = rd.load(READERS, "richard").reader.place
    # only edition 1, so later editions in the repository do not change what the home page shows
    editions = tmp_path / "editions"
    editions.mkdir()
    (editions / "2026-11-27.json").write_bytes((EDITIONS / "2026-11-27.json").read_bytes())
    build(editions, out, site, paper_name="The Loop", library=tmp_path / "library", place=place)
    return out


def page(out: Path, n: int) -> str:
    return (out / f"read/2026-11-27/{n}/index.html").read_text(encoding="utf-8")


def test_reading_room_page(private: Path, edition1: Edition) -> None:
    html = page(private, 1)
    item = edition1.items[0]
    assert html.count("<h1") == 1 and '<h1 class="read-title">On Small Gardens</h1>' in html
    # above the article: where you are, measured from the captured text (1,200 words), and the way back
    assert '<p class="where">Front page · 1 of 17 · 6 min</p>' in html
    assert '<a href="/editions/2026-11-27/#index">Index</a>' in html
    assert html.index('class="strip"') < html.index("<article") < html.index('class="prose"')
    assert "<svg" not in html and "<path" not in html  # in words, not drawn (proposal 0008)
    assert f'<p class="kicker">{item.kicker}</p>' in html
    assert '<p class="meta">Ada Example · Field Notes · 24 November 2026</p>' in html
    assert "<b>Why it is here</b>" in html and SECRET in html
    assert '<figure class="cover"><img src="1-cover.webp"' in html
    assert '<img src="1-1.webp" width="60" height="30" alt="Leeks">' in html
    assert "1-2.webp" not in html and "onclick" not in html  # missing picture dropped; re-sanitised
    assert 'Original on <a href="https://lesswrong.com' not in html
    assert f'Original on <a href="{item.url}">lesswrong.com</a>' in html
    assert "paying subscribers" not in html
    assert 'href="/read/2026-11-27/2/" rel="next"' in html and 'rel="prev"' not in html
    assert f'<span class="k">Next · {edition1.items[1].mins} min</span>' in html
    assert f'<span class="t">{edition1.items[1].title}</span>' in html
    assert re.search(r'<p class="left">16 pieces left · about \d+ h( \d+ min)?</p>', html)
    assert 'href="/editions/2026-11-27/#index"' in html
    assert '<link rel="stylesheet" href="/static/read.css?v=' in html
    assert '<meta name="robots" content="noindex, nofollow">' in html
    assert (private / "read/2026-11-27/1/1-1.webp").is_file()
    assert (private / "read/2026-11-27/1/1-cover.webp").is_file()
    assert not (private / "read/2026-11-27/1/1-2.webp").exists()


def test_paywalled_failed_and_uncaptured_pages(private: Path, edition1: Edition) -> None:
    paid = page(private, 2)
    # a paid piece's capture is only its free part: its length is the one the source gave
    assert '<p class="meta">Ada&#39;s Allotment</p>' in paid
    assert f'<p class="where">Front page · 2 of 17 · {edition1.items[1].mins} min</p>' in paid
    assert '<span class="k">Previous · 6 min</span>' in paid
    five = edition1.items[4]  # no author or publication captured: the paper's own source line
    assert f'<p class="meta">{five.source}</p>' in page(private, 5)
    assert '<p class="where">Front page · 5 of 17 · 20 min</p>' in page(private, 5)  # 4,600 words
    assert "The rest is for paying subscribers of Ada&#39;s Allotment." in paid
    assert 'rel="prev"' in paid and 'rel="next"' in paid
    failed = page(private, 3)
    item = edition1.items[2]
    assert "could not be brought into The Loop (the page did not load)" in failed
    assert f'<a href="{item.url}">Read it on' in failed and item.body[:60] in failed
    other = page(private, 4)  # captured for a different URL: treated as not captured
    assert "(not captured)" in other and "<p>x</p>" not in other
    assert "(not captured)" in page(private, 17)
    last = page(private, 17)
    assert 'rel="next"' not in last and 'rel="prev"' in last
    assert '<p class="left">That is all for this week.</p>' in last and "pieces left" not in last
    assert '<p class="where">' in last and " · 17 of 17" in last
    assert '<p class="left">1 piece left · about ' in page(private, 16)


def test_edition_links_into_the_reading_room(private: Path, edition1: Edition) -> None:
    html = (private / "editions/2026-11-27/index.html").read_text(encoding="utf-8")
    # captured: title and index line open the reading room, and the original is a secondary link
    assert '<a href="/read/2026-11-27/1/" class="in">' in html
    assert '<a href="/read/2026-11-27/2/" class="in">' in html
    assert '<li><a href="/read/2026-11-27/1/"><span class="t">' in html
    # lengths are measured from the captures: item 1 is 1,200 words, so 6 minutes, here and in the index
    assert '<p class="kicker">Start here · Movement · 6 min</p>' in html
    assert f'<a href="{edition1.items[0].url}">original</a>' in html
    # not captured: unchanged
    assert f'<a href="{edition1.items[2].url}">' in html and 'href="#item-3"' in html
    assert (private / "index.html").read_text(encoding="utf-8").count("/read/2026-11-27/") > 2
    sitemap = (private / "sitemap.xml").read_text(encoding="utf-8")
    assert "/read/" not in sitemap
    assert (private / "static/read.css").is_file()


def test_internal_links_and_assets_resolve_in_the_private_build(private: Path) -> None:
    for f in private.rglob("*.html"):
        html = f.read_text(encoding="utf-8")
        assert "style=" not in html and "<style" not in html
        assert html.count("<script") == html.count('<script src="/static/sun.js?v=') == 1
        for ref in re.findall(r'(?:href|src)="([^"]+)"', html):
            if ref.startswith(("http://", "https://", "#")):
                continue
            path = ref.split("?")[0].split("#")[0]
            target = private / path.lstrip("/") if path.startswith("/") else f.parent / path
            if path.endswith("/"):
                target = target / "index.html"
            assert target.is_file(), f"{f.relative_to(private)} -> {ref}"
        for img in re.findall(r"<img\b[^>]*>", html):
            assert 'src="http' not in img  # CSP img-src 'self' data: every picture is served from the site


def test_golden_reading_room_page(private: Path) -> None:
    """One reading-room page from the invented library. Set UPDATE_GOLDEN=1 to accept a change."""
    html = page(private, 1)
    if os.environ.get("UPDATE_GOLDEN") == "1" or not GOLDEN_READ.exists():
        GOLDEN_READ.write_text(html, encoding="utf-8", newline="\n")
    assert html == GOLDEN_READ.read_text(encoding="utf-8")


def test_public_build_never_contains_the_reading_room(tmp_path: Path, edition1: Edition) -> None:
    """Value 11: never republish others' work publicly. A library on disk must not change the public site."""
    readers = tmp_path / "readers"
    shutil.copytree(READERS / "richard", readers / "richard", ignore=shutil.ignore_patterns("library"))
    make_library(readers / "richard/library", edition1)
    args = ["--readers", str(readers), "--site", str(ROOT / "config/site.json")]

    public = tmp_path / "public"
    r = CliRunner().invoke(app, ["build", "-o", str(public), *args])
    assert r.exit_code == 0, r.output
    assert "(public build)" in r.output
    assert not (public / "read").exists()
    assert not (public / "static/read.css").exists()
    for f in public.rglob("*"):
        if f.is_file():
            assert f.suffix != ".webp", f
            if f.suffix in (".html", ".xml", ".txt", ".css"):
                text = f.read_text(encoding="utf-8")
                assert "/read/" not in text and SECRET not in text and "On Small Gardens" not in text, f
    # and byte for byte what it would be with no library at all
    bare = tmp_path / "bare"
    shutil.rmtree(readers / "richard/library")
    assert CliRunner().invoke(app, ["build", "-o", str(bare), *args]).exit_code == 0
    a = sorted(p.relative_to(public) for p in public.rglob("*"))
    assert a == sorted(p.relative_to(bare) for p in bare.rglob("*"))
    for rel in a:
        if (public / rel).is_file():
            assert (public / rel).read_bytes() == (bare / rel).read_bytes(), rel


def test_only_the_cloudflare_deploy_touches_the_private_build_or_the_library() -> None:
    """One workflow may build and deploy the reading room: deploy-cloudflare.yml, behind a login.

    It must never upload a workflow artifact or commit (tests/test_deploy_cloudflare.py has the rest).
    """
    workflows = sorted((ROOT / ".github/workflows").glob("*.y*ml"))
    assert "deploy-cloudflare.yml" in [wf.name for wf in workflows]
    for wf in workflows:
        text = wf.read_text(encoding="utf-8")
        if wf.name == "deploy-cloudflare.yml":
            assert "timeleaf build --private" in text
            for word in ("upload-artifact", "upload-pages-artifact", "git commit", "git push"):
                assert word not in text, f"{wf.name} mentions {word!r}"
            continue
        for word in ("--private", "_private", "library"):
            assert word not in text, f"{wf.name} mentions {word!r}"


def test_private_build_refuses_the_public_output_folder(tmp_path: Path) -> None:
    args = ["--readers", str(READERS), "--site", str(ROOT / "config/site.json")]
    for out in ("_site", str(tmp_path / "_site")):
        r = CliRunner().invoke(app, ["build", "--private", "-o", out, *args])
        assert r.exit_code == 2 and "never into _site" in r.output
    assert not (tmp_path / "_site").exists()


def test_private_build_command(tmp_path: Path, edition1: Edition, monkeypatch: pytest.MonkeyPatch) -> None:
    readers = tmp_path / "readers"
    shutil.copytree(READERS / "richard", readers / "richard", ignore=shutil.ignore_patterns("library"))
    make_library(readers / "richard/library", edition1)
    monkeypatch.chdir(tmp_path)
    args = ["--readers", str(readers), "--site", str(ROOT / "config/site.json")]
    r = CliRunner().invoke(app, ["build", "--private", *args])
    assert r.exit_code == 0, r.output
    assert "_private (private build, with the reading room)" in r.output
    assert SECRET in page(tmp_path / "_private", 1)
    assert not (tmp_path / "_site").exists()
