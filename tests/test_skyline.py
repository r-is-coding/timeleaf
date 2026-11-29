"""The Skyline design (docs/DESIGN.md): the skyline, the sky, the dateline, the tints and the sun script."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import re
import shutil
import subprocess
from itertools import pairwise
from pathlib import Path

import pytest

from tests.conftest import READERS, ROOT
from timeleaf import readers as rd
from timeleaf import sky
from timeleaf.build import skyline
from timeleaf.build.render import SiteConfig, build, contents, here_line, length, size_line
from timeleaf.build.skyline import PHONE, ROW, STRIP, WIDE, Spire
from timeleaf.models import Capture, DayWeather, Edition, Item, Weather, WeatherState

STATIC = ROOT / "src/timeleaf/build/static"
CSS = (STATIC / "style.css").read_text(encoding="utf-8")
READ_CSS = (STATIC / "read.css").read_text(encoding="utf-8")
DAY = dt.date(2026, 11, 27)
NOW = dt.datetime(2026, 11, 27, 7, 0, tzinfo=dt.UTC)


@pytest.fixture
def site() -> SiteConfig:
    return SiteConfig.model_validate_json((ROOT / "config/site.json").read_text(encoding="utf-8"))


def spires(*groups: list[int]) -> list[Spire]:
    """Spires from minutes, one list per section."""
    out: list[Spire] = []
    for g, mins in enumerate(groups):
        for m in mins:
            out.append(Spire(len(out) + 1, m * 230, m or None, f"Piece {len(out) + 1}", g))
    return out


def week(states: str, *, highs: float | None = 2.0, start: dt.date = DAY - dt.timedelta(days=7)) -> Weather:
    """A week from letters: c clear, g grey (cloudy), r rain, s snow."""
    names: dict[str, WeatherState] = {"c": "clear", "g": "cloudy", "r": "rain", "s": "snow"}
    days = [
        DayWeather(
            date=start + dt.timedelta(days=k),
            state=names[ch],
            temp_max=highs,
            temp_min=None if highs is None else highs - 4,
            precipitation_mm={"r": 3.0, "s": 4.0}.get(ch, 0.0),
            sunshine_hours=5.0 if ch == "c" else 0.0,
            sunrise="08:00",
            sunset="16:00",
        )
        for k, ch in enumerate(states)
    ]
    return Weather(place="Tartu", days=days, dominant=sky.dominant([d.state for d in days]))


def render(tmp_path: Path, site: SiteConfig, e: Edition, **kw: object) -> str:
    ed = tmp_path / "ed"
    ed.mkdir(exist_ok=True)
    (ed / f"{e.date.isoformat()}.json").write_text(e.model_dump_json(), encoding="utf-8")
    build(ed, tmp_path / "out", site, paper_name="The Loop", **kw)  # type: ignore[arg-type]
    return (tmp_path / "out/index.html").read_text(encoding="utf-8")


def tops(svg: str) -> list[float]:
    """The height of every spire in a drawing, from its path: base minus the lower end of the arc, plus ry."""
    out = []
    for base, top, _r, ry in re.findall(r'd="M[\d.]+ ([\d.]+)V([\d.]+)A([\d.]+) ([\d.]+) ', svg):
        out.append(round(float(base) - float(top) + float(ry), 2))
    return out


# --------------------------------------------------------------------------- scale and gaps


def test_one_linear_scale_for_the_whole_edition() -> None:
    s = spires([8, 32, 36], [9, 18])
    hs = skyline.heights(s, 180, 4)
    assert hs == [
        40.0,
        160.0,
        180.0,
        45.0,
        90.0,
    ]  # exactly proportional to length; the longest is full height
    for frame in (PHONE, WIDE, ROW, STRIP):
        got = skyline.heights(s, frame.tallest, frame.lowest)
        assert got[2] == frame.tallest and got[4] == pytest.approx(frame.tallest / 2, abs=0.06)


def test_a_one_minute_piece_next_to_a_very_long_one_can_still_be_seen() -> None:
    s = spires([1, 240])
    for frame in (PHONE, WIDE, ROW, STRIP):
        short, long = skyline.heights(s, frame.tallest, frame.lowest)
        assert long == frame.tallest
        assert short == frame.lowest > 0  # on a true scale it would be under a pixel
    svg = str(skyline.cover_picture(s, None, alone=True))
    assert tops(svg) == [PHONE.lowest, PHONE.tallest]


def test_a_piece_with_no_length_still_has_a_spire() -> None:
    s = [Spire(1, 0, None, "Unknown", 0), Spire(2, 2300, 10, "Known", 0)]
    assert skyline.heights(s, 100, 4) == [4, 100]
    assert skyline.heights([s[0]], 100, 4) == [4]  # nothing to scale against: the lowest spire, not a crash
    assert skyline.heights([], 100, 4) == []


def test_gaps_separate_sections_and_order_is_reading_order() -> None:
    s = spires([8, 32, 36, 20, 21], [9, 5, 9], [15, 14, 4], [13, 2], [24, 18], [2, 6])
    for frame in (PHONE, WIDE):
        bars = skyline.layout(s, frame)
        assert [b.spire.n for b in bars] == list(range(1, 18))
        xs = [b.x for b in bars]
        assert xs == sorted(xs) and xs[0] == frame.pad
        assert bars[-1].x + bars[-1].w <= frame.width - frame.pad + 0.01  # inside the picture
        inside = {round(b.x - a.x, 1) for a, b in pairwise(bars) if a.spire.group == b.spire.group}
        between = {round(b.x - a.x, 1) for a, b in pairwise(bars) if a.spire.group != b.spire.group}
        assert inside == {frame.w + frame.gap}
        assert len(between) == 1 and min(between) >= frame.w + 2 * frame.gap  # a visibly wider gap
    strip = skyline.layout(s, STRIP)
    assert strip[1].x - strip[0].x == 8 and strip[5].x - strip[4].x == 6 + 7


def test_too_many_pieces_shrink_to_fit_and_stop_being_links() -> None:
    crowd = spires(*[[5] * 8 for _ in range(6)])  # 48 pieces
    bars = skyline.layout(crowd, WIDE)
    assert bars[-1].x + bars[-1].w <= WIDE.width - WIDE.pad + 0.01 and bars[0].w < WIDE.w
    assert not skyline.can_link(bars)
    assert skyline.cover_links(crowd, None, {s.n: f"#item-{s.n}" for s in crowd}) is None
    usual = spires([8, 32, 36, 20, 21], [9, 5, 9], [15, 14, 4], [13, 2], [24, 18], [2, 6])
    assert skyline.can_link(skyline.layout(usual, WIDE))
    # at the narrowest width the links are shown, each still has 24 px to itself
    assert skyline.pitch(skyline.layout(usual, WIDE), WIDE) * (skyline.LINKS_FROM - 40) / WIDE.width >= 24
    assert f"@media (min-width:{skyline.LINKS_FROM}px){{\n.sky-narrow{{display:none}}" in CSS


def test_no_frames_gridlines_legends_or_section_colours() -> None:
    s = spires([8, 32], [9])
    for svg in (
        str(skyline.cover_picture(s, week("rrrrrgcc"), alone=False)),
        str(skyline.cover_links(s, week("rrrrrgcc"), {1: "#a", 2: "#b", 3: "#c"})),
        str(skyline.strip(s, 2)),
        str(skyline.row_spire(s, 1)),
    ):
        assert not re.search(r"<(line|text|polyline|polygon|image|style|script)\b", svg)
        assert " style=" not in svg and "stroke=" not in svg and not re.search(r'fill="(?!url\(#)', svg)
        classes = set(re.findall(r'class="([^"]+)"', svg))
        assert classes <= {
            "sky sky-pic sky-narrow",
            "sky sky-links",
            "days",
            "tone",
            "hair",
            "sun",
            "bar",
            "hit",
            "strip-sky",
            "done",
            "here",
            "todo",
            "spire",
        }


# --------------------------------------------------------------------------- the cover


def test_cover_picture_is_one_image_with_a_text_summary() -> None:
    s = spires([8, 36], [9])
    svg = str(skyline.cover_picture(s, week("rrrrrgcc"), alone=False))
    assert svg.startswith('<svg class="sky sky-pic sky-narrow" viewBox="0 0 346 210" role="img" aria-label="')
    label = re.search(r'aria-label="([^"]+)"', svg)
    assert label and label.group(1) == (
        "This week&#39;s skyline: 3 pieces as spires, taller is longer; the longest is 36 minutes. "
        "Behind it, the week&#39;s sky over Tartu: grey and wet until Tuesday, then clear and cold."
    )
    assert "<a " not in svg and svg.count('<path class="bar"') == 3
    assert '<g class="days" aria-hidden="true">' in svg
    assert skyline.picture_label(spires([1]), None) == (
        "This week's skyline: 1 piece as spire; the longest is 1 minute."
    )
    assert (
        skyline.picture_label([Spire(1, 0, None, "x", 0)], None) == "This week's skyline: 1 piece as spire."
    )


def test_wide_cover_spires_are_links_with_accessible_names() -> None:
    s = spires([8, 1], [9])
    s[2] = Spire(3, 500, None, 'No <time> & "quotes"', 1)
    svg = str(skyline.cover_links(s, None, {1: "/read/2026-11-27/1/", 2: "#item-2", 3: "#item-3"}))
    assert svg.startswith('<svg class="sky sky-links" viewBox="0 0 1120 320">')
    assert 'role="img"' not in svg  # a picture would hide its links from a screen reader
    assert (
        '<a href="/read/2026-11-27/1/" aria-label="Piece 1, 8 minutes"><title>Piece 1, 8 minutes</title>'
        in svg
    )
    assert '<a href="#item-2" aria-label="Piece 2, 1 minute">' in svg
    assert 'aria-label="No &lt;time&gt; &amp; &#34;quotes&#34;"' in svg and "<time>" not in svg
    assert svg.count("<a ") == svg.count('<rect class="hit"') == 3
    hits = [
        (float(x), float(w))
        for x, w in re.findall(r'<rect class="hit" x="([\d.]+)" y="0" width="([\d.]+)"', svg)
    ]
    assert all(w == WIDE.w + WIDE.gap for _, w in hits)  # the whole column is the target, 48 units wide
    assert all(b[0] >= a[0] + a[1] for a, b in pairwise(hits))  # targets never overlap
    # a piece with nowhere to go is drawn but is not a link
    partly = str(skyline.cover_links(s, None, {1: "#item-1"}))
    assert partly.count("<a ") == 1 and partly.count('<path class="bar"') == 3


def test_cover_renders_both_variants_and_shows_one_per_breakpoint(
    tmp_path: Path, site: SiteConfig, edition1: Edition
) -> None:
    html = render(tmp_path, site, edition1)
    assert (
        html.count('<svg class="sky sky-pic sky-narrow"') == 1
        and html.count('<svg class="sky sky-links"') == 1
    )
    assert '<nav class="sky-wide" aria-label="This week\'s skyline">' in html
    assert html.count('<path class="bar"') == 2 * 17
    assert ".sky-wide{display:none}" in CSS
    wide = CSS[CSS.index(f"@media (min-width:{skyline.LINKS_FROM}px)") :]
    assert ".sky-narrow{display:none}" in wide and ".sky-wide{display:block}" in wide
    c = contents(edition1)
    for x in c.entries:
        name = f"{x.item.title}, {x.mins} minutes" if x.mins else x.item.title
        assert f'<a href="#item-{x.n}" aria-label="{skyline.escape(name)}">' in html
    order = [
        html.index(k)
        for k in ('class="mast"', 'class="skyline"', "<figcaption>", 'class="lede"', 'id="index"')
    ]
    assert order == sorted(order)
    assert f"<b>{size_line(c)}.</b> <span>{here_line(c)}" in html
    # a crowded edition has only the picture, at every width
    e = edition1.model_copy(deep=True)
    for s in e.sections:
        s.items = (s.items * 9)[:9]
    crowded = render(tmp_path, site, e)
    assert '<svg class="sky sky-pic"' in crowded and "sky-narrow" not in crowded and "sky-wide" not in crowded
    assert "Red spires are unread" not in crowded and "Red spires are unread" in html


def test_one_piece_and_zero_piece_editions(tmp_path: Path, site: SiteConfig, edition1: Edition) -> None:
    one = edition1.model_copy(deep=True)
    one.sections = one.sections[:1]
    one.sections[0].items = one.sections[0].items[:1]
    html = render(tmp_path, site, one)
    assert html.count('<path class="bar"') == 2 and "<b>1 piece · 1,800 words · about 8 min.</b>" in html
    assert tops(html)[0] == PHONE.tallest  # alone, it is the longest
    assert "1 piece as spire;" in html and html.count('<svg class="spire"') == 1
    none = edition1.model_copy(deep=True)
    for s in none.sections:
        s.items = []
    html = render(tmp_path, site, none)
    assert "<svg" not in html and "<figure" not in html and "pieces" not in html
    assert "Tartu · grey and wet until Tuesday" in html and "Sunset in Tartu today: 15:33" in html
    c = contents(none)
    assert c.spires == [] and c.words == 0 and c.mins == 0 and size_line(c) == "0 pieces"
    assert skyline.layout([], WIDE) == [] and not skyline.can_link([])
    assert str(skyline.strip([], 1)).count("<path") == 0


def test_titles_and_names_are_escaped_everywhere(tmp_path: Path, site: SiteConfig, edition1: Edition) -> None:
    e = edition1.model_copy(deep=True)
    e.sections[0].items[0].title = '"><script>alert(1)</script><svg onload=x>'
    e.sections[0].title = "<b>Front</b> & centre"
    assert e.weather is not None
    e.weather.place = 'Tar<tu> "& co'
    html = render(tmp_path, site, e)
    assert "<script>alert" not in html and "<svg onload" not in html and "<b>Front</b>" not in html
    assert html.count("&#34;&gt;&lt;script&gt;alert(1)&lt;/script&gt;&lt;svg onload=x&gt;") >= 4
    assert "Tar&lt;tu&gt; &#34;&amp; co · grey and wet" in html and "Tar<tu>" not in html
    assert "Sunset in Tar&lt;tu&gt; &#34;&amp; co today: 15:33" in html


def test_long_paper_names_do_not_need_a_class(tmp_path: Path, site: SiteConfig) -> None:
    ed = READERS / "richard/editions"
    build(ed, tmp_path / "o", site, paper_name="The Extraordinarily Long-Named Weekly Gazette")
    assert "<h1>The Extraordinarily Long-Named Weekly Gazette</h1>" in (tmp_path / "o/index.html").read_text(
        "utf-8"
    )
    assert re.search(r"\.mast h1,\.title\{[^}]*overflow-wrap:anywhere", CSS)


# --------------------------------------------------------------------------- the index and read marks


def test_index_rows_are_one_link_each_with_their_own_spire(
    tmp_path: Path, site: SiteConfig, edition1: Edition
) -> None:
    html = render(tmp_path, site, edition1)
    index = html[html.index('<nav class="index"') :]
    index = index[: index.index("</nav>")]
    rows = re.findall(r"<li><a href=\"([^\"]+)\">(.*?)</a></li>", index)
    assert len(rows) == 17 and index.count("<a ") == 17
    c = contents(edition1)
    longest = max(c.entries, key=lambda x: x.words)
    for (href, inner), x in zip(rows, c.entries, strict=True):
        assert href == f"#item-{x.n}" and "<a" not in inner
        m = re.match(
            r'<svg class="spire" width="12" height="([\d.]+)" viewBox="0 0 12 \1" aria-hidden="true"><path',
            inner,
        )
        assert m, inner
        assert float(m.group(1)) == max(ROW.lowest, round(ROW.tallest * x.words / longest.words, 1))
        assert f'<span class="t">{skyline.escape(x.item.title)}</span>' in inner
        assert (f'<span class="m">{x.mins} min</span>' in inner) == bool(x.mins)
    row = re.search(r"\.index a\{([^}]*)\}", CSS)
    assert row and "min-height:52px" in row.group(1) and "display:grid" in row.group(1)  # at least 44 px tall


COLOUR_ONLY = {
    "color",
    "fill",
    "stroke",
    "background-color",
    "border-color",
    "outline-color",
    "text-decoration-color",
}


def test_visited_rules_only_change_colour() -> None:
    """Browsers ignore everything but colour on :visited (and its descendants), to keep history private."""
    rules = re.findall(r"([^{}]*:visited[^{}]*)\{([^}]*)\}", CSS + READ_CSS)
    assert {sel.strip() for sel, _ in rules} == {
        ".sky-links a:visited .bar",
        ".index a:visited",
        ".index a:visited .spire",
    }
    for sel, body in rules:
        props = {d.split(":")[0].strip() for d in body.split(";") if d.strip()}
        assert props <= COLOUR_ONLY, (sel, props)
    # unread is the accent, read is ink; a read headline is muted
    assert ".index .spire{display:block;fill:var(--accent)}" in CSS
    assert ".index a:visited .spire{fill:var(--ink)}" in CSS and ".index a:visited{color:var(--muted)}" in CSS
    assert (
        ".sky-links a .bar{fill:var(--accent)}" in CSS and ".sky-links a:visited .bar{fill:var(--ink)}" in CSS
    )
    # the mark is inside the link, and no sibling selector tries to look past it
    assert not re.search(r":visited[^{]*[+~]", CSS + READ_CSS)


# --------------------------------------------------------------------------- lengths


def test_length_comes_from_the_best_source(edition1: Edition) -> None:
    item = edition1.items[0].model_copy(update={"mins": 8, "body": "five words in this summary"})
    cap = Capture(n=1, url=item.url or "", status="ok", captured=NOW, html="<p>x</p>", words=4000)
    assert length(item, cap) == (4000, 18)  # counted from the captured text
    assert length(item) == (8 * 230, 8)  # the reading time the source gave
    assert length(item.model_copy(update={"mins": None})) == (5, None)  # our summary: a spire, but no time
    assert length(item.model_copy(update={"mins": None, "body": ""})) == (0, None)
    paid = cap.model_copy(update={"paywalled": True, "words": 300})
    assert length(item, paid) == (8 * 230, 8)  # only the free part was captured: not the piece's length
    assert length(item.model_copy(update={"mins": None}), paid) == (300, 2)
    failed = Capture(n=1, url=item.url or "", status="failed", captured=NOW)
    assert length(item, failed) == (8 * 230, 8)
    assert length(item, cap.model_copy(update={"words": 0})) == (8 * 230, 8)


def test_a_capture_for_another_url_is_not_this_pieces_length(edition1: Edition) -> None:
    cap = Capture(n=1, url="https://elsewhere.example/x", status="ok", captured=NOW, words=9000)
    c = contents(edition1, {1: cap})
    assert c.entries[0].words == (edition1.items[0].mins or 0) * 230
    mine = cap.model_copy(update={"url": edition1.items[0].url})
    assert contents(edition1, {1: mine}).entries[0].words == 9000


def test_size_line_and_here_line(edition1: Edition) -> None:
    c = contents(edition1)
    # 15 pieces with a reading time at 230 words a minute, and 2 known only by our summaries (61 + 44 words)
    assert c.words == sum(x.words for x in c.entries) == 220 * 230 + 61 + 44
    assert size_line(c) == "17 pieces · 50,700 words · about 3 h 40 min"
    assert c.after(6) == (11, contents(edition1).after(6)[1]) and c.after(17) == (11 - 11, 0)
    assert c.after(0)[1] == c.mins
    small = edition1.model_copy(deep=True)
    small.sections = small.sections[:1]
    small.sections[0].items = [Item(kind="news", kicker="k", title="t", body="one two three", why="w")]
    c1 = contents(small)
    assert size_line(c1) == "1 piece · 3 words · about 1 min"
    assert here_line(c1) == "Or one minute, on this page."
    big = small.model_copy(deep=True)
    big.lede = "word " * 230 * 14
    assert here_line(contents(big)) == "Or 15 minutes, on this page."


# --------------------------------------------------------------------------- the sky


def test_sky_has_one_strip_per_day_drawn_from_the_day() -> None:
    w = week("rgcsrrcc")
    w.days[0].precipitation_mm = 1.5  # light rain
    w.days[4].precipitation_mm = 4.0  # steady
    w.days[5].precipitation_mm = 12.0  # heavy
    w.days[2].sunshine_hours = 8.0  # all of an 8-hour day
    w.days[6].sunshine_hours = 2.0
    w.days[7].sunshine_hours = 0.1  # too little to draw
    svg = str(skyline.cover_picture(spires([5]), w, alone=True))
    step = PHONE.width / 8
    # tone for cloud, rain and snow; none for a clear day
    assert svg.count('<rect class="tone"') == 5
    assert f'<rect class="tone" x="{skyline._f(2 * step)}"' not in svg
    # slanted hairlines for rain, closer together the more it rained; dots for snow
    assert [int(n) for n in re.findall(r'fill="url\(#p-rain-(\d+)\)"', svg)] == [14, 9, 5]
    assert svg.count('patternTransform="skewX(-22)"') == 3 and svg.count('<rect class="hair"') == 3
    assert svg.count('fill="url(#p-snow-14)"') == 1 and svg.count('<circle class="flake"') == 1
    # a hollow sun sized by the share of daylight that was sunny
    suns = [
        (float(cx), float(r))
        for cx, r in re.findall(r'<circle class="sun" cx="([\d.]+)" cy="[\d.]+" r="([\d.]+)"', svg)
    ]
    assert [round(cx / step - 0.5) for cx, _ in suns] == [2, 6]
    assert suns[0][1] == PHONE.sun[1] / 2 and PHONE.sun[0] / 2 < suns[1][1] < suns[0][1]
    assert ".sky .sun{fill:none;stroke:var(--ink)" in CSS
    # the wide drawing has its own ids, so one page can hold both
    wide = str(skyline.cover_links(spires([5]), w, {1: "#item-1"}))
    assert set(re.findall(r'id="([^"]+)"', wide)).isdisjoint(re.findall(r'id="([^"]+)"', svg))
    assert set(re.findall(r"url\(#([^)]+)\)", wide)) == set(re.findall(r'id="([^"]+)"', wide))


def test_polar_days_have_a_sun_without_sunrise_or_sunset() -> None:
    w = week("ccccccc")
    for d in w.days:
        d.sunrise = d.sunset = None
        d.sunshine_hours = 18.0
    svg = str(skyline.cover_picture(spires([5]), w, alone=True))
    assert svg.count('<circle class="sun"') == 7 and f'r="{skyline._f(PHONE.sun[1] / 2)}"' in svg
    assert sky.daylight_hours(None, "16:00") is None and sky.daylight_hours("16:00", "08:00") is None
    assert sky.daylight_hours("08:27", "15:33") == pytest.approx(7.1)


@pytest.mark.parametrize(
    ("states", "highs", "words"),
    [
        ("rrrrrgcc", 2.0, "grey and wet until Tuesday, then clear and cold"),
        ("cccccccc", 2.0, "clear and cold all week"),
        ("ggggggg", 17.0, "grey and mild all week"),
        ("rrrrrrrr", 11.0, "wet and cool all week"),
        ("ssssssss", -6.0, "snowy all week"),
        ("ccccccc", None, "clear all week"),
        ("ccrrrrrr", 25.0, "clear until Saturday, then wet and warm"),
        ("ggggssss", -3.0, "grey until Monday, then snowy"),
        ("ccccccgg", 31.0, "clear until Wednesday, then grey and hot"),
        ("rrrcrrcc", -2.0, "grey and wet until Wednesday, then clear and freezing"),  # one day out of line
        ("crcrcrcr", 9.0, "mostly wet and cool"),
        ("rcgsrcgs", 9.0, "mostly snowy"),
        ("rccccccc", 2.0, "mostly clear and cold"),  # a first day alone is not a run
        ("cccccccr", 2.0, "mostly clear and cold"),
    ],
)
def test_week_in_words(states: str, highs: float | None, words: str) -> None:
    w = week(states, highs=highs)
    assert sky.week_in_words(w.days) == words
    assert sky.week_in_words(w.days) == sky.week_in_words(list(w.days))  # deterministic
    assert sky.dateline(w) == f"Tartu · {words}"
    assert len(sky.dateline(w)) <= 62


def test_dateline_of_the_real_week_and_the_sunset(edition1: Edition) -> None:
    assert edition1.weather is not None
    assert sky.dateline(edition1.weather) == "Tartu · grey and wet until Tuesday, then clear and cold"
    assert sky.sunset_line(edition1.weather, edition1.date) == "Sunset in Tartu today: 15:33"
    assert sky.sunset_line(edition1.weather, dt.date(2026, 12, 4)) is None  # not a day we have
    edition1.weather.days[-1].sunset = None
    assert sky.sunset_line(edition1.weather, edition1.date) is None
    assert sky.week_in_words([]) == ""


def test_cover_carries_dateline_ending_and_credit(
    tmp_path: Path, site: SiteConfig, edition1: Edition
) -> None:
    html = render(tmp_path, site, edition1)
    assert '<p class="sky-line">Tartu · grey and wet until Tuesday, then clear and cold</p>' in html
    end = html[html.index('<footer class="end">') :]
    assert '<p class="fin">That is all for this week.</p>' in end
    assert '<p class="sunset">Sunset in Tartu today: 15:33</p>' in end
    assert '<a href="https://open-meteo.com/">Weather data by Open-Meteo.com</a>' in end  # CC BY 4.0
    assert html.count("<h1") == 1 and "<h1>The Loop</h1>" in html


def test_missing_weather_gives_the_neutral_tint_and_no_sky(
    tmp_path: Path, site: SiteConfig, edition1: Edition
) -> None:
    e = edition1.model_copy(update={"weather": None})
    html = render(tmp_path, site, e)
    assert '<html lang="en" class="tint-cloudy">' in html
    for gone in (
        "sky-line",
        'class="days"',
        "Sunset in",
        "Open-Meteo",
        "open-meteo",
        "Tartu",
        "<pattern",
        'class="sun"',
    ):
        assert gone not in html, gone
    assert html.count('<path class="bar"') == 2 * 17  # the skyline needs no weather
    assert (
        'This week&#39;s skyline: 17 pieces as spires, taller is longer; the longest is 36 minutes."' in html
    )
    assert "That is all for this week." in html


@pytest.mark.parametrize(
    ("states", "tint"),
    [("ccccccgg", "clear"), ("ggggggcc", "cloudy"), ("rrrrrgcc", "wet"), ("ssssggcc", "snow")],
)
def test_the_dominant_state_picks_the_tint_on_every_page(
    tmp_path: Path, site: SiteConfig, edition1: Edition, states: str, tint: str
) -> None:
    e = edition1.model_copy(update={"weather": week(states)})
    render(tmp_path, site, e)
    pages = sorted((tmp_path / "out").rglob("*.html"))
    assert len(pages) == 5
    for p in pages:
        assert f'<html lang="en" class="tint-{tint}">' in p.read_text(encoding="utf-8"), p
    assert tint == "cloudy" or f"\n:root.tint-{tint}{{--paper:" in CSS


# --------------------------------------------------------------------------- the sun script


def test_sun_script_is_the_only_script_and_is_wired_by_place(
    tmp_path: Path, site: SiteConfig, edition1: Edition
) -> None:
    place = rd.load(READERS, "richard").reader.place
    html = render(tmp_path, site, edition1, place=place)
    head = html[: html.index("</head>")]
    assert '<html lang="en" class="tint-wet" data-lat="58.38" data-lon="26.73">' in head
    assert re.search(r'<script src="/static/sun\.js\?v=[0-9a-f]{10}"></script>\n</head>', html)
    assert " async" not in head and " defer" not in head and 'type="module"' not in head  # blocking: no flash
    assert (tmp_path / "out/static/sun.js").read_bytes() == (STATIC / "sun.js").read_bytes()
    assert [p.name for p in (tmp_path / "out/static").glob("*.js")] == ["sun.js"]
    about = (tmp_path / "out/about/index.html").read_text(encoding="utf-8")
    assert "one small script" in about and "sun is up over Tartu" in about and "runs no scripts" not in about
    # without a place there is no script at all, and the device's setting decides (the CSS media query)
    bare = render(tmp_path, site, edition1)
    assert "<script" not in bare and "data-lat" not in bare
    assert "runs no scripts" in (tmp_path / "out/about/index.html").read_text(encoding="utf-8")
    assert '@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){' in CSS
    assert '\n:root[data-theme="dark"]{' in CSS


def test_sun_script_is_small_and_self_contained() -> None:
    js = (STATIC / "sun.js").read_text(encoding="utf-8")
    assert len(js.encode()) < 3000
    for banned in (
        "fetch(",
        "XMLHttpRequest",
        "import ",
        "localStorage",
        "cookie",
        "http://",
        "https://",
        "eval(",
        "setInterval",
        "setTimeout",
        "addEventListener",
        "navigator.",
        "geolocation",
    ):
        assert banned not in js, banned
    assert 'setAttribute("data-theme"' in js and "-0.833" in js


TARTU = (58.378, 26.729)


def _node(script: str) -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed: the sun script's maths is not checked here")
    r = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _sun(instants: list[str], lat: float = TARTU[0], lon: float = TARTU[1]) -> list[tuple[float, str]]:
    path = json.dumps(str(STATIC / "sun.js"))
    out = _node(
        f"const s=require({path});const t={json.dumps(instants)};"
        f"console.log(JSON.stringify(t.map(i=>[s.sunElevation({lat},{lon},Date.parse(i)),"
        f"s.edition({lat},{lon},Date.parse(i))])))"
    )
    return [(float(a), str(b)) for a, b in json.loads(out)]


def test_sun_maths_for_tartu() -> None:
    got = _sun(
        ["2026-11-27T10:00:00Z", "2026-11-27T16:00:00Z", "2026-06-21T18:00:00Z", "2026-06-21T23:30:00Z"]
    )
    assert [e for _, e in got] == ["light", "dark", "light", "dark"]
    noon, evening, summer_evening, summer_night = (a for a, _ in got)
    assert 9 < noon < 12  # the low sun of a November noon at 58° north
    assert evening < -15
    assert 5 < summer_evening < 10
    assert -8 < summer_night < -5  # a white night: dark by the rule, but only just below the horizon


def test_sun_maths_agrees_with_the_weeks_sunrise_and_sunset(edition1: Edition) -> None:
    """At the minutes Open-Meteo gives for sunrise and sunset in Tartu, the sun is at the horizon."""
    assert edition1.weather is not None
    tz = dt.timezone(dt.timedelta(hours=2))  # Europe/Tallinn in November
    moments, before, after = [], [], []
    for d in edition1.weather.days:
        for clock, sign in ((d.sunrise, 1), (d.sunset, -1)):
            assert clock
            t = dt.datetime.combine(d.date, dt.time.fromisoformat(clock), tz)
            moments.append(t.isoformat())
            before.append((t - sign * dt.timedelta(minutes=20)).isoformat())  # 20 minutes into the night
            after.append((t + sign * dt.timedelta(minutes=20)).isoformat())  # 20 minutes into the day
    assert len(moments) == 16
    for elevation, _ in _sun(moments):
        assert abs(elevation - (-0.833)) < 0.25, elevation  # within about two minutes of the almanac
    assert {e for _, e in _sun(before)} == {"dark"}
    assert {e for _, e in _sun(after)} == {"light"}


def test_sun_maths_elsewhere() -> None:
    # the equator at an equinox noon: overhead; the poles in their own midwinter: below the horizon all day
    assert _sun(["2026-03-20T12:07:00Z"], 0.0, 0.0)[0][0] > 89
    assert {e for _, e in _sun([f"2026-12-21T{h:02d}:00:00Z" for h in range(0, 24, 3)], 78.2, 15.6)} == {
        "dark"
    }
    assert {e for _, e in _sun([f"2026-06-21T{h:02d}:00:00Z" for h in range(0, 24, 3)], 78.2, 15.6)} == {
        "light"
    }
    # Sydney: mid-afternoon there when it is 04:00 UTC
    assert _sun(["2026-11-27T04:00:00Z"], -33.87, 151.21)[0][1] == "light"
    assert _sun(["2026-11-27T12:00:00Z"], -33.87, 151.21)[0][1] == "dark"


def test_sun_script_sets_the_theme_in_a_page_and_stays_quiet_without_a_place() -> None:
    page = (
        "const src=require('fs').readFileSync(PATH,'utf8');"
        "function run(lat,lon,now){const a={'data-lat':lat,'data-lon':lon};"
        "const el={getAttribute:k=>k in a&&a[k]!==null?a[k]:null,setAttribute:(k,v)=>{a[k]=v}};"
        "const RealDate=Date;const D=class extends RealDate{static now(){return RealDate.parse(now)}};"
        "new Function('window','Date','module',src)({document:{documentElement:el}},D,undefined);"
        "return a['data-theme']||null}"
        "console.log(JSON.stringify([run('58.38','26.73','2026-11-27T10:00:00Z'),"
        "run('58.38','26.73','2026-11-27T16:00:00Z'),run(null,null,'2026-11-27T16:00:00Z'),"
        "run('north','26.73','2026-11-27T16:00:00Z')]))"
    ).replace("PATH", json.dumps(str(STATIC / "sun.js")))
    assert json.loads(_node(page)) == ["light", "dark", None, None]


# --------------------------------------------------------------------------- typography, motion, weight


def test_reading_typography_follows_the_research() -> None:
    assert (
        "--measure:66ch" in CSS
        and ".prose{max-width:var(--measure)}" in CSS
        and ".story{max-width:var(--measure)}" in CSS
    )
    body = re.search(r"\nbody\{([^}]*)\}", CSS)
    assert (
        body and "font-size:1.1875rem" in body.group(1) and "line-height:1.5;" in body.group(1)
    )  # 19 px on phones
    wide = CSS[CSS.index("@media (min-width:720px)") :]
    assert "body{font-size:1.25rem}" in wide  # 20 px on wide screens
    assert ".reading .prose{font-size:1.3125rem}" in READ_CSS  # 21 px for articles on wide screens
    assert ".prose p,.prose li{text-wrap:pretty;hyphens:auto}" in CSS
    assert (
        ".prose > * + *{margin-top:.75em}" in CSS
    )  # space between paragraphs, 1.5 x the line spacing in all
    for sel in (r"\.mast h1,\.title", r"\.lead h2", r"\.item h3", r"\.prose h2", r"\.read-title"):
        rule = re.search(sel + r"\{([^}]*)\}", CSS + READ_CSS)
        assert rule and "text-wrap:balance" in rule.group(1), sel
    assert "text-align:justify" not in CSS + READ_CSS and "text-indent" not in CSS + READ_CSS  # ragged right
    assert not re.search(r"font-size:\d+px", CSS + READ_CSS)  # type is in rem: the reader's setting scales it
    mast = re.search(r"\.mast h1,\.title\{([^}]*)\}", CSS)
    assert mast and "font-size:2.125rem" in mast.group(1)  # the masthead is small: 34 px, 46 px when wide
    assert ".mast h1,.title{font-size:2.875rem}" in wide
    sizes = [float(x) for x in re.findall(r"font-size:([\d.]+)rem", CSS + READ_CSS)]
    assert min(sizes) >= 0.875 and max(sizes) <= 2.875  # nothing under 14 px, nothing shouting


def test_nothing_moves() -> None:
    for css in (CSS, READ_CSS):
        rest = css.replace(
            "@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;"
            "animation:none!important;scroll-behavior:auto!important}}",
            "",
        )
        for banned in (
            "transition",
            "animation",
            "@keyframes",
            "scroll-behavior",
            "view-transition",
            "position:sticky",
            "position:fixed",
        ):
            assert banned not in rest, banned


def test_wider_text_spacing_cannot_clip_text() -> None:
    """WCAG 1.4.12: no box that holds text has a fixed height or hides what overflows it."""
    for css in (CSS, READ_CSS):
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
            if sel.strip() == ".vh":  # the one deliberately hidden heading
                continue
            assert "overflow:hidden" not in body and "max-height" not in body and "line-clamp" not in body, (
                sel
            )
            assert "text-overflow" not in body, sel
            if "::" in sel:  # drawn marks (the arrow), not boxes that hold text
                continue
            for value in re.findall(r"(?:^|;)height:([^;]+)", body):
                assert value == "auto", (sel, value)


def test_cover_weighs_at_most_150_kb_with_its_fonts(
    tmp_path: Path, site: SiteConfig, edition1: Edition
) -> None:
    place = rd.load(READERS, "richard").reader.place
    render(tmp_path, site, edition1, place=place)
    out = tmp_path / "out"
    text = sum(
        len(gzip.compress((out / f).read_bytes(), 9))
        for f in ("index.html", "static/style.css", "static/sun.js")
    )
    # what the cover's text needs: the display face, the text face and its italic (dateline, why-lines)
    fonts = sum(
        (out / "static/fonts" / f).stat().st_size
        for f in (
            "fraunces-latin-opsz-wght.woff2",
            "source-serif-4-latin-400.woff2",
            "source-serif-4-latin-400-italic.woff2",
        )
    )
    assert text + fonts <= 150_000, (text, fonts)
    assert text < 20_000
    # the cover must not pull in the semibold text face: its strong text is set in the display face
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "<strong" not in html
    assert ".skyline figcaption b{font-family:var(--display)" in CSS and ".why b" in CSS
