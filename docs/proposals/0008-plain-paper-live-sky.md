# Proposal 0008 — Plain paper, live sky

**Status:** Accepted 2026-11-29, see [DECISIONS.md](DECISIONS.md) round 4; steps 1, 2 and 4 built, step 3 (live weather) to do · 2026-11-29 · **Author:** Claude (Fable 5.2)
**Replaces:** the Skyline look from [proposal 0004](0004-skyline.md), keeping its type, its usability rules and its day and night by the sun
**Mock-up:** <https://claude.ai/artifact/BUBhetmXZ1oaDgQF1Gitpe> (private to the owner; move the dials)

(Number 0007 is kept for the weekly candidate fetch, which proposal 0006 and ADR 0007 already refer to.)

## The brief, in the owner's words (2026-11-29)

> i want more simplicity like earlier. none of this bar chart stuff. however!! present weather should just subtly influence the look of the page. day/night changes are good. but the weather influence should be more realistic than just some stripes or something. it could be like the literal color of the sky for instance?? taken from some live feed. but myb thats too hard. […] i want the spires and bar chart stuff to go.

## What goes, what stays

| Goes | Stays |
|---|---|
| The skyline: spires on the cover, beside each index row, and the progress strip on reading pages (`build/skyline.py`, 283 lines, and its tests) | Fraunces and Source Serif 4, the sizes, the 66-character measure, one ink and one accent |
| The week's sky strips behind the masthead: tones, rain hairlines, snow dots, hollow suns | The reading room: every piece opens inside the paper |
| The four fixed paper tints chosen by the week's commonest weather | Day and night editions that follow the real sun (`sun.js`) |
| "Red spires are unread" and the other captions that explain the drawing | Text contrast of at least 7:1 in every state, checked by a test |

What replaces the skyline's job ("you see how big a read it is") is words: one line under the lede, "17 pieces · about 2 hours 40 minutes", and the minutes beside each piece. Reading pages say "Piece 6 of 17" in text.

## The idea: the page takes a little of the colour of the sky, now

Not a drawing of weather. The paper itself is mixed with a small share of the colour the sky has over the reader's city at this moment: pale blue at a clear noon, peach at a clear sunset, flat light grey under cloud, darker blue-grey in rain, near white in falling snow, deep navy on a clear night and a duller dark grey on an overcast one. Optionally one thin strip of the pure sky colour runs along the top edge of the page, like sky above a sheet of paper.

The colour comes from two real things:

1. **Where the sun is** (already computed by `sun.js` for day and night): this gives the clear-sky colour, including twilight.
2. **What the weather is doing now**: cloud cover pulls that colour toward grey; rain, snow and fog each pull it toward their own grey.

The ink, the accent and the rules do not change, apart from day and night as today. The share of sky in the paper is small enough that text contrast stays above 7:1 in every sky; the mock-up shows the number live.

## Where "now" comes from: three options

| | A. Live weather through Timeleaf's own site (recommended) | B. The day's forecast, baked in | C. A real camera |
|---|---|---|---|
| How | A small function on the site (`/sky.json`) asks Open-Meteo for the current cloud cover and weather over the reader's city, at most every 15 minutes, and hands the page four numbers. `sun.js` turns them into the colour | A scheduled build once a day stores the next 36 hours of hourly forecast in the page; `sun.js` picks the current hour | A public webcam in the city; a function averages the colour of the sky part of the picture |
| How "present" | Within 15 minutes | Within the hour, as forecast that morning | The literal sky |
| The reader's browser talks to | timeleaf.ee only | timeleaf.ee only | timeleaf.ee only |
| Needs | The site on Cloudflare (under way, proposal 0005), and one function inside it | A daily deploy; nothing new at run time | A camera with a licence that allows it, for every reader's city; someone to notice when it moves, fogs up or goes offline |
| When it fails | The page falls back to the sun-only colour (a clear sky), then to today's neutral paper | A stale forecast is used until the next build | A black, orange (street lamps) or stuck picture colours the paper wrongly |
| Without JavaScript | The neutral paper, light or dark by the device setting, as today | Same | Same |

**Recommendation: A, with the colour worked out as above.** It is the present weather, the reader's browser still contacts nothing but Timeleaf, and it fails soft. C is what "literal" means, and it is too fragile: at night a camera sees street lamps, not sky; every new reader needs a camera in their city; and nobody is watching it. B is the fallback if a function inside the login-protected site turns out to be awkward (see risks).

Open-Meteo is the same source the paper already uses and credits.

## What changes in the principles

- **Value 14** ("nothing that moves unless the reader moves it") already has one exception, the sun. The colour is set once when a page opens and does not change while you read; no animation. The exception is reworded to "the sky".
- **`sun.js` makes one request**, to the site's own `/sky.json`. Today it "requests nothing". The Content-Security-Policy does not change (`default-src 'self'` already covers it).
- **Value 13** holds: with scripts off, everything works on the neutral paper.
- **Privacy:** the function asks Open-Meteo for a city's weather (coordinates rounded to two decimals, as already in the page), never passing anything about the reader. The readers of a paper share one answer, cached.

## Order of work

1. Remove the skyline and the strips; add the two plain "size of the read" lines; the paper is neutral, day and night by the sun. **Shippable on its own, on GitHub Pages too.**
2. Sun-only sky colour in `sun.js` (no weather yet): the paper already shifts through the day. Contrast test over the whole range of sun heights.
3. After the switch-over to Cloudflare: `/sky.json` and the weather part of the colour. Contrast test over sun × cloud × rain, snow and fog.
4. Rewrite `docs/DESIGN.md` and the about page's "The skyline and the sky" section.

## Risks

- **A function inside the login-protected Pages project** has to be uploaded with the paper and must stay behind Access like everything else. The deploy's outside check then also asks `/sky.json` without a login and expects the login page. If functions and the locked uploader do not get along, option B replaces step 3.
- **Tinted paper can look dirty rather than atmospheric**, especially grey on a phone at low brightness. That is what the mock-up's "how much" dial is for (Q24).
- **Old editions lose their own week's sky.** Today each edition keeps the tint of its week; with a live sky every page shows today's. The dateline sentence ("grey and wet until Tuesday, then clear and cold") can stay as the record of the week (Q26).

## Acceptance

- No spire, strip, hairline, dot or drawn sun anywhere; `build/skyline.py` and its styles are gone.
- An edition says how many pieces and about how long, and each piece says its minutes.
- At a fixed place and instant with fixed weather numbers, `sun.js` gives a fixed colour (tests under `node`, as today); text contrast is 7:1 or better for every combination tested.
- The browser makes no request to any host but the site's own.
- With scripts off, and when `/sky.json` fails, the page is readable on the neutral paper.

## Owner's answers (2026-11-29)

- **Q23.** Yes: "i like it."
- **Q24.** "Clear to see" (the strongest of the three), as long as text contrast stays at 7:1 or better; where it would not, the share of sky is lowered for that sky.
- **Q25.** The thin strip of pure sky colour along the top: yes.
- **Q26.** One line of weather: yes, **but only about the present** ("Tartu · overcast, 2 °C"), not about the week. The week sentence goes. The line is written by `sun.js` from the same live numbers as the colour; without them it is not shown.
- **Q27.** Not answered in words; option A (live, through the site) is taken, since the owner asked for the present. B stays the fallback.

One consequence the owner should know: until step 3 is live, the colour follows the sun only (as if the sky were clear), and there is no weather line.
