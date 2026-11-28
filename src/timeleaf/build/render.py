"""Render every edition into a static site (ADR 0001, 0002).

The build is deterministic and idempotent: same inputs, same bytes out.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, PackageLoader, StrictUndefined
from markupsafe import Markup, escape
from pydantic import BaseModel, ConfigDict

from timeleaf.capture import load_captures
from timeleaf.capture.sanitise import clean_local
from timeleaf.models import Capture, Edition, Item, Section

STATIC = Path(__file__).parent / "static"
READ_CSS = "read.css"  # reading-room styles: only in the private build
MARKER = ".timeleaf-build"
WORDS_PER_MINUTE = 230


class SiteConfig(BaseModel):
    """``config/site.json``: the site, not any one reader. The paper's name is in the reader's reader.json."""

    model_config = ConfigDict(extra="forbid")
    base_url: str
    site_name: str
    description: str
    language: str = "en"
    indexable: bool = True
    feedback_form_action: str | None = None
    primary_reader: str | None = None  # whose paper is built at the site root when there are several

    def url(self, path: str) -> str:
        return self.base_url.rstrip("/") + path


class PaperSite(SiteConfig):
    """What the templates see as ``site``: the site config plus the name of the paper being built."""

    publication: str


@dataclass(frozen=True)
class Page:
    path: str  # site path, e.g. "/editions/2026-11-27/"
    file: str  # output file relative to the build root


def edition_path(e: Edition) -> str:
    return f"/editions/{e.date.isoformat()}/"


def load_editions(directory: Path) -> list[Edition]:
    eds = [
        Edition.model_validate_json(p.read_text(encoding="utf-8")) for p in sorted(directory.glob("*.json"))
    ]
    eds.sort(key=lambda e: e.date)
    numbers = [e.number for e in eds]
    if len(set(numbers)) != len(numbers):
        raise ValueError(f"duplicate edition numbers in {directory}: {numbers}")
    return eds


@dataclass(frozen=True)
class Entry:
    """One item as the templates see it: numbered across the whole edition (docs/DESIGN.md)."""

    item: Item
    n: int  # 1-based position in the edition, for "4 of 17"
    anchor: str  # element id the front-page index jumps to
    mins: int | None  # reading time of the linked piece; None when unknown (never estimated)


@dataclass(frozen=True)
class Contents:
    """What the front-page index needs: every non-empty section with its numbered items, and the totals."""

    sections: list[tuple[Section, list[Entry]]]
    count: int
    paper_mins: int  # reading the edition itself, top to bottom
    linked_mins: int  # what is behind the links: items that have both a url and a reading time

    @property
    def entries(self) -> list[Entry]:
        return [x for _, xs in self.sections for x in xs]

    @property
    def lead(self) -> Entry | None:
        """The first item of the edition, shown on the cover; None for an edition with no items."""
        return self.sections[0][1][0] if self.sections else None

    @property
    def lead_section(self) -> Section | None:
        return self.sections[0][0] if self.sections else None


def _minutes(words: int) -> int:
    return max(1, math.ceil(words / WORDS_PER_MINUTE))


def _words(*texts: str | None) -> int:
    return sum(len(t.split()) for t in texts if t)


def contents(e: Edition) -> Contents:
    sections: list[tuple[Section, list[Entry]]] = []
    n = 0
    words = _words(e.lede)
    for s in e.sections:
        if not s.items:  # an empty section has no opener, no index entry and no number
            continue
        entries = []
        words += _words(s.title, s.note)
        for i in s.items:
            n += 1
            words += _words(i.kicker, i.title, i.body, i.why)
            entries.append(Entry(i, n, f"item-{n}", i.mins))
        sections.append((s, entries))
    linked = sum(x.mins for _, xs in sections for x in xs if x.item.url and x.mins)
    return Contents(sections, n, _minutes(words), linked)


def _duration(mins: int) -> str:
    """'40 min' below an hour; above it, rounded to five minutes: '3 h 45 min'."""
    if mins < 60:
        return f"{mins} min"
    hours, rest = divmod(5 * round(mins / 5), 60)
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def _env() -> Environment:
    env = Environment(
        loader=PackageLoader("timeleaf.build", "templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["longdate"] = lambda d: f"{d.day} {d:%B %Y}"
    env.filters["duration"] = _duration
    env.globals["contents"] = contents
    return env


def _asset_version() -> str:
    """Cache-busting token for style.css. Line endings are normalised so every OS builds the same bytes."""
    css = (STATIC / "style.css").read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(css).hexdigest()[:10]


def read_path(e: Edition, n: int) -> str:
    """The reading-room page of item ``n`` (private build only)."""
    return f"/read/{e.date.isoformat()}/{n}/"


def _read_css_version() -> str:
    css = (STATIC / READ_CSS).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(css).hexdigest()[:10]


def _host(url: str) -> str:
    host = urlsplit(url).netloc.lower()
    return host.removeprefix("www.")


def _byline(cap: Capture | None, x: Entry) -> list[str]:
    """Author · publication · date · reading time, each only when known."""
    parts: list[str] = []
    if cap and cap.status == "ok":
        if cap.authors:
            parts.append(", ".join(cap.authors))
        if cap.publication and cap.publication not in cap.authors:
            parts.append(cap.publication)
        if not parts and x.item.source:  # the source said nothing about who wrote it
            parts.append(x.item.source)
        if cap.date:
            try:
                d = dt.date.fromisoformat(cap.date[:10])
                parts.append(f"{d.day} {d:%B %Y}")
            except ValueError:
                parts.append(cap.date)
    elif x.item.source:
        parts.append(x.item.source)
    mins = x.mins or (_minutes(cap.words) if cap and cap.status == "ok" and cap.words else None)
    if mins:
        parts.append(f"{mins} min read")
    return parts


def _page_html(cap: Capture, folder: Path) -> tuple[str, list[str]]:
    """The capture's HTML ready for its page, and the picture files to copy next to it.

    It is sanitised again (defence in depth: the library is a folder of files anyone with access could
    edit), and pictures whose file is missing are left out.
    """
    files = [i.file for i in ([cap.cover] if cap.cover else []) + cap.images]
    present = [f for f in files if (folder / f).is_file()]
    html = cap.html
    for f in set(files) - set(present):
        html = re.sub(rf'<img\b[^>]*\bsrc="{re.escape(f)}"[^>]*>', "", html)
    return clean_local(html), present


def _write_reading_room(e: Edition, library: Path, out: Path, write: Callable[..., None]) -> dict[int, str]:
    """Write ``/read/<date>/<n>/`` for every linked item of ``e``; return the items whose text was captured.

    An item whose capture failed, or that was never captured, still gets a page (so previous / next
    walks the whole edition), with the paper's own summary and a clear link out.
    """
    folder = library / e.date.isoformat()
    caps = load_captures(folder)
    c = contents(e)
    section_of = {x.n: s for s, xs in c.sections for x in xs}
    linked = [x for x in c.entries if x.item.url]
    captured: dict[int, str] = {}
    for k, x in enumerate(linked):
        cap = caps.get(x.n)
        if cap is not None and cap.url != x.item.url:
            cap = None  # the edition was edited after the capture: this text is for another piece
        ok = cap is not None and cap.status == "ok"
        html, files = _page_html(cap, folder) if cap is not None and ok else ("", [])
        path = read_path(e, x.n)
        target = out / path.strip("/")
        for f in files:
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / f, target / f)
        write(
            f"{path.strip('/')}/index.html",
            "read.html.j2",
            path,
            e=e,
            x=x,
            s=section_of[x.n],
            c=c,
            cap=cap if ok else None,
            title=(cap.title if cap and ok and cap.title else None) or x.item.title,
            reason=None if ok else (cap.reason if cap else "not captured"),
            cover=cap.cover if cap and ok and cap.cover and cap.cover.file in files else None,
            body=Markup(html),  # noqa: S704 - sanitised by clean_local just above
            byline=_byline(cap if ok else None, x),
            host=_host(x.item.url or ""),
            prev=linked[k - 1] if k > 0 else None,
            next=linked[k + 1] if k + 1 < len(linked) else None,
            read_path=read_path,
            canonical=None,
        )
        if ok:
            captured[x.n] = path
    return captured


def _feed_html(e: Edition) -> str:
    parts = [f"<p>{escape(e.lede)}</p>"]
    for s in e.sections:
        parts.append(f"<h3>{escape(s.title)}</h3><ul>")
        for i in s.items:
            title = f'<a href="{escape(i.url)}">{escape(i.title)}</a>' if i.url else escape(i.title)
            parts.append(f"<li>{title}</li>")
        parts.append("</ul>")
    return "".join(parts)


def _prepare_out(out: Path) -> None:
    """Only ever delete a directory this tool created."""
    if out.exists():
        if any(out.iterdir()) and not (out / MARKER).exists():
            raise FileExistsError(
                f"{out} is not empty and was not created by `timeleaf build`; refusing to clear it"
            )
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / MARKER).write_text("generated by timeleaf build; safe to delete\n", encoding="utf-8")


def build(
    editions_dir: Path,
    out: Path,
    site: SiteConfig,
    today: dt.date | None = None,
    *,
    paper_name: str,
    library: Path | None = None,
) -> list[Page]:
    """Render one reader's paper at the root of ``out``. Only that reader's editions are read.

    ``library`` makes this the **private build** (docs/adr/0005-private-reading-room.md): every linked
    item gets a reading-room page at ``/read/<date>/<n>/`` with the captured full text, and titles link
    there. Without it (the public build) the library is never read and the output is exactly the public
    paper: outbound links, no captured text.
    """
    editions = load_editions(editions_dir)
    if not editions:
        raise ValueError(f"no editions in {editions_dir}")
    private = library is not None
    data = site.model_dump()
    if private:
        data["indexable"] = False  # a private paper is never for search engines
    site = PaperSite(**data, publication=paper_name)
    env = _env()
    _prepare_out(out)
    shutil.copytree(STATIC, out / "static", ignore=None if private else shutil.ignore_patterns(READ_CSS))
    ver = _asset_version()
    latest = editions[-1]
    common: dict[str, object] = {"site": site, "v": ver, "latest": latest, "edition_path": edition_path}
    common["private"] = private
    if private:
        common["rv"] = _read_css_version()
    pages: list[Page] = []
    reads: dict[dt.date, dict[int, str]] = {e.date: {} for e in editions}  # edition -> item -> page

    def write(file: str, template: str, path: str | None, **ctx: object) -> None:
        target = out / file
        target.parent.mkdir(parents=True, exist_ok=True)
        html = env.get_template(template).render(**common, page_path=path, **ctx)
        target.write_text(html, encoding="utf-8", newline="\n")
        if path is not None:
            pages.append(Page(path, file))

    if library is not None:
        for e in editions:
            reads[e.date] = _write_reading_room(e, library, out, write)

    for idx, e in enumerate(editions):
        prev = editions[idx - 1] if idx > 0 else None
        nxt = editions[idx + 1] if idx + 1 < len(editions) else None
        write(
            f"editions/{e.date.isoformat()}/index.html",
            "edition.html.j2",
            edition_path(e),
            e=e,
            prev=prev,
            next=nxt,
            canonical=site.url(edition_path(e)),
            read=reads[e.date],
        )
    write(
        "index.html",
        "edition.html.j2",
        "/",
        e=latest,
        prev=editions[-2] if len(editions) > 1 else None,
        next=None,
        canonical=site.url(edition_path(latest)),
        read=reads[latest.date],
    )
    write(
        "archive/index.html",
        "archive.html.j2",
        "/archive/",
        editions=list(reversed(editions)),
        canonical=site.url("/archive/"),
    )
    write("about/index.html", "about.html.j2", "/about/", canonical=site.url("/about/"))
    write("404.html", "404.html.j2", None, canonical=None)
    feed = [(e, _feed_html(e)) for e in reversed(editions[-20:])]
    write("feed.xml", "feed.xml.j2", None, entries=feed)
    sitemap = [p for p in pages if p.path != "/" and not p.path.startswith("/read/")]
    write("sitemap.xml", "sitemap.xml.j2", None, pages=sitemap, lastmod=latest.date)
    write("robots.txt", "robots.txt.j2", None)
    return pages
