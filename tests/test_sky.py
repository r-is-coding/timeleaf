"""Plain paper under a live sky (docs/DESIGN.md, proposal 0008): no drawings, the size of the read in
words, and the sun script that picks the edition and colours the paper."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.conftest import READERS, ROOT
from timeleaf import readers as rd
from timeleaf import sky
from timeleaf.build.render import SiteConfig, build, contents, here_line, length, size_line
from timeleaf.models import Capture, Edition, Item

STATIC = ROOT / "src/timeleaf/build/static"
CSS = (STATIC / "style.css").read_text(encoding="utf-8")
READ_CSS = (STATIC / "read.css").read_text(encoding="utf-8")
SUN_JS = (STATIC / "sun.js").read_text(encoding="utf-8")
NOW = dt.datetime(2026, 11, 27, 7, 0, tzinfo=dt.UTC)


@pytest.fixture
def site() -> SiteConfig:
    return SiteConfig.model_validate_json((ROOT / "config/site.json").read_text(encoding="utf-8"))


def render(tmp_path: Path, site: SiteConfig, e: Edition, **kw: object) -> str:
    ed = tmp_path / "ed"
    ed.mkdir(exist_ok=True)
    (ed / f"{e.date.isoformat()}.json").write_text(e.model_dump_json(), encoding="utf-8")
    build(ed, tmp_path / "out", site, paper_name="The Loop", **kw)  # type: ignore[arg-type]
    return (tmp_path / "out/index.html").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- no drawings


def test_nothing_is_drawn_anywhere(tmp_path: Path, site: SiteConfig, edition1: Edition) -> None:
    """Proposal 0008: no spire, strip, hairline, dot or drawn sun; the size of the read is said in words."""
    place = rd.load(READERS, "richard").reader.place
    render(tmp_path, site, edition1, place=place, library=tmp_path / "no-library")
    pages = list((tmp_path / "out").rglob("*.html"))
    assert len(pages) > 15  # the cover, the inner pages and a reading-room page for every linked piece
    for p in pages:
        html = p.read_text(encoding="utf-8")
        for gone in ("<svg", "<figure", "skyline", "spire", "sky-line", 'class="tint-', "Red spires"):
            assert gone not in html, (p.name, gone)
    for css in (CSS, READ_CSS):
        for gone in ("skyline", "spire", "tint-", ".sky ", "strip-sky", "sky-wide", "fill:"):
            assert gone not in css, gone
    assert not (ROOT / "src/timeleaf/build/skyline.py").exists()
    cover = (tmp_path / "out/index.html").read_text(encoding="utf-8")
    c = contents(edition1)
    assert f'<p class="size"><b>{size_line(c)}.</b> {here_line(c)}</p>' in cover
    for x in c.entries:
        if x.mins:
            assert f'<span class="m">{x.mins} min</span>' in cover
    read = (tmp_path / "out/read/2026-11-27/6/index.html").read_text(encoding="utf-8")
    assert '<a href="/editions/2026-11-27/#index">Index</a>' in read
    assert re.search(r'<p class="where">[^<]+ · 6 of 17', read)


def test_the_week_is_no_longer_told_and_the_sunset_is_the_editions_day(
    tmp_path: Path, site: SiteConfig, edition1: Edition
) -> None:
    assert edition1.weather is not None
    assert sky.sunset_line(edition1.weather, edition1.date) == "Sunset in Tartu that day: 15:33"
    assert sky.sunset_line(edition1.weather, dt.date(2020, 1, 1)) is None
    html = render(tmp_path, site, edition1)
    assert '<p class="sunset">Sunset in Tartu that day: 15:33</p>' in html
    assert "Weather data by Open-Meteo.com" in html  # the credit stays wherever their data is shown
    for gone in ("until Tuesday", "all week", "grey and wet", "The week's weather"):
        assert gone not in html, gone
    bare = render(tmp_path, site, edition1.model_copy(update={"weather": None}))
    assert "Sunset" not in bare and "Open-Meteo" not in bare
    assert not hasattr(sky, "tint") and not hasattr(sky, "dateline") and not hasattr(sky, "week_in_words")


# --------------------------------------------------------------------------- the size of the read


def test_length_comes_from_the_best_source(edition1: Edition) -> None:
    item = edition1.items[0].model_copy(update={"mins": 8, "body": "five words in this summary"})
    cap = Capture(n=1, url=item.url or "", status="ok", captured=NOW, html="<p>x</p>", words=4000)
    assert length(item, cap) == (4000, 18)  # counted from the captured text
    assert length(item) == (8 * 230, 8)  # the reading time the source gave
    assert length(item.model_copy(update={"mins": None})) == (5, None)  # our summary: a length, but no time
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


# --------------------------------------------------------------------------- the sun script


def test_sun_script_is_the_only_script_and_is_wired_by_place(
    tmp_path: Path, site: SiteConfig, edition1: Edition
) -> None:
    place = rd.load(READERS, "richard").reader.place
    html = render(tmp_path, site, edition1, place=place)
    head = html[: html.index("</head>")]
    assert '<html lang="en" data-lat="58.38" data-lon="26.73">' in head
    assert re.search(r'<script src="/static/sun\.js\?v=[0-9a-f]{10}"></script>\n</head>', html)
    assert " async" not in head and " defer" not in head and 'type="module"' not in head  # blocking: no flash
    assert (tmp_path / "out/static/sun.js").read_bytes() == (STATIC / "sun.js").read_bytes()
    assert [p.name for p in (tmp_path / "out/static").glob("*.js")] == ["sun.js"]
    about = (tmp_path / "out/about/index.html").read_text(encoding="utf-8")
    assert (
        "one small script" in about
        and "where the sun is over Tartu" in about
        and "runs no scripts" not in about
    )
    # without a place there is no script at all, and the device's setting decides (the CSS media query)
    bare = render(tmp_path, site, edition1)
    assert "<script" not in bare and "data-lat" not in bare
    assert "runs no scripts" in (tmp_path / "out/about/index.html").read_text(encoding="utf-8")
    assert '@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){' in CSS
    assert '\n:root[data-theme="dark"]{' in CSS


def test_sun_script_is_small_and_self_contained() -> None:
    js = SUN_JS
    assert len(gzip.compress(js.encode(), 9)) < 3500
    # One request, to the site's own /sky.json, and only on a page that asks for it (data-sky).
    assert js.count("fetch(") == 1 and 'root.fetch("/sky.json"' in js
    assert 'el.getAttribute("data-sky") === "/sky.json"' in js
    for banned in (
        "XMLHttpRequest",
        "import ",
        "localStorage",
        "cookie",
        "http://",
        "https://",
        "eval(",
        "setInterval",
        "setTimeout",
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
    r = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30, check=False
    )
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


# --------------------------------------------------------------------------- the colour of the sky


def _palettes(cases: list[tuple[float, dict[str, object] | None]]) -> list[dict[str, str]]:
    """``palette(elevation, weather)`` for each case. The cases go in on stdin: there can be thousands."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed: the sky's colours are not checked here")
    script = (
        f"const s=require({json.dumps(str(STATIC / 'sun.js'))});"
        "const c=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        "console.log(JSON.stringify(c.map(x=>s.palette(x[0],x[1]===null?undefined:x[1]))))"
    )
    r = subprocess.run(
        [node, "-e", script], input=json.dumps(cases), capture_output=True, text=True, timeout=60, check=False
    )
    assert r.returncode == 0, r.stderr
    return list(json.loads(r.stdout))


def _tokens(selector: str) -> dict[str, str]:
    blocks = re.findall(re.escape(selector) + r"\{([^}]*)\}", CSS)
    found = [t for t in (dict(re.findall(r"--(\w+):(#[0-9a-f]{6})", b)) for b in blocks) if t]
    assert len(found) == 1, selector
    return found[0]


def _lum(colour: str) -> float:
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_a_fixed_sky_gives_a_fixed_paper() -> None:
    """The same sun and weather always give the same colours (these are the values of 2026-11-29)."""
    noon, overcast, sunset, rain_dusk, snow_night, clear_night = _palettes(
        [
            (10, None),
            (10, {"cloud": 0.9}),
            (0.5, {"cloud": 0.1}),
            (-2, {"cloud": 1, "kind": "rain"}),
            (-20, {"cloud": 1, "kind": "snow"}),
            (-30, None),
        ]
    )
    assert noon == {
        "theme": "light",
        "sky": "#8cb8e4",
        "paper": "#dae3e9",
        "wash": "#d8e1e7",
        "muted": "#464643",
        "rule": "#b9c0c4",
    }
    assert (overcast["sky"], overcast["paper"]) == ("#b9c6d2", "#e3e6e5")
    assert (sunset["sky"], sunset["paper"]) == ("#c9a39f", "#e7dfdb")
    assert (rain_dusk["theme"], rain_dusk["sky"], rain_dusk["paper"]) == ("dark", "#3e424a", "#20232b")
    assert (snow_night["sky"], snow_night["paper"]) == ("#30333c", "#1b1f26")
    assert (clear_night["sky"], clear_night["paper"]) == ("#090d1c", "#0f121c")
    # a clear noon is bluer than an overcast one, and both differ from the neutral paper without the script
    assert noon["paper"] != overcast["paper"] != _tokens("\n:root")["paper"]


def test_weather_that_is_not_known_or_not_sane_is_a_clear_sky() -> None:
    clear = _palettes([(10, None)])[0]
    odd: list[tuple[float, dict[str, object] | None]] = [
        (10, {}),
        (10, {"cloud": "lots"}),
        (10, {"cloud": -3}),
        (10, {"kind": "frogs"}),
        (10, {"kind": "cloud"}),
        (10, {"kind": "constructor"}),
    ]
    assert all(p == clear for p in _palettes(odd))
    full, over = _palettes([(10, {"cloud": 1}), (10, {"cloud": 7})])
    assert full == over != clear
    # rain never falls from a clear sky: it brings its own cloud
    assert (
        _palettes([(10, {"cloud": 0, "kind": "rain"})])[0]
        == _palettes([(10, {"cloud": 0.85, "kind": "rain"})])[0]
    )


def test_text_keeps_its_contrast_under_every_sky() -> None:
    """docs/DESIGN.md: text 7:1 or better, the accent 4.5:1 or better, for every sun height and weather."""
    day, night = _tokens("\n:root"), _tokens('\n:root[data-theme="dark"]')
    cases: list[tuple[float, dict[str, object] | None]] = []
    for half_degrees in range(-60, 131):  # the sun from 30 below the horizon to 65 above, every half degree
        for cloud in (0, 0.25, 0.5, 0.75, 1):
            for kind in (None, "rain", "snow", "fog"):
                cases.append((half_degrees / 2, {"cloud": cloud, "kind": kind}))
    got = _palettes(cases)
    assert len(got) == 3820
    for (elev, weather), p in zip(cases, got, strict=True):
        ed = night if p["theme"] == "dark" else day
        assert p["theme"] == ("dark" if elev < -0.833 else "light")
        where = (elev, weather)
        assert _contrast(ed["ink"], p["paper"]) >= 7, where
        assert _contrast(p["muted"], p["paper"]) >= 7, where
        assert _contrast(ed["accent"], p["paper"]) >= 4.5, where
        assert _contrast(ed["ink"], p["wash"]) >= 7, where  # form fields and preformatted text
        for text in (ed["accent"], p["muted"]):
            assert _contrast(text, p["wash"]) >= 4.5, where
        assert _contrast(p["rule"], p["paper"]) < 3, "hairlines are decoration and must stay quiet"
    # "clear to see" (owner, Q24): at a clear noon the paper has visibly moved toward the sky
    noon = _palettes([(10, None)])[0]
    assert _contrast(noon["paper"], day["paper"]) > 1.08


def test_the_script_and_the_stylesheet_agree_on_the_editions_own_colours() -> None:
    path = json.dumps(str(STATIC / "sun.js"))
    js = json.loads(_node(f"console.log(JSON.stringify(require({path}).EDITIONS))"))

    def as_hex(rgb: list[int]) -> str:
        return "#" + "".join(f"{v:02x}" for v in rgb)

    for theme, selector in (("light", "\n:root"), ("dark", '\n:root[data-theme="dark"]')):
        css = _tokens(selector)
        for token in ("paper", "ink", "accent"):
            assert as_hex(js[theme][token]) == css[token], (theme, token)
    assert _tokens('@media (prefers-color-scheme:dark){:root:not([data-theme="light"])') == _tokens(
        '\n:root[data-theme="dark"]'
    ), "the two night-edition blocks must stay identical"


def test_without_the_script_the_page_is_on_neutral_paper_that_meets_wcag() -> None:
    for selector in ("\n:root", '\n:root[data-theme="dark"]'):
        t = _tokens(selector)
        for text in ("ink", "muted"):
            assert _contrast(t[text], t["paper"]) >= 7, (selector, text)
        assert _contrast(t["accent"], t["paper"]) >= 4.5, selector
        assert _contrast(t["ink"], t["wash"]) >= 7, selector
    # the strip of sky on top is only there when the script has said what colour the sky is
    assert "border-top:10px solid var(--sky,transparent)" in CSS
    assert "--sky:" not in CSS


def test_the_page_wears_the_sky_once_it_is_open() -> None:
    page = (
        "const src=require('fs').readFileSync(PATH,'utf8');"
        "function run(now){const a={'data-lat':'58.38','data-lon':'26.73'};const st={};"
        "const el={getAttribute:k=>k in a?a[k]:null,setAttribute:(k,v)=>{a[k]=v},"
        "style:{setProperty:(k,v)=>{st[k]=v}}};"
        "const RealDate=Date;const D=class extends RealDate{static now(){return RealDate.parse(now)}};"
        "new Function('window','Date','module',src)({document:{documentElement:el}},D,undefined);"
        "return [a['data-theme'],st]}"
        "console.log(JSON.stringify([run('2026-11-27T10:00:00Z'),run('2026-11-27T22:00:00Z')]))"
    ).replace("PATH", json.dumps(str(STATIC / "sun.js")))
    (day_theme, day), (night_theme, night) = json.loads(_node(page))
    assert (day_theme, night_theme) == ("light", "dark")
    assert set(day) == set(night) == {"--sky", "--paper", "--wash", "--muted", "--rule"}
    assert all(re.fullmatch(r"#[0-9a-f]{6}", v) for v in [*day.values(), *night.values()])
    assert _lum(day["--paper"]) > 0.6 and _lum(night["--paper"]) < 0.02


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
    # what the cover's text needs: the display face, the text face and its italic (why-lines)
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
    assert ".size b{font-family:var(--display)" in CSS and ".why b" in CSS


# --------------------------------------------------------------------------- the weather now (step 3)


def test_the_weather_line_is_about_now() -> None:
    path = json.dumps(str(STATIC / "sun.js"))
    cases = [
        {"place": "Tartu", "words": "overcast", "temp": 2.4, "cloud": 0.9},
        {"place": "Tartu", "words": "snow", "temp": -3.6, "cloud": 1},
        {"place": "Tartu", "words": "clear", "temp": -0.4, "cloud": 0},
        {"place": "Tartu", "words": "clear"},
        {"error": "no weather"},
        None,
    ]
    got = json.loads(
        _node(f"const s=require({path});console.log(JSON.stringify({json.dumps(cases)}.map(s.nowLine)))")
    )
    assert got == [
        "Tartu \u00b7 overcast, 2\u00a0\u00b0C",
        "Tartu \u00b7 snow, \u22124\u00a0\u00b0C",
        "Tartu \u00b7 clear, 0\u00a0\u00b0C",
        None,
        None,
        None,
    ]


def test_the_page_asks_the_site_once_and_greys_for_the_weather() -> None:
    """In a page with data-sky: one request to /sky.json; its answer re-colours and fills the line."""
    page = (
        "const src=require('fs').readFileSync(PATH,'utf8');"
        "async function run(sky,answer){const a={'data-lat':'58.38','data-lon':'26.73'};if(sky)a['data-sky']=sky;"  # noqa: E501 - a line of the script under test
        "const st={};const asked=[];const line={textContent:'',hidden:true};"
        "const el={getAttribute:k=>k in a?a[k]:null,setAttribute:(k,v)=>{a[k]=v},style:{setProperty:(k,v)=>{st[k]=v}}};"  # noqa: E501 - a line of the script under test
        "const doc={documentElement:el,querySelectorAll:()=>[line]};"
        "const fetch=(u,o)=>{asked.push(u);return Promise.resolve({ok:answer!==null,json:()=>Promise.resolve(answer)})};"  # noqa: E501 - a line of the script under test
        "const RealDate=Date;const D=class extends RealDate{static now(){return RealDate.parse('2026-11-27T10:00:00Z')}};"  # noqa: E501 - a line of the script under test
        "const first={};new Function('window','Date','module',src)({document:doc,fetch:(u,o)=>{Object.assign(first,st);return fetch(u,o)}},D,undefined);"  # noqa: E501 - a line of the script under test
        "await new Promise(r=>setTimeout(r,20));return {asked,first:first['--paper']||st['--paper'],paper:st['--paper'],line:line.hidden?null:line.textContent}}"  # noqa: E501 - a line of the script under test
        "(async()=>{const w={place:'Tartu',words:'rain',temp:3,cloud:1,kind:'rain'};"
        "console.log(JSON.stringify([await run('/sky.json',w),await run('/sky.json',null),await run(null,w),await run('https://elsewhere.example/x',w)]))})()"  # noqa: E501 - a line of the script under test
    ).replace("PATH", json.dumps(str(STATIC / "sun.js")))
    live, failed, public, odd = json.loads(_node(page))
    assert live["asked"] == ["/sky.json"] and live["line"] == "Tartu \u00b7 rain, 3\u00a0\u00b0C"
    assert live["paper"] != live["first"], "rain greys the clear-sky paper"
    assert failed["asked"] == ["/sky.json"] and failed["line"] is None and failed["paper"] == failed["first"]
    assert public["asked"] == [] and odd["asked"] == [], "the public paper and any other address ask nothing"


def test_the_private_build_ships_the_sky_worker_for_the_readers_place_only(
    tmp_path: Path, site: SiteConfig, edition1: Edition
) -> None:
    from timeleaf.build.render import sky_worker
    from timeleaf.models import Place

    place = rd.load(READERS, "richard").reader.place
    assert place is not None
    render(tmp_path, site, edition1, place=place, library=tmp_path / "no-library")
    worker = (tmp_path / "out/_worker.js").read_text(encoding="utf-8")
    assert 'const PLACE = { name: "Tartu", latitude: 58.38, longitude: 26.73 };' in worker
    assert "__" not in worker.replace("__proto__", "")
    assert 'const USER_AGENT = "timeleaf/' in worker and "Mozilla" not in worker
    # one fixed place: nothing from the request chooses where the weather is asked for
    assert worker.count("api.open-meteo.com") == 1 and "searchParams" not in worker
    assert 'if (url.pathname !== "/sky.json") return env.ASSETS.fetch(request);' in worker
    assert 'redirect: "manual"' in worker and "console." not in worker
    cover = (tmp_path / "out/index.html").read_text(encoding="utf-8")
    assert 'data-sky="/sky.json"' in cover and '<p class="now" hidden></p>' in cover
    assert "The weather now and the sunset time for Tartu" in cover
    # the public build, and a private build without a place, ship no worker and ask for no weather
    public = render(tmp_path, site, edition1, place=place)
    assert not (tmp_path / "out/_worker.js").exists()
    assert "data-sky" not in public and 'class="now"' not in public
    render(tmp_path, site, edition1, library=tmp_path / "no-library")
    assert not (tmp_path / "out/_worker.js").exists()
    with pytest.raises(ValueError, match="cannot be written"):
        sky_worker(Place(name='Tar"tu', latitude=1, longitude=2, timezone="UTC"))


def test_the_sky_worker_describes_the_weather(tmp_path: Path) -> None:
    """Run the worker under node with a made-up Open-Meteo answer and no network."""
    from timeleaf.build.render import sky_worker
    from timeleaf.models import Place

    js = sky_worker(Place(name="Tartu", latitude=58.378, longitude=26.729, timezone="Europe/Tallinn"))
    mod = tmp_path / "worker.mjs"
    mod.write_text(js, encoding="utf-8")
    script = (
        "const store=new Map();globalThis.caches={default:{match:async k=>store.get(k.url)?.clone(),put:async(k,v)=>{store.set(k.url,v)}}};"  # noqa: E501 - a line of the script under test
        "const asked=[];const answers=JSON.parse(process.argv[1]);"
        "globalThis.fetch=async(u,o)=>{asked.push([String(u),o.headers['User-Agent']]);const a=answers.shift();"  # noqa: E501 - a line of the script under test
        "return new Response(JSON.stringify(a.body),{status:a.status})};"
        "const w=(await import(process.argv[2])).default;"
        "const env={ASSETS:{fetch:async r=>new Response('asset '+new URL(r.url).pathname)}};const ctx={waitUntil:p=>p};"  # noqa: E501 - a line of the script under test
        "const out=[];for(const p of ['/sky.json','/sky.json','/','/sky.json?lat=0']){"
        "const r=await w.fetch(new Request('https://timeleaf.pages.dev'+p),env,ctx);out.push([r.status,await r.text()]);store.clear()}"  # noqa: E501 - a line of the script under test
        "console.log(JSON.stringify({out,asked}))"
    )
    answers = [
        {"status": 200, "body": {"current": {"temperature_2m": 1.6, "cloud_cover": 96, "weather_code": 3}}},
        {
            "status": 200,
            "body": {"current": {"temperature_2m": -2.2, "cloud_cover": 100, "weather_code": 73}},
        },
        {"status": 500, "body": {}},
    ]
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run(
        [node, "--input-type=module", "-e", script, json.dumps(answers), mod.as_uri()],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    (s1, b1), (s2, b2), (s3, b3), (s4, b4) = got["out"]
    assert (s1, json.loads(b1)) == (
        200,
        {"place": "Tartu", "cloud": 0.96, "kind": None, "words": "overcast", "temp": 2},
    )
    assert (s2, json.loads(b2)) == (
        200,
        {"place": "Tartu", "cloud": 1, "kind": "snow", "words": "snow", "temp": -2},
    )
    assert (s3, b3) == (200, "asset /")
    assert s4 == 503 and json.loads(b4) == {"error": "no weather"}
    assert len(got["asked"]) == 3
    for url, ua in got["asked"]:
        assert url.startswith("https://api.open-meteo.com/v1/forecast?latitude=58.38&longitude=26.73&")
        assert ua.startswith("timeleaf/")
