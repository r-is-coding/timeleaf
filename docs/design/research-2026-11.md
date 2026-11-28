# Design research, November 2026

Input to [proposal 0004](../proposals/0004-skyline.md). Researched 2026-11-28 by a research agent; browser versions are from MDN browser-compat-data on that day (stable then: Chrome 158, Firefox 161, Safari 27.2). Items marked *unverified* were seen only in secondary sources.

## 1. Precedents: data as identity

**Low-tech Magazine's solar-powered site** is the closest relative: a static site whose one visual signature is a physical fact. A coloured background shows the server's battery charge, the footer prints the page's size, and a power page shows the local sky and forecast.

- **What worked:** page weight under 0.5 MB; the signature is honest and has the number printed beside it.
- **What didn't:** readers said the battery meter "interfered with the reading process" when it sat behind the text, so in 2023 it was moved to a fixed strip at the top. Dithered images made graphs unclear, so dithering got a per-image off switch.
- **Lesson:** one honest physical datum can be the whole identity, but it must stay out of the text column.

**Tufte's sparklines:** "small, intense, simple, word-sized graphics". Use one shared scale across a set, no frames or gridlines, modest colour that marks one thing, and tie marks to printed numbers. A bar that shows only one number wastes space, so each mark should carry several facts (for us: length, order, read state).

**Kindle's length dots:** a row of dots under each title showed a book's length, and bold dots showed progress. Readers protested when a firmware update removed them, and they came back. Lesson: people value feeling the size of a read; accuracy matters.

**Branch magazine** (changes its look with the electricity grid's carbon intensity) and **Solar Protocol** (served from whichever server has the most sun): both depend on live data in the browser, and both show the failure mode: when the data is missing the design falls back or shows "n/a". Lesson: fetch at build time, use a few discrete states, and define a neutral fallback.

## 2. Long-form reading typography

| Topic | Numbers | Evidence |
|---|---|---|
| Line length | Bringhurst 45–75 characters, 66 ideal; WCAG 1.4.8 (AAA) at most 80; iA Writer defaults to 64 | Contested: longer lines read faster on screens, shorter ones are preferred |
| Font size | Butterick 15–25 px; one study found gains up to about 24 px | Study seen in secondary sources only (*unverified*) |
| Line height | Butterick 1.2–1.45; WCAG 1.4.8 at least 1.5 | Weak; little measured effect except at extremes |
| Paragraphs | WCAG 1.4.8: paragraph spacing at least 1.5× line spacing | Indent versus spacing is convention, not evidence |
| Justification | WCAG 1.4.8: not justified | Kindle justifies by default; ragged right was added as an option in 2017 |
| Contrast | AA 4.5:1; AAA 7:1 | Off-white paper is practice, not evidence |
| Dark mode | Summaries report light mode reads better, especially small text | Primary papers not checked (*unverified*) |

**Settings to use:** measure `66ch` (never above 80); body 18–20 px on phones and 20–22 px on desktop, in `rem`; line height 1.5; ragged right; paragraph spacing, not indents; near-black ink on tinted paper at 7:1 or better, in both modes; nothing may clip when a reader applies WCAG 1.4.12's wider text spacing.

## 3. CSS without JavaScript

| Feature | What it would give Timeleaf | Support (Chrome / Firefox / Safari) | Degrades gracefully |
|---|---|---|---|
| `text-wrap: balance` | Even headlines | 114 / 121 / 17.5 | Yes |
| `text-wrap: pretty` | Fewer orphans in body text | 117 / no / 26 | Yes |
| `hyphens: auto` (needs `lang`) | Tidier ragged edge | 88 / 43 / 17 | Yes |
| `light-dark()`, `oklch()`, `color-mix()` | One token set; tints derived from one paper colour | 123 / 120 / 17.5 and earlier | No: declare a plain colour first |
| `:visited` | "Read" marks with no tracking | All | See below |
| `@view-transition { navigation: auto }` | Page-turn feel between static pages | 126 / 162 (beta) / 18.2 | Yes |
| `animation-timeline: scroll()` | Reading-position marker | 115 / 159 / 26 | Needs `@supports` |
| Scroll snap, container queries, `prefers-*` media queries | Layout and respect for user settings | All current | Yes |
| `hanging-punctuation`, `hyphenate-limit-chars` | Optical margins, fewer ugly breaks | Safari only / not yet in stable Safari | Don't design around them |

**`:visited` limits:** only colours can change (text, background, border, outline, decoration, SVG fill and stroke), alpha changes are ignored, and sibling selectors can't see it. So a "read" mark has to be a recolour of something drawn inside the link itself. Chrome 136+ keeps visited history per site, which still works for same-site links.

## 4. Open-Meteo

- **Use:** free for non-commercial use, which explicitly includes private websites without subscriptions or advertising. No key. Limits (10,000 calls a day) are far above one call per edition.
- **Attribution:** data is CC BY 4.0; a link is required next to wherever the data is displayed, for example "Weather data by Open-Meteo.com".
- **Past weeks:** the forecast API takes `past_days` up to 92, so one call with `past_days=7` covers an edition. Back issues use the archive API.
- **Daily variables:** `weather_code`, `temperature_2m_max`/`min`, `precipitation_sum`, `sunshine_duration`, `sunrise`, `sunset` (daily variables need `timezone`).

## Sources

- Low-tech Magazine: https://solar.lowtechmagazine.com/about/the-solar-website/ · https://solar.lowtechmagazine.com/2020/01/how-sustainable-is-a-solar-powered-website/ · https://solar.lowtechmagazine.com/2023/06/rebuilding-a-solar-powered-website/
- Tufte on sparklines: https://www.edwardtufte.com/notebook/sparkline-theory-and-practice-edward-tufte/
- Branch magazine: https://branch.climateaction.tech/issues/issue-9/designing-a-grid-aware-branch/ · Solar Protocol: https://solarprotocol.net/
- WCAG 2.2: https://www.w3.org/WAI/WCAG22/Understanding/visual-presentation.html · https://www.w3.org/WAI/WCAG22/Understanding/text-spacing.html · https://www.w3.org/WAI/WCAG22/Understanding/contrast-enhanced.html
- Butterick: https://practicaltypography.com/typography-in-ten-minutes.html
- `:visited`: https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Selectors/Privacy_and_:visited
- Browser support: https://github.com/mdn/browser-compat-data
- Open-Meteo: https://open-meteo.com/en/terms · https://open-meteo.com/en/licence · https://open-meteo.com/en/docs
