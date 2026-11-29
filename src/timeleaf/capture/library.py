"""Capture an edition's pieces into the reader's library (see ``timeleaf.capture``)."""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path
from urllib.parse import unquote, urlsplit

from timeleaf.build.render import contents
from timeleaf.capture import MAX_IMAGES, load_captures
from timeleaf.capture.images import ImageStore, localise
from timeleaf.capture.sanitise import sanitise, word_count
from timeleaf.capture.sources import (
    MIN_WORDS,
    Feeds,
    Raw,
    lesswrong,
    lesswrong_id,
    substack,
    substack_feed,
    substack_slug,
    web,
)
from timeleaf.fetch.http import Http
from timeleaf.models import Capture, Edition


def fetch_raw(http: Http, url: str, feeds: Feeds | None = None) -> Raw | str:
    """The piece behind ``url``, from the most specific source that answers; or why there is none."""
    raw: Raw | str | None = None
    if substack_slug(url):
        raw = substack_feed(feeds or Feeds(http), url) or substack(http, url)
    if raw is None and lesswrong_id(url):
        raw = lesswrong(http, url)
    return raw if raw is not None else web(http, url)


def _same_picture(cover: str, source: str) -> bool:
    """Substack serves body images through a resizing proxy whose URL contains the original's."""
    # The cover may itself be a proxy URL ("…/fetch/f_auto/https%3A%2F%2F…/x.png"): compare decoded names.
    name = unquote(urlsplit(cover).path).rsplit("/", 1)[-1]
    return bool(name) and name in unquote(source)


def build_capture(
    raw: Raw | str, n: int, url: str, store: ImageStore, now: dt.datetime, max_images: int = MAX_IMAGES
) -> Capture:
    if isinstance(raw, str):
        return Capture(n=n, url=url, status="failed", reason=raw, captured=now)
    html = sanitise(raw.html, raw.base_url)
    html, images = localise(html, n, store, max_images)
    words = word_count(html)
    if words < MIN_WORDS and not raw.paywalled:
        return Capture(n=n, url=url, status="failed", reason="too little text", via=raw.via, captured=now)
    cover = None
    if raw.cover and not any(_same_picture(raw.cover, i.source) for i in images):
        cover = store.save(raw.cover, f"{n}-cover.webp")
    return Capture(
        n=n,
        url=url,
        status="ok",
        via=raw.via,
        captured=now,
        title=raw.title,
        subtitle=raw.subtitle,
        authors=raw.authors,
        date=raw.date,
        publication=raw.publication,
        paywalled=raw.paywalled,
        html=html,
        cover=cover,
        images=images,
        words=words,
    )


def capture_edition(
    e: Edition,
    folder: Path,
    http: Http,
    *,
    now: dt.datetime | None = None,
    max_images: int = MAX_IMAGES,
    force: bool = False,
    feeds: Feeds | None = None,
) -> list[Capture]:
    """Capture every item of ``e`` that has a link. Items already captured are kept unless ``force``.

    Each item's JSON is written as soon as it is done, so an interrupted run keeps what it has. A new
    attempt is prepared in a staging folder and replaces a good capture only if it succeeds, so
    ``force`` never loses text. One item failing in any way never stops the others.
    """
    now = now or dt.datetime.now(dt.UTC).replace(microsecond=0)
    folder.mkdir(parents=True, exist_ok=True)
    existing = load_captures(folder)
    store = ImageStore(http, folder)
    feeds = feeds or Feeds(http)
    raws: dict[str, Raw | str] = {}  # the same piece can appear twice in an edition
    out: list[Capture] = []
    for x in contents(e).entries:
        url = x.item.url
        if not url:
            continue
        old = existing.get(x.n)
        good_old = old is not None and old.url == url and old.status == "ok"
        if good_old and not force:
            assert old is not None
            out.append(old)
            continue
        staging = folder / f".new-{x.n}"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir()
        store.folder = staging
        try:
            if url not in raws:
                raws[url] = fetch_raw(http, url, feeds)
            c = build_capture(raws[url], x.n, url, store, now, max_images)
        except Exception as ex:  # a bug or a hostile page: record the class name only
            c = Capture(n=x.n, url=url, status="failed", reason=type(ex).__name__, captured=now)
        if c.status == "ok" or not good_old:
            for stale in folder.glob(f"{x.n}-*.webp"):
                stale.unlink()
            for f in staging.iterdir():
                f.replace(folder / f.name)
            (folder / f"{x.n}.json").write_text(
                c.model_dump_json(indent=1) + "\n", encoding="utf-8", newline="\n"
            )
        else:
            assert old is not None
            c = old  # the new attempt failed: keep the text we had
        shutil.rmtree(staging, ignore_errors=True)
        out.append(c)
    return out
