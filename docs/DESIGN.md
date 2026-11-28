# Design: "Skyline"

**Status:** Implemented 2026-11-29 (proposal [0004](proposals/0004-skyline.md); decisions in [DECISIONS.md](proposals/DECISIONS.md), round 2). Replaces "Edition" (proposal 0003), keeping its usability rules.
**Serves:** design values 13–15 and US-1, US-2, US-11, US-12 in [PRINCIPLES.md](PRINCIPLES.md)
**Research:** [design/research-2026-11.md](design/research-2026-11.md)
**Lives in:** `src/timeleaf/build/skyline.py` (the drawings), `src/timeleaf/sky.py` (the weather in words), `src/timeleaf/build/render.py` (lengths and sizes), `src/timeleaf/build/templates/`, `src/timeleaf/build/static/` (`style.css`, `read.css`, `sun.js`), `src/timeleaf/fetch/weather.py`

## The principle

**The special element is made of real information, never of decoration.** Three rules follow:

1. **One signature: the skyline.** Every piece in an edition is a spire, and its height is the piece's real length.
2. **One tie to the physical world: the sky.** The real weather over the reader's city that week, and the real sun over it now.
3. **Everything else is quiet.** One ink, one accent, generous space, a small masthead, nothing that moves.

Before adding anything to a page, ask what fact it shows. If the answer is "none", it does not go in.

## The skyline

One object, drawn in three places, always on **one shared linear scale per edition**: the longest piece is the full height and every other piece is in proportion. Order is reading order. A gap separates sections. There are no frames, gridlines, legends or colours per section.

| Where | Form | What it tells the reader |
|---|---|---|
| **Cover** | The whole week's skyline, wide, standing on one ground line under the week's sky | How big this edition is, and its shape, before reading a word |
| **Index** | Each row is one link: its own small spire, the headline, the minutes | How long this piece is, and whether it has been read |
| **Article page** (private build) | A small strip above the article: the whole skyline with this piece in the accent | Where you are in the edition and how much is left |

**Length of a piece** (`length()` in `render.py`), from the best source there is:

1. the word count of the captured text, when the library has a capture (private build). A paid piece's capture is only its free part, so for it the next source comes first;
2. the reading time the source gave, at 230 words a minute;
3. the word count of the paper's own summary, so the piece still has a (short) spire. No reading time is shown then: a time is never estimated from a summary.

**Minimum height.** A piece is never drawn lower than a few pixels (4 on the phone cover, 8 on the wide cover, 3 in an index row, 2 in the strip), so a one-minute note next to a two-hour essay can still be seen. This is the only departure from the linear scale.

**The size line** under the cover skyline states the same facts in numbers: "17 pieces · 50,700 words · about 3 h 40 min." Then: "Or five minutes, on this page." (the edition's own text at 230 words a minute). Words are rounded to the nearest hundred from a thousand up; durations to five minutes from an hour up.

**Two drawings of the cover.** Seventeen spires across a phone are too narrow to tap, so the cover carries two SVGs and CSS shows one:

- **Below 600 px: a picture.** `role="img"` with a text summary: "This week's skyline: 17 pieces as spires, taller is longer; the longest is 36 minutes. Behind it, the week's sky over Tartu: grey and wet until Tuesday, then clear and cold." The index rows below are the tap targets. Spires are ink.
- **From 600 px: links.** Each spire is a link with an accessible name ("Title, 8 minutes"); the whole column above it is the target. At 600 px each link has exactly 24 px to itself (WCAG 2.5.8), more as the page widens. If an edition has so many pieces that the spires would be closer than that, the linked drawing is not made and the picture is shown at every width.

**Read marks without tracking.** An unread piece's spire is the accent; a read one is ink, and its index headline is muted. The browser does this itself with `:visited`: nothing is stored and no script runs. Browsers allow only colour to change there, and only inside the link, which is why each spire sits inside its link. A test checks that the `:visited` rules change nothing but colour.

**The strip on an article page** shows pieces before this one in ink, this one in the accent and the ones still to come in a faint grey. It is one link back to the index, with "Policy desk · 6 of 17 · 9 min" beside it. It sits above the article, never behind or beside the text, and does not follow the reader down the page (lesson from Low-tech Magazine, research section 1).

Everything is inline SVG. There are no `style` attributes anywhere (the Content-Security-Policy is `style-src 'self'`): geometry is in attributes, colours come from classes in `style.css`.

## The sky

When an edition is made, `timeleaf edit` (or `timeleaf weather`) asks Open-Meteo once for the edition's day and the seven before it at the reader's `place`, and stores the answer in the edition file. The build never uses the network, and old editions keep their sky.

**Four states.** Each day is quantised to one of `clear`, `cloudy`, `rain`, `snow` (`quantise()` in `fetch/weather.py`): rain or snow by the WMO weather code, but only if at least 1 mm fell (one drizzly hour would otherwise make every northern autumn day "rain"); otherwise clear if at least half the daylight hours were sunny or the mean cloud cover is under 50%, else cloudy. Unknown input is cloudy. The week's most common state is its **dominant** state (ties go to snow, then rain, then cloudy).

**Behind the cover skyline: one strip per day**, oldest on the left.

| The day | Drawn as |
|---|---|
| Cloudy, rain or snow | A tone of ink over the strip (4–14% opacity, darker the less sun there was) |
| Rain | Slanted hairlines; 14, 9 or 5 px apart for under 2.5 mm, under 7 mm, or more |
| Snow | Dots; 18, 14 or 9 px apart for under 2 mm, under 6 mm, or more |
| Any sunshine (from 0.3 h) | A hollow sun, sized by the share of the day's daylight that was sunny |
| Clear | Nothing but its sun |

**In the dateline: one plain line**, written by code (`week_in_words()` in `sky.py`), never by a model: "Tartu · grey and wet until Tuesday, then clear and cold". A week is told as one run of weather ("clear and cold all week"), or as two with the day the first one ended; one day out of line is ignored, and a week more mixed than that is "mostly" its commonest state. The temperature word comes from the mean daily maximum: freezing (below 0 °C), cold (below 8), cool (below 15), mild (below 23), warm (below 29), hot.

**At the end:** "That is all for this week." and "Sunset in Tartu today: 15:33" (the edition's own day).

**Credit:** the colophon and the about page link "Weather data by Open-Meteo.com" (the data is CC BY 4.0, which requires it wherever the data is shown).

**No weather** (the request failed, or the reader has no `place`): the neutral tint, no strips, no dateline line, no sunset line, no credit. The skyline is unaffected. An edition is never blocked by weather.

## The sun: day and night

The night edition follows the real sun over the reader's city: night after sunset, day after sunrise.

`static/sun.js` is the site's **only script** (about 1.2 KB compressed, no dependencies, served from the site). It reads `data-lat` and `data-lon` from `<html>` (the reader's `place`, rounded to two decimals), computes the sun's elevation for the current instant with the Astronomical Almanac's low-precision formulas, and sets `data-theme="dark"` when the sun is more than 0.833° below the horizon (the standard definition of sunrise and sunset: the sun's radius plus refraction), else `"light"`. It runs once, stores nothing and requests nothing.

- It is loaded as a blocking `<script src>` in `<head>`, so the page is never first painted in the wrong edition.
- The Content-Security-Policy is `script-src 'self'`: no inline script, no other origin.
- **With scripts off**, or for a reader without a `place` (no script is emitted), the page follows the device's setting through `prefers-color-scheme`, as before. Value 13's "works without JavaScript" holds: nothing but this choice depends on the script.
- Tests run the script's function under `node` for Tartu at fixed instants, and check that at the sunrise and sunset minutes stored in edition 1 the computed elevation is within 0.25° of −0.833°.

This is the one exception to value 14's "nothing that moves unless the reader moves it": the thing that moves is the sun.

## Tokens

### Colour

One ink, one accent. The **paper is tinted by the week's dominant weather**: a class on `<html>` (`tint-clear`, `tint-cloudy`, `tint-wet`, `tint-snow`) selects one of four papers. Cloudy is the neutral one and the fallback. Pages that are not about one edition (archive, about) wear the latest edition's tint.

Rules, enforced by `test_every_tint_and_the_night_edition_meet_wcag`:

- **Text (`--ink`, `--muted`) is 7:1 or better (WCAG AAA) on every paper**, day and night.
- **The accent, where it is text** (kickers, the "Why it is here" label, archive numbers), is **at least 4.5:1 (AA)** on every paper. It is never used for running text.
- Drawn things that carry meaning (unread spires in `--accent`, the strip's coming pieces in `--faint`) are at least 3:1 (WCAG 1.4.11).
- `--rule` hairlines are decoration, deliberately under 3:1, and never the only carrier of meaning.

**Day edition.** Contrast against that tint's paper:

| Tint | `--paper` | `--wash` | `--ink` `#17140f` | `--muted` | `--accent` `#b92d14` | `--faint` `#7b827d` | `--rule` |
|---|---|---|---|---|---|---|---|
| Clear (pale sky blue) | `#e8f0f5` | `#dbe6ed` | 15.93 | `#4a4f55` 7.17 | 5.28 | 3.42 | `#c2cdd5` 1.40 |
| Cloudy (neutral, the fallback) | `#eeeeea` | `#e3e3dd` | 15.79 | `#4f4b44` 7.45 | 5.24 | 3.39 | `#cbcbc4` 1.40 |
| Wet (cool grey-green) | `#e9eeec` | `#dde4e1` | 15.66 | `#4f4b44` 7.39 | 5.19 | 3.36 | `#c3cac6` 1.42 |
| Snow (snow white) | `#f7f8f9` | `#eceef0` | 17.27 | `#4f4b44` 8.15 | 5.73 | 3.70 | `#d3d6d9` 1.37 |

On `--wash` (form fields, preformatted text) ink is 14.2 or better on every tint; muted and accent stay above 4.5.

**Night edition.** One palette for every week: the same sky, drawn in light on dark.

| `--paper` | `--wash` | `--ink` | `--muted` | `--accent` | `--faint` | `--rule` |
|---|---|---|---|---|---|---|
| `#12151c` | `#1c202a` | `#ece5d5` 14.56 | `#b3ad9f` 8.17 | `#ff8a6b` 7.91 | `#626a7a` 3.36 | `#363c4a` 1.65 |

It applies under `data-theme="dark"` (set by `sun.js`), and under `prefers-color-scheme: dark` unless the page carries `data-theme="light"`.

### Type

Two families, both SIL OFL 1.1, self-hosted as WOFF2 in `static/fonts/` (licence text in `LICENSE-OFL.txt`): **Fraunces** (variable: optical size 9–144, weight 100–900) for display and labels, **Source Serif 4** (400, 400 italic, 600) for text. No monospace anywhere. Files come from fontsource at pinned versions (`@fontsource-variable/fraunces@5.3.0`, `@fontsource/source-serif-4@5.3.1`), latin and latin-ext subsets, each with its `unicode-range`.

All sizes are in rem (1rem = the reader's browser setting, normally 16 px). Nothing is below 14 px.

| Token | Phones | From 720 px | Face | Used for |
|---|---|---|---|---|
| Masthead | 2.125rem (34 px) | 2.875rem (46 px) | Fraunces 900, opsz 144, line-height 1 | The paper's name (`h1`); titles of inner pages. Small on purpose: the skyline carries the identity |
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
| Page | max 1120 px | The skyline and the index run the full width; reading stays in the measure |

Rules: 2 px ink (the ground under the skyline, section names, the lead, the end), 1 px `--rule` (between index rows and items).

Breakpoints: 600 px (the linked skyline replaces the picture), 720 px (larger type, dateline beside the name, index in two columns), 960 px (lede and lead story side by side).

## Components

- **Top navigation.** Site name left; Archive, About, Feed right, in label type, muted. Each link is 48 px tall.
- **Masthead.** The paper's name, small; "No. 1 · 27 November 2026" on the same line (with the weekday from 600 px); the sky line in italic beneath, or beside the date on wide screens. Long paper names wrap.
- **Cover skyline.** A `figure`: the sky strips, the spires on a 2 px ground line, then the size line as its caption. See *The skyline* and *The sky*.
- **Lede and lead.** The edition's one-paragraph summary, and the first piece lifted out with "Start here · beat · minutes", its headline, summary and why-line. Side by side from 960 px.
- **Index** (`nav`, labelled "In this edition" by a heading only screen readers get). Section names over rows; each row is one link at least 52 px tall holding the piece's spire, headline and minutes. Two columns from 720 px. In the public build a row jumps to the piece's summary on the page; in the private build it opens the piece when it was captured.
- **Sections and items.** The five-minute layer: every piece's summary, on the page. A section opens with its name as a label under a 2 px rule and its note in italic. An item has its orientation ("Policy desk · 6 of 17"), kicker, headline, source and reading time, summary, further links and why-line. A small drawn arrow marks a headline that leaves the paper.
- **Why-line.** "Why it is here": italic, muted, behind a 2 px accent rule.
- **The end.** "That is all for this week." and the day's sunset, centred. Then the colophon (what was checked, what the edition cannot see, how it was made, the sky and its credit) and the pager.
- **Article page** (`read.html.j2`, `static/read.css`; private build only, [ADR 0005](adr/0005-private-reading-room.md)). The strip; then kicker, the piece's own title as `h1`, subtitle, byline (author · publication · date), why-line; the article as `.prose` with its pictures; "Original on <host>" in small type (and, for paid posts, "The rest is for paying subscribers of …"); two cards for the previous and next piece with their reading times, the next one filled; and "11 pieces left · about 2 h 20 min", or "That is all for this week." after the last piece. A failed capture shows the paper's summary and a link out instead of the article.
- **Inner pages** (archive, about, 404). A small title under the label, then the same reading column.

## Usability rules

These are not negotiable. When a design idea breaks one, the idea goes.

| Rule | Target | How it is met |
|---|---|---|
| Body text | ≥ 18 px on phones; about 66 characters a line | 1.1875rem / 1.25rem / 1.3125rem; `--measure: 66ch` |
| Contrast | 7:1 for all text on every tint and at night; accent text ≥ 4.5:1 | Tables above; checked by a test on every tint |
| Tap targets | ≥ 44 × 44 px for navigation and index links | 48 px navigation and pager; 52 px index rows; 64 px previous / next cards; cover spires are links only where each has 24 px (WCAG 2.5.8) and the index is beside them |
| Weight | ≤ 150 KB transferred for the cover including fonts | About 122 KB: HTML 9 KB, CSS 5 KB and `sun.js` 1 KB compressed, three font files 107 KB (Fraunces 67, Source Serif regular 20 and italic 20). A test adds these up. The cover sets its strong text in the display face so the semibold text face is not downloaded |
| JavaScript | One script, `static/sun.js`, and the page works without it | `script-src 'self'`; a test allows exactly that one `<script src>` and no inline handlers |
| Motion | None | No transitions, animations, sticky or fixed elements; a test checks the stylesheets |
| Text spacing | Nothing clips under WCAG 1.4.12's wider spacing | No box that holds text has a fixed height or hides overflow; a test checks the stylesheets |
| Structure | One `h1`, semantic headings, skip link, visible focus, `lang`, labelled navigation | 3 px accent focus ring; the cover picture has a text alternative; linked spires have names |
| Links | Recognisable without colour alone | Underlined in running text; headlines by position and the arrow, underlined on hover and focus. Read marks use colour only, and say nothing a reader needs: the same pieces are all still listed |
| Privacy | Nothing from other servers; nothing stored | Fonts, styles and the script are served from the site; no inline styles or scripts; read marks are the browser's own `:visited` |

## What is deliberately left out

- **Motion.** Page-turn transitions and a scroll-driven position marker are possible without JavaScript. Both are left out: the brief says static.
- **Colour per section, finials, legends, section labels under the cover skyline.** Each needs explaining; the skyline should not. The index right below names the sections.
- **A sticky strip.** The article strip stays at the top of the page; it never covers or follows the text.
- **Live weather.** The sky is the week the edition covers, fetched once. Nothing is fetched in the browser.
- **Storing what was read.** Read marks are the browser's own; Timeleaf never learns them, so they do not follow a reader from phone to laptop.
- **A typeface change.** Fraunces and Source Serif 4 stay (decision Q13); only the masthead shrank.
- **Tints at night.** The night edition has one palette; the week's weather still shows in its sky strips.

## Known limits

- The fallback faces are matched against Georgia, so on devices without it (most Android phones) a slow first load can re-wrap text once when the fonts arrive.
- Editions that need latin-ext characters download an extra 59 KB Fraunces subset and would pass the 150 KB target.
- The sun script decides once, when a page loads. A page left open across sunset changes edition at the next page load.
- In the public build, index rows and cover spires jump to the piece's summary on the same page, so a "read" mark there means "visited on this page", not "read at its source".
- Between 600 and 720 px the linked cover spires are 18 px wide in a 24 px column: enough for the spacing rule, and the index rows remain the comfortable target.
- The screenshots in `docs/design/screens/` still show the previous design until they are retaken.
