# Design: plain paper, live sky

**Status:** Proposal [0008](proposals/0008-plain-paper-live-sky.md) implemented 2026-11-30 (decisions in [DECISIONS.md](proposals/DECISIONS.md), round 4): the drawings are gone, the paper follows the sun, and on the private paper the live weather greys it and is told in one line. Replaces "Skyline" (proposal 0004), keeping its type and its usability rules.
**Serves:** design values 13–15 and US-1, US-2, US-11, US-12 in [PRINCIPLES.md](PRINCIPLES.md)
**Research:** [design/research-2026-11.md](design/research-2026-11.md)
**Lives in:** `src/timeleaf/build/render.py` (lengths and sizes), `src/timeleaf/sky.py` (the sunset line), `src/timeleaf/build/templates/`, `src/timeleaf/build/static/` (`style.css`, `read.css`, `sun.js`), `src/timeleaf/fetch/weather.py`

## The principle

**Plain paper. The only special thing is real: the sky over the reader's city, now.** Three rules follow:

1. **No drawings.** No spires, charts, strips or icons. What an edition holds, and how long it takes, is said in words.
2. **One tie to the physical world: the sky.** The paper takes a share of the colour the sky has at this moment, and the day or night edition follows the real sun.
3. **Everything else is quiet.** One ink, one accent, generous space, a small masthead, nothing that moves.

## The size of the read

Under the lede: "**17 pieces · 50,700 words · about 3 h 40 min.** Or five minutes, on this page." Each index row ends with the piece's minutes. A reading-room page says "Front page · 6 of 17 · 12 min" above the article and "11 pieces left · about 2 h 20 min" below it.

Lengths are real: counted from the captured text where there is one, else the reading time the source gave, else the length of the paper's own summary (and then no minutes are claimed). `length()` and `contents()` in `build/render.py`.

## The sky

`static/sun.js` is the site's **only script** (under 3.5 KB compressed, no dependencies, served from the site). When a page opens it:

1. reads `data-lat` and `data-lon` from `<html>` (the reader's `place`, rounded to two decimals);
2. computes the sun's elevation for this instant (the Astronomical Almanac's low-precision formulas);
3. sets `data-theme="dark"` when the sun is more than 0.833° below the horizon (sunrise and sunset by the standard definition), else `"light"`;
4. works out the colour of the sky (`skyColour`) and sets five colours on `<html>`: `--sky`, `--paper`, `--wash`, `--muted`, `--rule`.

5. on the private paper only (`<html data-sky="/sky.json">`), asks the site's own `/sky.json` once; when the answer comes, it works out the palette again with the weather and fills the masthead's line (`.now`), "Tartu · overcast, 2 °C".

It stores nothing and asks no other site. On the public paper it makes no request at all.

**The colour of the sky** is the clear-sky colour for the sun's height, between ten fixed points:

| Sun | −18° | −12° | −6° | −3° | −0.8° | 1.5° | 4° | 10° | 30° | 60° |
|---|---|---|---|---|---|---|---|---|---|---|
| Sky | `#090d1c` | `#0e142c` | `#202a52` | `#4e4a78` | `#b08ca0` | `#e2b8a0` | `#bacee4` | `#8cb8e4` | `#629ee0` | `#5092de` |

and then, when the weather is known, pulled toward grey: by cloud cover (toward `#c4c9ce` by day, `#22252c` by night), and further by rain (`#808a93` / `#181b21`), snow (`#e4e8ec` / `#3a3e48`) or fog (`#d0d2d0` / `#2e3034`). On the public paper, and until `/sky.json` answers, the sky is the clear one for that hour; the paper then shifts once to the weather's colour, a moment after the page appears.

**The paper** is the edition's own paper mixed with a share of that colour: 20% by day, 32% at night ("clear to see", the owner's choice, Q24). The share is lowered for any sky where it would bring the text under 7.5:1 or the accent under 4.6:1. `--muted` is then the lightest ink that still reads at 7.1:1 on that paper, `--rule` and `--wash` are the paper moved a little toward the ink.

**The strip of sky.** A 10 px band of the pure sky colour runs along the top edge of every page (`body`'s top border, Q25). Without the script there is no band.

- The script is a blocking `<script src>` in `<head>`, so a page is never first painted in the wrong edition or on the wrong paper.
- The Content-Security-Policy is `script-src 'self'`; the colours are set through the style object, which `style-src 'self'` allows.
- **With scripts off**, or for a reader without a `place` (no script is emitted), the page is on the neutral paper and follows the device's setting through `prefers-color-scheme`. Value 13's "works without JavaScript" holds.
- Tests run the script under `node`: the sun for Tartu at fixed instants and at the sunrise and sunset minutes stored in edition 1; fixed skies give fixed colours; and 3,820 combinations of sun height, cloud, rain, snow and fog all keep their contrast.

This is the one exception to value 14's "nothing that moves unless the reader moves it": the thing that moves is the sky. It is read once, when the page opens.

**The weather in words.** One line about the present (Q26), under the paper's name: "Tartu · overcast, 2 °C". The words come from the WMO weather code and cloud cover: clear, some cloud, overcast, fog, drizzle, rain, snow, thunder. Without an answer from `/sky.json` the line stays hidden. The sentence about the week is gone.

**`/sky.json`.** `timeleaf build --private` writes `_private/_worker.js` from `build/sky_worker.js` with the reader's place in it. Every request except `/sky.json` goes to the site's files unchanged. `/sky.json` asks Open-Meteo for the current temperature, cloud cover and weather code at that one place (the page cannot choose another), keeps the answer for 15 minutes in Cloudflare's cache, and returns `{place, cloud, kind, words, temp}`, or 503. Cloudflare Access stands in front of it like every other address, and the deploy's outside check asks `/sky.json` too.

**What is left of the stored weather.** Each edition file still holds its week's weather (fetched from Open-Meteo when it was made). Only one thing is shown from it: "Sunset in Tartu that day: 15:33" at the end of the edition, with the credit "Weather data by Open-Meteo.com" in the colophon (CC BY 4.0 requires it wherever the data is shown).

## Tokens

### Colour

One ink, one accent. These are the colours in `style.css`, which a page wears without the script; with it, `--paper`, `--wash`, `--muted` and `--rule` are replaced as described above, and the ink and the accent stay.

| Edition | `--paper` | `--wash` | `--ink` | `--muted` | `--accent` | `--rule` |
|---|---|---|---|---|---|---|
| Day | `#eeeeea` | `#e3e3dd` | `#17140f` 15.79 | `#4f4b44` 7.45 | `#b92d14` 5.24 | `#cbcbc4` 1.40 |
| Night | `#12151c` | `#1c202a` | `#ece5d5` 14.56 | `#b3ad9f` 8.17 | `#ff8a6b` 7.91 | `#363c4a` 1.65 |

Rules, enforced by tests in `tests/test_sky.py`:

- **Text (`--ink`, `--muted`) is 7:1 or better (WCAG AAA) on the paper, under every sky**, day and night.
- **The accent, where it is text** (kickers, the "Why it is here" label, archive numbers), is **at least 4.5:1 (AA)**. It is never used for running text.
- `--rule` hairlines are decoration, deliberately under 3:1, and never the only carrier of meaning.
- The script's copy of the two editions' paper, ink and accent must equal the stylesheet's.

The night edition applies under `data-theme="dark"` (set by `sun.js`), and under `prefers-color-scheme: dark` unless the page carries `data-theme="light"`.

### Type

Two families, both SIL OFL 1.1, self-hosted as WOFF2 in `static/fonts/` (licence text in `LICENSE-OFL.txt`): **Fraunces** (variable: optical size 9–144, weight 100–900) for display and labels, **Source Serif 4** (400, 400 italic, 600) for text. No monospace anywhere. Files come from fontsource at pinned versions (`@fontsource-variable/fraunces@5.3.0`, `@fontsource/source-serif-4@5.3.1`), latin and latin-ext subsets, each with its `unicode-range`.

All sizes are in rem (1rem = the reader's browser setting, normally 16 px). Nothing is below 14 px.

| Token | Phones | From 720 px | Face | Used for |
|---|---|---|---|---|
| Masthead | 2.125rem (34 px) | 2.875rem (46 px) | Fraunces 900, opsz 144, line-height 1 | The paper's name (`h1`); titles of inner pages. Small on purpose |
| Article title | 2rem (32 px) | 2.75rem (44 px) | Fraunces 900, line-height 1.06 | The `h1` of a reading-room page |
| Lead | 1.75rem (28 px) | 2.125rem (34 px) | Fraunces 900, line-height 1.06 | The headline of the piece to start with |
| Lede | 1.3125rem (21 px) | 1.625rem (26 px) | Source Serif 4, line-height 1.42 / 1.36 | The week in a sentence |
| Headline | 1.4375rem (23 px) | same | Fraunces 600, line-height 1.15 | Item headlines (`h3`); "That is all for this week." is 1.375rem |
| **Body** | **1.1875rem (19 px)** | **1.25rem (20 px); 1.3125rem (21 px) for articles** | Source Serif 4 400, **line-height 1.5** | Everything you read |
| Index row | 1.0625rem (17 px) | same | Source Serif 4, line-height 1.3 | Headlines in the index |
| Small | .9375rem–1rem (15–16 px) | same | Source Serif 4, `--muted` | Dateline, sources, why-lines, sunset, colophon |
| Label | .875rem (14 px), capitals, tracking .08em | same | Fraunces 600 | Kickers, section names, navigation |

Reading typography follows the research (section 2): a measure of `66ch` (`--measure`), body 18–20 px on phones and 20–22 px on wide screens, line height 1.5, ragged right (never justified), space between paragraphs (.75em, so paragraph spacing is 1.5 times the line spacing) and no indents. Headlines use `text-wrap: balance`; running text uses `text-wrap: pretty` and `hyphens: auto` (the page has a `lang`). All three degrade to ordinary wrapping.

### Space

| Token | Value | Used for |
|---|---|---|
| `--s1` … `--s5` | 8, 16, 24, 40, 64 px | Vertical rhythm |
| `--gutter` | 22 px; 40 px from 720 px | Page side padding (never less than the safe-area inset) |
| `--measure` | 66ch | The reading column |
| Page | max 1120 px | The index runs the full width; reading stays in the measure |

Rules: 2 px ink (section names, the lead, the end), 1 px `--rule` (between index rows and items).

Breakpoints: 600 px (the weekday joins the date), 720 px (larger type, index in two columns), 960 px (lede and lead story side by side).

## Components

- **Top navigation.** Site name left; Archive, About, Feed right, in label type, muted. Each link is 48 px tall.
- **Masthead.** The paper's name, small; "No. 1 · 27 November 2026" on the same line (with the weekday from 600 px). Long paper names wrap.
- **Cover skyline.** A `figure`: the sky strips, the spires on a 2 px ground line, then the size line as its caption. See *The skyline* and *The sky*.
- **Lede, size and lead.** The edition's one-paragraph summary with the size line under it, and the first piece lifted out with "Start here · beat · minutes", its headline, summary and why-line. Side by side from 960 px.
- **Index** (`nav`, labelled "In this edition" by a heading only screen readers get). Section names over rows; each row is one link at least 52 px tall holding the piece's headline and minutes. Two columns from 720 px. In the public build a row jumps to the piece's summary on the page; in the private build it opens the piece when it was captured.
- **Sections and items.** The five-minute layer: every piece's summary, on the page. A section opens with its name as a label under a 2 px rule and its note in italic. An item has its orientation ("Policy desk · 6 of 17"), kicker, headline, source and reading time, summary, further links and why-line. A small drawn arrow marks a headline that leaves the paper.
- **Why-line.** "Why it is here": italic, muted, behind a 2 px accent rule.
- **The end.** "That is all for this week." and the day's sunset, centred. Then the colophon (what was checked, what the edition cannot see, how it was made, the sunset's credit) and the pager.
- **Article page** (`read.html.j2`, `static/read.css`; private build only, [ADR 0005](adr/0005-private-reading-room.md)). A line with the way back to the index and "section · 6 of 17 · minutes"; then kicker, the piece's own title as `h1`, subtitle, byline (author · publication · date), why-line; the article as `.prose` with its pictures; "Original on <host>" in small type (and, for paid posts, "The rest is for paying subscribers of …"); two cards for the previous and next piece with their reading times, the next one filled; and "11 pieces left · about 2 h 20 min", or "That is all for this week." after the last piece. A failed capture shows the paper's summary and a link out instead of the article.
- **Inner pages** (archive, about, 404). A small title under the label, then the same reading column.

## Usability rules

These are not negotiable. When a design idea breaks one, the idea goes.

| Rule | Target | How it is met |
|---|---|---|
| Body text | ≥ 18 px on phones; about 66 characters a line | 1.1875rem / 1.25rem / 1.3125rem; `--measure: 66ch` |
| Contrast | 7:1 for all text under every sky, day and night; accent text ≥ 4.5:1 | *The sky* above; checked by a test over 3,820 skies |
| Tap targets | ≥ 44 × 44 px for navigation and index links | 48 px navigation and pager; 52 px index rows; 64 px previous / next cards |
| Weight | ≤ 150 KB transferred for the cover including fonts | About 122 KB: HTML 9 KB, CSS 5 KB and `sun.js` 3 KB compressed, three font files 107 KB (Fraunces 67, Source Serif regular 20 and italic 20). A test adds these up. The cover sets its strong text in the display face so the semibold text face is not downloaded |
| JavaScript | One script, `static/sun.js`, and the page works without it | `script-src 'self'`; a test allows exactly that one `<script src>` and no inline handlers |
| Motion | None | No transitions, animations, sticky or fixed elements; a test checks the stylesheets |
| Text spacing | Nothing clips under WCAG 1.4.12's wider spacing | No box that holds text has a fixed height or hides overflow; a test checks the stylesheets |
| Structure | One `h1`, semantic headings, skip link, visible focus, `lang`, labelled navigation | 3 px accent focus ring |
| Links | Recognisable without colour alone | Underlined in running text; headlines by position and the arrow, underlined on hover and focus. Read marks use colour only, and say nothing a reader needs: the same pieces are all still listed |
| Privacy | Nothing from other servers; nothing stored | Fonts, styles and the script are served from the site; no inline styles or scripts; read marks are the browser's own `:visited` |

## What is deliberately left out

- **Motion.** Page-turn transitions and a scroll-driven position marker are possible without JavaScript. Both are left out: the brief says static.
- **Drawings of any kind.** The skyline of proposal 0004 (a spire per piece, the week's weather as strips, hairlines and dots) read as a bar chart. Words say the same.
- **Anything sticky.** The line above an article stays at the top of the page; it never covers or follows the text.
- **A camera.** The literal sky from a webcam was considered and left out: at night it sees street lamps, every reader's city would need one, and nobody would notice when it broke.
- **Asking a weather service from the browser.** The live weather comes through the site's own address, so the browser still contacts nothing else.
- **Storing what was read.** Read marks are the browser's own; Timeleaf never learns them, so they do not follow a reader from phone to laptop.
- **A typeface change.** Fraunces and Source Serif 4 stay (decision Q13); only the masthead shrank.
- **An edition's own week.** Every page shows the sky of the moment it is opened, old editions too.

## Known limits

- The fallback faces are matched against Georgia, so on devices without it (most Android phones) a slow first load can re-wrap text once when the fonts arrive.
- Editions that need latin-ext characters download an extra 59 KB Fraunces subset and would pass the 150 KB target.
- The script decides once, when a page loads. A page left open across sunset changes edition, and colour, at the next page load.
- At sunset the page turns from a light paper tinted rose to a dark one tinted plum: one step, not a fade.
- On the public paper (and for a moment on the private one) a grey, wet noon gets the paper of a clear one.
- In the public build, index rows jump to the piece's summary on the same page, so a "read" mark there means "visited on this page", not "read at its source".
- The screenshots in `docs/design/screens/` still show the previous design until they are retaken.
