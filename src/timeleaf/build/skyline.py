"""The skyline: every piece of an edition as a spire whose height is its real length (docs/DESIGN.md).

One object in three places, always on one shared linear scale for the edition:

    cover    the whole week's skyline over the week's sky (a picture on phones, links on wide screens)
    index    each row starts with its own spire
    article  a small strip with this piece marked

Everything here is inline SVG without ``style`` attributes (the CSP is ``style-src 'self'``): geometry
is in attributes, colour comes from classes in style.css. No frames, gridlines, legends or colours per
section; the gaps between sections are the only structure.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from markupsafe import Markup, escape

from timeleaf.models import DayWeather, Weather
from timeleaf.sky import daylight_hours, week_in_words


@dataclass(frozen=True)
class Spire:
    """One piece, as the skyline needs it."""

    n: int  # number in the edition, from 1
    words: int  # its length; 0 when nothing at all is known
    mins: int | None
    title: str
    group: int  # which section it is in; a gap separates groups


@dataclass(frozen=True)
class Bar:
    spire: Spire
    x: float
    w: float
    h: float


@dataclass(frozen=True)
class Frame:
    """The geometry of one drawing of the skyline, in its own units (CSS pixels at natural size)."""

    width: float
    height: float
    tallest: float  # height of the longest piece
    lowest: float  # a piece is never shorter than this: a round top and a short stem, so it reads as a spire
    w: float  # spire width
    gap: float  # between spires of one section
    group_gap: float  # the most space between sections
    pad: float
    sun: tuple[float, float]  # smallest and largest diameter of the sun
    sun_top: float
    dot: float  # radius of a snow dot


PHONE = Frame(346, 210, 170, 10, 12, 5, 34, 3, (6, 22), 9, 1)
WIDE = Frame(1120, 320, 288, 24, 36, 12, 96, 12, (10, 38), 10, 1.4)
ROW = Frame(12, 40, 40, 9, 12, 0, 0, 0, (0, 0), 0, 0)
STRIP = Frame(0, 24, 24, 5, 6, 2, 7, 0, (0, 0), 0, 0)

# A spire on a wide screen is a link. Links need room: 24 CSS pixels from one to the next (WCAG 2.5.8)
# at the narrowest width the linked skyline is shown, which is LINKS_FROM minus the page gutters.
LINKS_FROM = 600  # px; the same number is the breakpoint in style.css
NARROWEST_WIDE = 560
MIN_PITCH = 24

RAIN_SPACING = ((2.5, 14), (7.0, 9))  # mm of rain up to -> distance between the hairlines
RAIN_HEAVY = 5
SNOW_SPACING = ((2.0, 18), (6.0, 14))
SNOW_HEAVY = 9
TONE = {"cloudy": 0.07, "rain": 0.09, "snow": 0.04}  # how much ink a day's strip carries, before cloud
MIN_SUN_HOURS = 0.3


def _f(value: float) -> str:
    """A number for an SVG attribute: at most two decimals, no trailing zeros."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def heights(spires: Sequence[Spire], tallest: float, lowest: float) -> list[float]:
    """Each spire's height on one linear scale: the longest piece is ``tallest``, none is below ``lowest``."""
    top = max((s.words for s in spires), default=0)
    if top <= 0:
        return [lowest for _ in spires]
    return [max(lowest, round(tallest * s.words / top, 1)) for s in spires]


def layout(spires: Sequence[Spire], f: Frame) -> list[Bar]:
    """Place the spires left to right in reading order, sections apart, shrinking only if they do not fit."""
    if not spires:
        return []
    groups = len({s.group for s in spires})
    n = len(spires)
    w, gap = f.w, f.gap
    room = f.width - 2 * f.pad if f.width else float("inf")
    least_between = 2 * gap
    needed = n * w + (n - groups) * gap + (groups - 1) * least_between
    if needed > room:
        shrink = room / needed
        w, gap, least_between = w * shrink, gap * shrink, least_between * shrink
        needed = room
    between = 0.0
    if groups > 1:
        between = least_between + (room - needed) / (groups - 1) if f.width else f.group_gap
        between = min(between, max(f.group_gap, least_between))
    bars: list[Bar] = []
    x = f.pad
    for s, h in zip(spires, heights(spires, f.tallest, f.lowest), strict=True):
        if bars:
            x += w + (gap if bars[-1].spire.group == s.group else between)
        bars.append(Bar(s, round(x, 2), round(w, 2), h))
    return bars


def pitch(bars: Sequence[Bar], f: Frame) -> float:
    """Distance from one spire to the next within a section (a spire and the gap after it)."""
    return bars[0].w * (f.w + f.gap) / f.w if bars else 0.0


def can_link(bars: Sequence[Bar]) -> bool:
    """Whether the wide skyline leaves each spire enough room to be a link."""
    return bool(bars) and pitch(bars, WIDE) * NARROWEST_WIDE / WIDE.width >= MIN_PITCH


def _path(x: float, w: float, h: float, base: float) -> str:
    """A spire: a bar with a round top, standing on the baseline."""
    r = w / 2
    ry = min(r, h)
    top = base - h + ry
    return f"M{_f(x)} {_f(base)}V{_f(top)}A{_f(r)} {_f(ry)} 0 0 1 {_f(x + w)} {_f(top)}V{_f(base)}Z"


def minutes_words(mins: int) -> str:
    return f"{mins} minute{'' if mins == 1 else 's'}"


def spire_name(s: Spire) -> str:
    """The accessible name of a spire that is a link: 'Title, 8 minutes'."""
    return f"{s.title}, {minutes_words(s.mins)}" if s.mins else s.title


# --------------------------------------------------------------------------- the sky


def _spacing(mm: float, steps: tuple[tuple[float, int], ...], heavy: int) -> int:
    return next((space for limit, space in steps if mm < limit), heavy)


def _sun_share(d: DayWeather) -> float:
    """How much of the day's daylight had sunshine, 0 to 1."""
    light = daylight_hours(d.sunrise, d.sunset) or 12.0
    return min(1.0, d.sunshine_hours / light)


def _sky(days: Sequence[DayWeather], f: Frame, uid: str) -> str:
    """One strip per day: tone for cloud, slanted hairlines for rain, dots for snow, a hollow sun."""
    if not days:
        return ""
    step = f.width / len(days)
    defs: dict[str, str] = {}
    marks: list[str] = []
    for k, d in enumerate(days):
        x, share = k * step, _sun_share(d)
        box = f'x="{_f(x)}" y="0" width="{_f(step)}" height="{_f(f.height)}"'
        if d.state in TONE:
            marks.append(
                f'<rect class="tone" {box} fill-opacity="{_f(TONE[d.state] + 0.05 * (1 - share))}"/>'
            )
        if d.state == "rain":
            space = _spacing(d.precipitation_mm, RAIN_SPACING, RAIN_HEAVY)
            pid = f"{uid}-rain-{space}"
            defs[pid] = (
                f'<pattern id="{pid}" width="{space + 1}" height="8" patternUnits="userSpaceOnUse" '
                f'patternTransform="skewX(-22)"><rect class="hair" width="1" height="8"/></pattern>'
            )
            marks.append(f'<rect {box} fill="url(#{pid})"/>')
        elif d.state == "snow":
            space = _spacing(d.precipitation_mm, SNOW_SPACING, SNOW_HEAVY)
            pid = f"{uid}-snow-{space}"
            defs[pid] = (
                f'<pattern id="{pid}" width="{space}" height="{space}" patternUnits="userSpaceOnUse">'
                f'<circle class="flake" cx="{_f(space / 2)}" cy="{_f(space / 2)}" r="{_f(f.dot)}"/></pattern>'
            )
            marks.append(f'<rect {box} fill="url(#{pid})"/>')
        if d.sunshine_hours >= MIN_SUN_HOURS:
            small, large = f.sun
            r = (small + (large - small) * share) / 2
            cx, cy = x + step / 2, f.sun_top + large / 2
            marks.append(f'<circle class="sun" cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(r)}"/>')
    head = f"<defs>{''.join(defs[k] for k in sorted(defs))}</defs>" if defs else ""
    return f'<g class="days" aria-hidden="true">{head}{"".join(marks)}</g>'


# --------------------------------------------------------------------------- the three drawings


def picture_label(spires: Sequence[Spire], weather: Weather | None) -> str:
    """What the cover picture says, for someone who cannot see it."""
    n = len(spires)
    longest = max(spires, key=lambda s: s.words, default=None)
    text = f"This week's skyline: {n} piece{'' if n == 1 else 's'} as spire{'' if n == 1 else 's'}"
    if n > 1:
        text += ", taller is longer"
    if longest and longest.mins:
        text += f"; the longest is {minutes_words(longest.mins)}"
    text += "."
    if weather:
        text += f" Behind it, the week's sky over {weather.place}: {week_in_words(weather.days)}."
    return text


def cover_picture(spires: Sequence[Spire], weather: Weather | None, *, alone: bool) -> Markup:
    """The cover skyline as one picture with a text summary. ``alone``: there is no linked variant."""
    f = PHONE
    bars = layout(spires, f)
    sky = _sky(weather.days, f, "p") if weather else ""
    paths = "".join(f'<path class="bar" d="{_path(b.x, b.w, b.h, f.height)}"/>' for b in bars)
    cls = "sky sky-pic" if alone else "sky sky-pic sky-narrow"
    return Markup(  # noqa: S704 - numbers and fixed strings, and the label is escaped
        f'<svg class="{cls}" viewBox="0 0 {_f(f.width)} {_f(f.height)}" role="img" '
        f'aria-label="{escape(picture_label(spires, weather))}">{sky}{paths}</svg>'
    )


def cover_links(spires: Sequence[Spire], weather: Weather | None, hrefs: dict[int, str]) -> Markup | None:
    """The cover skyline for wide screens: each spire a link named 'Title, 8 minutes'.

    None when the spires would be closer together than a link may be: then the picture is shown at
    every width.
    """
    f = WIDE
    bars = layout(spires, f)
    if not can_link(bars):
        return None
    sky = _sky(weather.days, f, "w") if weather else ""
    step = pitch(bars, f)
    parts: list[str] = []
    for b in bars:
        name = escape(spire_name(b.spire))
        shape = f'<path class="bar" d="{_path(b.x, b.w, b.h, f.height)}"/>'
        href = hrefs.get(b.spire.n)
        if not href:
            parts.append(shape)
            continue
        # The whole column is the target, so a one-minute piece is as easy to hit as the longest.
        hit = (
            f'<rect class="hit" x="{_f(b.x - (step - b.w) / 2)}" y="0" width="{_f(step)}" '
            f'height="{_f(f.height)}"/>'
        )
        parts.append(f'<a href="{escape(href)}" aria-label="{name}"><title>{name}</title>{hit}{shape}</a>')
    return Markup(  # noqa: S704 - numbers and fixed strings; titles and addresses are escaped
        f'<svg class="sky sky-links" viewBox="0 0 {_f(f.width)} {_f(f.height)}">{sky}{"".join(parts)}</svg>'
    )


def row_spire(spires: Sequence[Spire], n: int) -> Markup:
    """The small spire that starts an index row, on the same scale as every other row's."""
    hs = heights(spires, ROW.tallest, ROW.lowest)
    h = next((h for s, h in zip(spires, hs, strict=True) if s.n == n), ROW.lowest)
    return Markup(  # noqa: S704 - numbers only
        f'<svg class="spire" width="{_f(ROW.w)}" height="{_f(h)}" viewBox="0 0 {_f(ROW.w)} {_f(h)}" '
        f'aria-hidden="true"><path d="{_path(0, ROW.w, h, h)}"/></svg>'
    )


def strip(spires: Sequence[Spire], here: int) -> Markup:
    """The whole skyline, small, with piece ``here`` marked: where you are and how much is left."""
    f = STRIP
    bars = layout(spires, f)
    width = bars[-1].x + bars[-1].w if bars else 0.0
    paths = []
    for b in bars:
        cls = "here" if b.spire.n == here else ("done" if b.spire.n < here else "todo")
        paths.append(f'<path class="{cls}" d="{_path(b.x, b.w, b.h, f.height)}"/>')
    return Markup(  # noqa: S704 - numbers and fixed strings only
        f'<svg class="strip-sky" width="{_f(width)}" height="{_f(f.height)}" '
        f'viewBox="0 0 {_f(width)} {_f(f.height)}" aria-hidden="true">{"".join(paths)}</svg>'
    )
