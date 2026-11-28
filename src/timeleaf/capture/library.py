"""Capture an edition's pieces into the reader's library (see ``timeleaf.capture``)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from urllib.parse import unquote, urlsplit

from timeleaf.build.render import contents
from timeleaf.capture import load_captures
from timeleaf.capture.images import MAX_IMAGES, ImageStore, localise
from timeleaf.capture.sanitise import sanitise, word_count
from timeleaf.capture.sources import MIN_WORDS, Raw, lesswrong, lesswrong_id, substack, substack_slug, web
from timeleaf.fetch.http import Http
from timeleaf.models import Capture, Edition


def fetch_raw(http: Http, url: str) -> Raw | str:
    """The piece behind ``url``, from the most specific source that answers; or why there is none."""
    raw: Raw | str | None = None
    if substack_slug(url):
        raw = substack(http, url)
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
) -> list[Capture]:
    """Capture every item of ``e`` that has a link. Items already captured are kept unless ``force``.

    Each item's JSON is written as soon as it is done, so an interrupted run keeps what it has.
    """
    now = now or dt.datetime.now(dt.UTC).replace(microsecond=0)
    folder.mkdir(parents=True, exist_ok=True)
    existing = load_captures(folder)
    store = ImageStore(http, folder)
    raws: dict[str, Raw | str] = {}  # the same piece can appear twice in an edition
    out: list[Capture] = []
    for x in contents(e).entries:
        url = x.item.url
        if not url:
            continue
        old = existing.get(x.n)
        if old and old.url == url and old.status == "ok" and not force:
            out.append(old)
            continue
        for stale in folder.glob(f"{x.n}-*.webp"):
            stale.unlink()
        if url not in raws:
            raws[url] = fetch_raw(http, url)
        c = build_capture(raws[url], x.n, url, store, now, max_images)
        (folder / f"{x.n}.json").write_text(
            c.model_dump_json(indent=1) + "\n", encoding="utf-8", newline="\n"
        )
        out.append(c)
    return out
