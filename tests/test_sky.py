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


def test_no_weather_anywhere(tmp_path: Path, site: SiteConfig, edition1: Edition) -> None:
    """Owner, 2026-12-17: no weather on the page at all, neither the week's nor the present."""
    place = rd.load(READERS, "richard").reader.place
    html = render(tmp_path, site, edition1, place=place)
    about = (tmp_path / "out/about/index.html").read_text(encoding="utf-8")
    for page in (html, about):
        for gone in ("Open-Meteo", "Sunset in", 'class="now"', 'class="sunset"', "data-sky", "weather now"):
            assert gone not in page, gone
    assert not (tmp_path / "out/_worker.js").exists()
    assert "weather" not in Edition.model_fields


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
    assert '<html lang="en" data-lat="58.38" data-lon="26.73" data-tz="Europe/Tallinn">' in head
    assert re.search(r'<script src="/static/sun\.js\?v=[0-9a-f]{10}"></script>\n</head>', html)
    assert " async" not in head and " defer" not in head and 'type="module"' not in head  # blocking: no flash
    assert (tmp_path / "out/static/sun.js").read_bytes() == (STATIC / "sun.js").read_bytes()
    assert [p.name for p in (tmp_path / "out/static").glob("*.js")] == ["sun.js"]
    about = (tmp_path / "out/about/index.html").read_text(encoding="utf-8")
    assert (
        "one small script" in about
        and "which time zone your device is set to" in about
        and "has over <span data-place>Tartu</span>" in about
        and "runs no scripts" not in about
    )
    assert " · <span data-place>Tartu</span></span>" in html
    # without a place there is no script at all, and the device's setting decides (the CSS media query)
    bare = render(tmp_path, site, edition1)
    assert "<script" not in bare and "data-lat" not in bare
    assert "runs no scripts" in (tmp_path / "out/about/index.html").read_text(encoding="utf-8")
    assert '@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){' in CSS
    assert '\n:root[data-theme="dark"]{' in CSS


def test_sun_script_is_small_and_self_contained() -> None:
    js = SUN_JS
    assert len(gzip.compress(js.encode(), 9)) < 9000
    # It asks nothing of anyone: no weather (owner, 2026-12-17).
    assert "fetch(" not in js and "sky.json" not in js and "data-sky" not in js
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


# Sunrise and sunset in Tartu, 20-27 November 2026, as Open-Meteo gave them for edition 1.
TARTU_SUN = [
    ("2026-11-20", "08:12", "15:44"),
    ("2026-11-21", "08:14", "15:42"),
    ("2026-11-22", "08:16", "15:40"),
    ("2026-11-23", "08:19", "15:39"),
    ("2026-11-24", "08:21", "15:37"),
    ("2026-11-25", "08:23", "15:36"),
    ("2026-11-26", "08:25", "15:34"),
    ("2026-11-27", "08:27", "15:33"),
]


def test_sun_maths_agrees_with_the_almanacs_sunrise_and_sunset() -> None:
    """At the minutes given for sunrise and sunset in Tartu, the sun is at the horizon."""
    tz = dt.timezone(dt.timedelta(hours=2))  # Europe/Tallinn in November
    moments, before, after = [], [], []
    for day, *clocks in TARTU_SUN:
        for clock, sign in zip(clocks, (1, -1), strict=True):
            t = dt.datetime.combine(dt.date.fromisoformat(day), dt.time.fromisoformat(clock), tz)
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


def _city(zone: str) -> dict[str, object] | None:
    path = json.dumps(str(STATIC / "sun.js"))
    found: dict[str, object] | None = json.loads(
        _node(f"console.log(JSON.stringify(require({path}).cityOf({json.dumps(zone)})))")
    )
    return found


def test_every_time_zone_has_its_main_city() -> None:
    assert _city("Europe/Lisbon") == {"name": "Lisbon", "lat": 39, "lon": -9}
    assert _city("America/Argentina/Buenos_Aires") == {"name": "Buenos Aires", "lat": -35, "lon": -58}
    # an older name, which some browsers still report, gives the city's present one
    assert _city("Asia/Calcutta") == _city("Asia/Kolkata") == {"name": "Kolkata", "lat": 23, "lon": 88}
    # no city, no match on part of a name, nothing odd from an odd value
    for zone in ("UTC", "Etc/GMT-2", "Europe", "Lisbon", ""):
        assert _city(zone) is None, zone
    table = SUN_JS[SUN_JS.index("ZONES:begin") : SUN_JS.index("ZONES:end")]
    entries = re.findall(r"([A-Z][\w+-]*(?:/[\w+-]+)+) (-?[\d.]+) (-?[\d.]+);", table)
    assert len(entries) > 400
    assert all(abs(float(lat)) <= 90 and abs(float(lon)) <= 180 for _, lat, lon in entries)
    zones = {z for z, _, _ in entries}
    old = re.findall(r"([\w/+-]+)>([\w/+-]+);", table)
    assert len(old) > 30 and all(new in zones and name not in zones for name, new in old)


def test_the_place_follows_the_device() -> None:
    page = (
        "const src=require('fs').readFileSync(PATH,'utf8');"
        "function run(zone,home){const a={'data-lat':'58.38','data-lon':'26.73','data-tz':home};"
        "const spots=[{textContent:'Tartu'},{textContent:'Tartu'}];let ready=null;"
        "const el={getAttribute:k=>k in a?a[k]:null,setAttribute:(k,v)=>{a[k]=v}};"
        "const doc={documentElement:el,addEventListener:(n,f)=>{if(n==='DOMContentLoaded')ready=f},"
        "querySelectorAll:q=>q==='[data-place]'?spots:[]};"
        "const D={now:()=>Date.parse('2026-11-27T16:00:00Z')};"
        "const I={DateTimeFormat:()=>{if(zone==='broken')throw new Error('no');"
        "return {resolvedOptions:()=>({timeZone:zone})}}};"
        "new Function('window','Date','module','Intl',src)({document:doc},D,undefined,I);"
        "if(ready)ready();return [a['data-theme'],...spots.map(s=>s.textContent)]}"
        "console.log(JSON.stringify([run('Europe/Tallinn','Europe/Tallinn'),"
        "run('Europe/Lisbon','Europe/Tallinn'),run('America/New_York','Europe/Tallinn'),"
        "run('UTC','Europe/Tallinn'),run(undefined,'Europe/Tallinn'),run('broken','Europe/Tallinn'),"
        "run('Europe/Lisbon',null)]))"
    ).replace("PATH", json.dumps(str(STATIC / "sun.js")))
    home = ["dark", "Tartu", "Tartu"]  # 18:00 in Tartu, after sunset
    assert json.loads(_node(page)) == [
        home,
        ["light", "Lisbon", "Lisbon"],
        ["light", "New York", "New York"],
        home,
        home,
        home,
        home,
    ]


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
    """The same sun always gives the same colours (these are the values of 2026-11-29)."""
    noon, clear_night = _palettes([(10, None), (-30, None)])
    assert noon == {
        "theme": "light",
        "sky": "#8cb8e4",
        "paper": "#dae3e9",
        "wash": "#d8e1e7",
        "muted": "#464643",
        "rule": "#b9c0c4",
    }
    assert (clear_night["sky"], clear_night["paper"]) == ("#090d1c", "#0f121c")
    assert noon["paper"] != _tokens("\n:root")["paper"]


def test_weather_plays_no_part_in_the_colour() -> None:
    clear = _palettes([(10, None)])[0]
    weathers: list[tuple[float, dict[str, object] | None]] = [
        (10, {"cloud": 1}),
        (10, {"cloud": 1, "kind": "rain"}),
        (10, {"kind": "snow"}),
    ]
    assert all(p == clear for p in _palettes(weathers))


def test_text_keeps_its_contrast_under_every_sky() -> None:
    """docs/DESIGN.md: text 7:1 or better, the accent 4.5:1 or better, for every sun height."""
    day, night = _tokens("\n:root"), _tokens('\n:root[data-theme="dark"]')
    cases: list[tuple[float, dict[str, object] | None]] = []
    for half_degrees in range(-60, 131):  # the sun from 30 below the horizon to 65 above, every half degree
        cases.append((half_degrees / 2, None))
    got = _palettes(cases)
    assert len(got) == 191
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
    # the nameplate is the one large thing (proposal 0009 A): 44 px on a phone, 64 px when wide
    assert ".title{font-size:2.875rem}" in wide and ".mast h1{font-size:4rem}" in wide
    sizes = [float(x) for x in re.findall(r"font-size:([\d.]+)rem", CSS + READ_CSS)]
    assert min(sizes) >= 0.875 and max(sizes) <= 4  # nothing under 14 px; only the nameplate is large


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
