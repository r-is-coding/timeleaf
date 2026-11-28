"""Pictures of captured pieces, served from the reader's own site (docs/adr/0005-private-reading-room.md).

Each picture is downloaded once, converted to WebP at most 1200 px wide, stripped of EXIF and other
metadata, and stored next to the item's JSON. The article HTML then points at the local file, so a
reading-room page makes no request to another server (the CSP says ``img-src 'self' data:``).
"""

from __future__ import annotations

import io
import warnings
from pathlib import Path
from urllib.parse import urlsplit

import lxml.html
from lxml.etree import ParserError
from PIL import Image, ImageOps

from timeleaf.capture import MAX_IMAGES
from timeleaf.capture.sanitise import clean_local, is_http, parse
from timeleaf.fetch.http import Http
from timeleaf.models import LibraryImage

MAX_BYTES = 10 * 1024 * 1024
MAX_WIDTH = 1200

MAX_PIXELS = 40_000_000  # refuse decompression bombs well before Pillow's own limit
QUALITY = 80
FORMATS = ("JPEG", "PNG", "GIF", "WEBP")  # what articles use; no EPS, PSD or other exotic decoders
SECONDS = 20.0  # per picture, however slowly the server sends it
MAX_HOST_FAILURES = 2


def to_webp(data: bytes, max_width: int = MAX_WIDTH) -> tuple[bytes, int, int] | None:
    """Any image Pillow can read -> (WebP bytes, width, height), without metadata. None if unreadable."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=FORMATS) as src:
                if src.width * src.height > MAX_PIXELS:
                    return None
                src.seek(0)  # the first frame of an animation
                im = ImageOps.exif_transpose(src)  # apply the orientation before EXIF is dropped
                if im.mode not in ("RGB", "RGBA"):
                    alpha = "A" in im.getbands() or "transparency" in im.info
                    im = im.convert("RGBA" if alpha else "RGB")
                if im.width > max_width:
                    im = im.resize(
                        (max_width, max(1, round(im.height * max_width / im.width))), Image.Resampling.LANCZOS
                    )
                clean = Image.new(im.mode, im.size)  # a fresh image carries no info, EXIF or XMP
                clean.paste(im)
                out = io.BytesIO()
                clean.save(out, "WEBP", quality=QUALITY, method=4)
                return out.getvalue(), clean.width, clean.height
    except Exception:  # any picture Pillow cannot handle is simply left out
        return None


class ImageStore:
    """Downloads each picture at most once per run, and writes it under every name it is needed."""

    def __init__(self, http: Http, folder: Path) -> None:
        self.http = http
        self.folder = folder
        self._cache: dict[str, tuple[bytes, int, int] | None] = {}
        self._host_failures: dict[str, int] = {}

    def _get(self, url: str) -> tuple[bytes, int, int] | None:
        if url not in self._cache:
            host = urlsplit(url).hostname or ""
            if self._host_failures.get(host, 0) >= MAX_HOST_FAILURES:
                return None  # a host that keeps failing is not asked again in this run
            got = self.http.get(url, accept="image/*", max_bytes=MAX_BYTES, seconds=SECONDS, retries=1)
            ok = got is not None and got.mime.startswith("image/") and got.mime != "image/svg+xml"
            self._cache[url] = to_webp(got.content) if ok and got is not None else None
            if got is None:
                self._host_failures[host] = self._host_failures.get(host, 0) + 1
        return self._cache[url]

    def save(self, url: str, file: str, alt: str = "") -> LibraryImage | None:
        if not is_http(url):
            return None
        got = self._get(url)
        if got is None:
            return None
        data, width, height = got
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / file).write_bytes(data)
        return LibraryImage(file=file, source=url, alt=alt, width=width, height=height)


def localise(
    html: str, n: int, store: ImageStore, max_images: int = MAX_IMAGES
) -> tuple[str, list[LibraryImage]]:
    """Download the pictures in sanitised ``html`` and point it at the local files.

    Pictures that fail, are too big, are not images, or come after the first ``max_images`` are removed.
    """
    if "<img" not in html:
        return html, []
    try:
        doc = parse(html)
    except (ParserError, ValueError):  # pragma: no cover - sanitised HTML always parses
        return clean_local(html), []
    images: list[LibraryImage] = []
    for img in list(doc.body.iter("img")):
        saved = None
        if len(images) < max_images:
            alt = (img.get("alt") or "").strip()
            saved = store.save(img.get("src") or "", f"{n}-{len(images) + 1}.webp", alt)
        if saved is None:
            img.drop_tree()
            continue
        images.append(saved)
        img.set("src", saved.file)
        img.set("alt", saved.alt)
        img.set("width", str(saved.width))
        img.set("height", str(saved.height))
    return clean_local(str(lxml.html.tostring(doc.body, encoding="unicode"))), images
