"""The reading room's library: full texts and pictures of an edition's pieces, private to the reader.

    readers/<id>/library/<edition-date>/<n>.json     one Capture per item, n = its number in the edition
    readers/<id>/library/<edition-date>/<n>-<k>.webp its pictures (and <n>-cover.webp)

The library is git-ignored while the repository is public (docs/proposals/DECISIONS.md, note 6) and
is read only by the private build (`timeleaf build --private`). See docs/adr/0005-private-reading-room.md.

This module stays light (no network or HTML libraries) because the site build imports it.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError

from timeleaf.models import Capture, Edition

MAX_IMAGES = 30  # pictures kept per item


def library_of(reader_dir: Path) -> Path:
    return reader_dir / "library"


def edition_folder(library: Path, e: Edition) -> Path:
    return library / e.date.isoformat()


def load_captures(folder: Path) -> dict[int, Capture]:
    """The captures of one edition by item number. A file that does not parse counts as missing."""
    out: dict[int, Capture] = {}
    if not folder.is_dir():
        return out
    for p in sorted(folder.glob("*.json")):
        if not p.stem.isdigit():
            continue
        try:
            c = Capture.model_validate_json(p.read_text(encoding="utf-8"))
        except (ValidationError, ValueError):
            continue
        if c.n == int(p.stem):
            out[c.n] = c
    return out
