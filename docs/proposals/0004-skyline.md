# Proposal 0004 — Skyline: the edition you can see the size of

**Status:** Accepted 2026-11-29, see [DECISIONS.md](DECISIONS.md) (city: Tartu; day and night follow the sun) · **Date:** 2026-11-28 · **Author:** Claude (Fable 5.2)
**Replaces:** the look from proposal 0003 ("Edition"), keeping its usability rules
**Research:** [docs/design/research-2026-11.md](../design/research-2026-11.md) · **Mock-ups:** artboards N and N2 on the design canvas

## The brief, in the owner's words

> There should be a special and unique element. It should definitely feel minimalistic and static. Most important: all articles can be read within the site. Tactile, connected to the physical world, static, simplistic, easy to read, comprehensible. But also, like a newspaper, a sense that you know how big of a read it is: you see it, you feel it.

## The principle

**The special element is made of real information, never of decoration.** Three rules follow:

1. **One signature:** the skyline. Every piece is a spire; its height is its real length.
2. **One tie to the physical world:** the real sky over the reader's city that week.
3. **Everything else is quiet:** one ink, one accent, generous space, nothing that moves.

## The design

### The skyline

Each piece in the edition is a spire. Height is the piece's real word count, on one shared linear scale for the whole edition. Order is the reading order. Gaps separate the sections. There are no frames, gridlines, legend or section colours.

Because articles are now captured into the site, lengths are measured from the actual text, not estimated.

It appears in three places, always the same object:

| Where | Form | What it tells you |
|---|---|---|
| **Cover** | The whole week's skyline, wide, under the week's sky | How big this edition is, and its shape, before you read a word |
| **Index** | Each row is a link that starts with that piece's own spire, then the headline and the time in minutes | How long this piece is; whether you have read it |
| **Article page** | A small fixed strip above the article, never behind or beside the text: the skyline with this piece filled in | Where you are in the edition and how much is left |

**Read marks without tracking.** In the index, an unread piece's spire is in the accent colour and a read one is in ink. The browser does this itself for links you have visited; nothing is stored and no script runs. Browsers allow only a colour change here, and only inside the link, which is why the spire sits inside the index link.

**The edition has a true size.** Under the cover skyline: "17 pieces · 48,300 words · about 3 h 40 min" (illustrative figures). The front page is the five-minute layer; the articles are the inside pages.

**Phones.** On a phone the cover skyline is a picture, not a row of buttons: 17 spires across a phone screen are too narrow to tap reliably. The index rows below it are the tap targets. On wide screens each cover spire is also a link.

### The sky

At the moment an edition is made, the pipeline fetches the past seven days of weather for the reader's city from Open-Meteo, once, and stores it in the edition file. Nothing is fetched in the browser, and old editions keep their sky forever.

- **Behind the cover skyline:** one faint strip per day. Each day is one of a few fixed states (clear, cloudy, rain, snow), drawn simply: tone for cloud, slanted hairlines for rain, a sun whose size is the hours of sunshine.
- **In the dateline:** one plain line, for example "Tallinn · grey and wet until Tuesday, then clear and cold".
- **At the end:** "That is all for this week. Sunset in Tallinn today: 15:33."
- **Paper tint (optional, Q14):** the week's dominant weather picks the paper's tint from four fixed tints (clear, cloudy, wet, snow), each checked for contrast. A missing weather fetch gives the neutral tint and no sky; the edition is never blocked by weather.
- **Credit:** "Weather data by Open-Meteo.com", linked, in the colophon, as their licence requires.

Each reader's paper uses their own city (`reader.json` gains a `place`: name, latitude, longitude, time zone).

### Reading

Article pages follow what the research supports: a column of about 66 characters, 18–20 px text on phones and 20–22 px on desktop, line height 1.5, ragged right edge, space between paragraphs, near-black ink on tinted paper at 7:1 contrast or better in both day and night modes.

"Read here" is the main action everywhere. Three limits remain, and the page says so plainly when they apply:

- **Paywalled pieces** only have their free part. The editor is told to prefer pieces that can be read in full.
- **Links inside an article** still lead outward.
- **"Original on …"** stays as a small credit under each piece (value 11).

### What is deliberately left out

- **Motion.** Modern browsers could animate page turns and a moving position marker without JavaScript. Both are left out of the first version: the brief says static.
- **Colour per section, finials, legends.** Each needs explaining; the skyline should not.
- **Live weather or daylight-following themes.** They need scripts or runtime data.
- **Typeface change (Q13).** The mock-up used Young Serif and Figtree. The proposal keeps the current faces (Fraunces for display, Source Serif for text) but sets the masthead much smaller, because the skyline now carries the identity.

## What changes in the code

- `models.py`: `Reader.place`; `Edition.weather` (seven days: state, min and max temperature, precipitation, sunshine hours, sunrise, sunset) and the dominant state; word counts per item, taken from captures.
- New `fetch/weather.py`: one Open-Meteo call per edition, a quantiser from weather codes to the four states, and a neutral result on any failure.
- `build/`: a skyline component rendered as inline SVG (cover, index row, article strip); the sky strips; tints as CSS classes; the article-page strip; the size line. No inline styles and no scripts, as today.
- `validate.py`: weather is optional; if present it must have seven days.
- `edit/prompt.md`: prefer pieces that can be read in full.
- Tests: scale and gaps; one-piece and empty editions; missing weather; every tint against 7:1; `:visited` rules present; the WCAG 1.4.12 spacing check; golden snapshots for cover and article page.
- `docs/DESIGN.md` rewritten for Skyline; `docs/PRINCIPLES.md` value 15 gains the principle above.

## Phases

| Phase | What | Effort |
|---|---|---|
| 1 | Weather fetch, models, reader's place | 0.5 day |
| 2 | Skyline on the cover and in the index, sky strips, size line, quieter masthead | 1.5 days |
| 3 | Article-page strip, reading typography pass, read marks | 1 day |
| 4 | Paper tints (if Q14 is yes) | 0.5 day |

Each phase ends with screenshots for the owner (phone and desktop, day and night) before it merges, because the cover is public until the hosting move.

## Acceptance

- From the cover alone, a reader can say which piece is longest and roughly how long the whole edition is.
- Every piece in the edition can be read inside Timeleaf, or its page says why not.
- No scripts, no third-party requests, page weight still at most 150 KB on the cover.
- All text 7:1 or better on every tint, in both modes.
- An edition builds identically with no network (weather comes from the edition file).

## Questions for the owner

- **Q13.** Typeface: keep the current Fraunces and Source Serif with a much smaller masthead (recommended), or switch to the mock-up's Young Serif and Figtree?
- **Q14.** Should the week's weather also set the paper's tint (four subtle tints)? Recommended: yes.
- **Q15.** *The Loop*'s city is Tallinn. Correct?
