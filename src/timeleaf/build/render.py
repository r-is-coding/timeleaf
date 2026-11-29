"""Render every edition into a static site (ADR 0001, 0002).

The build is deterministic and idempotent: same inputs, same bytes out. It never uses the network:
the week's weather is in the edition file, and lengths come from the edition or the library.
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

from timeleaf import sky
from timeleaf.build import skyline
from timeleaf.build.skyline import Spire
from timeleaf.capture import load_captures
from timeleaf.capture.sanitise import clean_local
from timeleaf.models import Capture, Edition, Item, Place, Section

STATIC = Path(__file__).parent / "static"
READ_CSS = "read.css"  # reading-room styles: only in the private build
SUN_JS = "sun.js"  # the one script: day or night edition by the sun over the reader's city
MARKER = ".timeleaf-build"
WORDS_PER_MINUTE = 230
NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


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
    mins: int | None  # reading time of the piece; None when unknown (never estimated from our summary)
    words: int  # the piece's length: what its spire shows


@dataclass(frozen=True)
class Contents:
    """Every non-empty section with its numbered items, the skyline, and the edition's size."""

    sections: list[tuple[Section, list[Entry]]]
    count: int
    paper_mins: int  # reading the edition itself, top to bottom
    words: int  # the length of every piece together

    @property
    def entries(self) -> list[Entry]:
        return [x for _, xs in self.sections for x in xs]

    @property
    def mins(self) -> int:
        """Reading every piece in full."""
        return _minutes(self.words) if self.words else 0

    @property
    def lead(self) -> Entry | None:
        """The first item of the edition, shown on the cover; None for an edition with no items."""
        return self.sections[0][1][0] if self.sections else None

    @property
    def lead_section(self) -> Section | None:
        return self.sections[0][0] if self.sections else None

    @property
    def spires(self) -> list[Spire]:
        """The skyline: one spire per piece in reading order, grouped by section."""
        return [
            Spire(x.n, x.words, x.mins, x.item.title, g)
            for g, (_, xs) in enumerate(self.sections)
            for x in xs
        ]

    def after(self, n: int) -> tuple[int, int]:
        """How many pieces come after piece ``n``, and the minutes it takes to read them."""
        rest = [x for x in self.entries if x.n > n]
        words = sum(x.words for x in rest)
        return len(rest), (_minutes(words) if words else 0)


def _minutes(words: int) -> int:
    return max(1, math.ceil(words / WORDS_PER_MINUTE))


def _words(*texts: str | None) -> int:
    return sum(len(t.split()) for t in texts if t)


def length(i: Item, cap: Capture | None = None) -> tuple[int, int | None]:
    """A piece's length in words and its reading time, from the best source there is.

    1. The captured text, counted (private build). A paid piece's capture is only its free part, so
       it comes after the next one.
    2. The reading time the source gave, at 230 words a minute.
    3. Our own summary's word count, so the piece still has a (short) spire. No reading time is
       claimed then: a time is never estimated from a summary.
    """
    full = cap is not None and cap.status == "ok" and cap.words > 0
    if cap is not None and full and not cap.paywalled:
        return cap.words, _minutes(cap.words)
    if i.mins:
        return i.mins * WORDS_PER_MINUTE, i.mins
    if cap is not None and full:
        return cap.words, _minutes(cap.words)
    return _words(i.body), None


def contents(e: Edition, caps: dict[int, Capture] | None = None) -> Contents:
    """``caps``: the edition's captures by item number (private build); they give measured lengths."""
    sections: list[tuple[Section, list[Entry]]] = []
    n = 0
    words = _words(e.lede)
    total = 0
    for s in e.sections:
        if not s.items:  # an empty section has no opener, no index entry and no number
            continue
        entries = []
        words += _words(s.title, s.note)
        for i in s.items:
            n += 1
            words += _words(i.kicker, i.title, i.body, i.why)
            cap = caps.get(n) if caps else None
            if cap is not None and cap.url != i.url:
                cap = None  # the edition was edited after the capture: this text is for another piece
            size, mins = length(i, cap)
            total += size
            entries.append(Entry(i, n, f"item-{n}", mins, size))
        sections.append((s, entries))
    return Contents(sections, n, _minutes(words), total)


def _duration(mins: int) -> str:
    """'40 min' below an hour; above it, rounded to five minutes: '3 h 45 min'."""
    if mins < 60:
        return f"{mins} min"
    hours, rest = divmod(5 * round(mins / 5), 60)
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def _word_count(words: int) -> str:
    """'870 words'; from a thousand up, to the nearest hundred: '54,700 words'."""
    if words >= 1000:
        words = 100 * round(words / 100)
    return f"{words:,} word{'' if words == 1 else 's'}"


def size_line(c: Contents) -> str:
    """'17 pieces · 54,700 words · about 3 h 45 min': the true size of the edition."""
    parts = [f"{c.count} piece{'' if c.count == 1 else 's'}"]
    if c.words:
        parts += [_word_count(c.words), f"about {_duration(c.mins)}"]
    return " · ".join(parts)


def here_line(c: Contents) -> str:
    """'Or five minutes, on this page.': the edition's own text, as the short way through."""
    m = c.paper_mins
    count = NUMBER_WORDS[m] if m < len(NUMBER_WORDS) else str(m)
    return f"Or {count} minute{'' if m == 1 else 's'}, on this page."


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
    return env


def _version(name: str) -> str:
    """Cache-busting token for a static file. Line endings are normalised: every OS builds the same bytes."""
    data = (STATIC / name).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()[:10]


def _asset_version() -> str:
    return _version("style.css")


def read_path(e: Edition, n: int) -> str:
    """The reading-room page of item ``n`` (private build only)."""
    return f"/read/{e.date.isoformat()}/{n}/"


def _host(url: str) -> str:
    host = urlsplit(url).netloc.lower()
    return host.removeprefix("www.")


def _byline(cap: Capture | None, x: Entry) -> list[str]:
    """Author · publication · date, each only when known."""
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


def _captures(e: Edition, library: Path) -> dict[int, Capture]:
    """The edition's captures that still belong to its items (an edited item's old capture is dropped)."""
    caps = load_captures(library / e.date.isoformat())
    urls = {n: i.url for n, i in enumerate((i for s in e.sections if s.items for i in s.items), start=1)}
    return {n: cap for n, cap in caps.items() if urls.get(n) == cap.url}


def _write_reading_room(
    e: Edition,
    c: Contents,
    caps: dict[int, Capture],
    folder: Path,
    out: Path,
    write: Callable[..., None],
) -> dict[int, str]:
    """Write ``/read/<date>/<n>/`` for every linked item of ``e``; return the items whose text was captured.

    An item whose capture failed, or that was never captured, still gets a page (so previous / next
    walks the whole edition), with the paper's own summary and a clear link out.
    """
    section_of = {x.n: s for s, xs in c.sections for x in xs}
    linked = [x for x in c.entries if x.item.url]
    spires = c.spires
    captured: dict[int, str] = {}
    for k, x in enumerate(linked):
        cap = caps.get(x.n)
        ok = cap is not None and cap.status == "ok"
        html, files = _page_html(cap, folder) if cap is not None and ok else ("", [])
        path = read_path(e, x.n)
        target = out / path.strip("/")
        for f in files:
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(folder / f, target / f)
        left, left_mins = c.after(x.n)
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
            strip=skyline.strip(spires, x.n),
            left=left,
            left_mins=left_mins,
            read_path=read_path,
            canonical=None,
            tint=sky.tint(e.weather),
        )
        if ok:
            captured[x.n] = path
    return captured


def _cover(e: Edition, c: Contents, read: dict[int, str]) -> dict[str, object]:
    """Everything the edition page shows that is worked out from lengths and weather."""
    spires = c.spires
    hrefs = {x.n: read.get(x.n, f"#{x.anchor}") for x in c.entries}
    links = skyline.cover_links(spires, e.weather, hrefs) if spires else None
    return {
        "c": c,
        "tint": sky.tint(e.weather),
        "dateline": sky.dateline(e.weather) if e.weather else None,
        "sunset": sky.sunset_line(e.weather, e.date) if e.weather else None,
        "sky_picture": skyline.cover_picture(spires, e.weather, alone=links is None) if spires else None,
        "sky_links": links,
        "size_line": size_line(c),
        "here_line": here_line(c),
        "spire": {x.n: skyline.row_spire(spires, x.n) for x in c.entries},
        "hrefs": hrefs,
    }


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
    place: Place | None = None,
) -> list[Page]:
    """Render one reader's paper at the root of ``out``. Only that reader's editions are read.

    ``library`` makes this the **private build** (docs/adr/0005-private-reading-room.md): every linked
    item gets a reading-room page at ``/read/<date>/<n>/`` with the captured full text, and titles link
    there. Without it (the public build) the library is never read and the output is exactly the public
    paper: outbound links, no captured text.

    ``place`` is the reader's city: the one script (static/sun.js) uses its coordinates to choose the
    day or night edition. Without it pages follow the device's light or dark setting.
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
    latest = editions[-1]
    common: dict[str, object] = {
        "site": site,
        "v": _asset_version(),
        "sv": _version(SUN_JS),
        "latest": latest,
        "edition_path": edition_path,
        "private": private,
        "place": place,
        "tint": sky.tint(latest.weather),  # pages that are not about one edition wear the latest one's
    }
    if private:
        common["rv"] = _version(READ_CSS)
    pages: list[Page] = []
    covers: dict[dt.date, dict[str, object]] = {}

    def write(file: str, template: str, path: str | None, **ctx: object) -> None:
        target = out / file
        target.parent.mkdir(parents=True, exist_ok=True)
        html = env.get_template(template).render(**{**common, "page_path": path, **ctx})
        target.write_text(html, encoding="utf-8", newline="\n")
        if path is not None:
            pages.append(Page(path, file))

    for e in editions:
        read: dict[int, str] = {}  # item -> its reading-room page
        if library is not None:
            caps = _captures(e, library)
            c = contents(e, caps)
            read = _write_reading_room(e, c, caps, library / e.date.isoformat(), out, write)
        else:
            c = contents(e)
        covers[e.date] = {**_cover(e, c, read), "read": read}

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
            **covers[e.date],
        )
    write(
        "index.html",
        "edition.html.j2",
        "/",
        e=latest,
        prev=editions[-2] if len(editions) > 1 else None,
        next=None,
        canonical=site.url(edition_path(latest)),
        **covers[latest.date],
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
