# Proposal 0009 — A newspaper feel, the sky where you are, and a reader for the pages you click

**Status:** Draft for review · 2026-12-17 · **Author:** Claude (Opus 5.5, in Claude Code)
**Builds on:** [proposal 0008](0008-plain-paper-live-sky.md) (plain paper, live sky), which stays in force except where this says otherwise

## The brief, in the owner's words (2026-12-17)

> could you include a "newspaper" feel for the page and do it so that the weather is based on the USER's current location (with permission ofc)

> and can we have some firefox browser plugin that makes the PAGES we click look similar (minimalistic at the very least, at the very least link to an existing browser plugin)

Three separate changes. Each part below can be accepted, changed or refused on its own.

---

## Part A — A newspaper feel

### What the principles already say

Value 15 says The Loop borrows the newspaper's **rituals** (masthead, dateline, sections, a lead story, an end) and not its **material** (paper textures, cramped columns on a phone, tiny print). Value 13 says usable wins over striking. So "newspaper feel" should come from rituals and typography, not from a fake paper texture.

### What would change (recommendation)

| Today | Proposed |
|---|---|
| Masthead: "The Loop" in Fraunces, date on the right | A centred masthead between two rules, a thick one above and a thin one below, as on a front page. Under it, one dateline row: `No. 2 · Thursday 17 December 2026 · Tartu · 26 November – 17 December` |
| Section labels in small caps | Section heads set as newspaper section heads: small caps over a full-width rule, with the section's note as a standfirst under it |
| Lead story beside the lede | The lead story gets a larger headline set across the width, with a drop cap at the start of its body |
| Items in one column | On screens wider than about 1100 px, the index and the short Policy desk items go in **two or three columns** separated by thin vertical rules. On phones there is always one column (value 15: no cramped columns on a phone) |
| Last line: "That is all for this week." | Kept, set like a newspaper's end mark, with a short centred rule above it |

What stays: the type families (Fraunces and Source Serif 4), the text sizes, the 66-character measure for body text, contrast of at least 7:1, the day and night editions and the sky colour. No paper grain, no yellowed tint, no fake folds.

### Options

1. **Rituals only** (recommended): the table above. CSS and template changes only, no new script.
2. **Rituals plus a broadsheet grid**: also lay the front page out as a grid of stories of different sizes on wide screens. Looks most like a newspaper; much more work, and harder to keep readable.
3. **Material too**: paper texture and an off-white tint. This goes against value 15 and is not recommended.

### Open question A1

Which option? If 1, should the dateline name the reader's city (Tartu)?

---

## Part B — The sky and weather where the reader is, with permission

### What happens today

`sun.js` reads the reader's city from `<html data-lat data-lon>`, set from `reader.json` (Tartu). On the private copy on Cloudflare, `/sky.json` (the site's own function, `build/sky_worker.js`) returns the current weather over that fixed place from Open-Meteo, cached for 15 minutes. The public site on GitHub Pages has no function, so it only has the sun.

**Owner's decision, 2026-12-17:** timeleaf.ee stays public on GitHub Pages; runbook stage C (moving it to Cloudflare behind a login) is skipped. GitHub Pages cannot run the site's own `/sky.json`, so on the public site the reader's browser asks Open-Meteo directly.

### What would change (recommendation)

1. **The present-weather note on the public site.** A small line at the top of the paper, "Light rain over Tartu now", as the private copy already shows. `sun.js` fetches the current weather once per page from `https://api.open-meteo.com/v1/forecast` (free for non-commercial use, no key, allows browser requests) for the reader's city, and keeps the answer in `sessionStorage` for 15 minutes. CSP adds exactly `connect-src 'self' https://api.open-meteo.com`. The About page says the browser asks Open-Meteo for the weather, and credits it. Without JavaScript, or if the request fails, the line stays hidden and the page is unchanged.
2. **Nothing is asked on page load.** A small text link in the footer reads "Use my location for the sky". The browser asks for permission only when the reader clicks it. Value 14 (calm) and the browser's own rules both argue against a prompt on arrival.
3. If the reader allows it, `sun.js` reads the position **once**, rounds it to 0.1° (about 10 km), and keeps it in `localStorage` on that device only. The rounded position is sent only to Open-Meteo, for the weather.
4. The sun position, the day or night edition, the sky colour and the weather line all use that place. The line names it: "Light rain near you now" (Open-Meteo's forecast API returns no place name, and a reverse-geocoding service would be one more third party).
5. "Back to Tartu" (the reader's own city) clears the stored place. If permission is refused or fails, nothing changes and nothing is shown.
6. The private Cloudflare copy keeps using its own `/sky.json` and may take `?lat=&lon=` the same way, so its browser still talks only to its own site.

### What this needs

- **Value 14 changes**: "the real sky over the reader's city" becomes "over the reader's city, or where the reader is, if they ask". The script still runs once when a page opens.
- **The public site's promise changes**: today `test_no_third_party_requests` pins that the page talks only to timeleaf. That becomes "only to timeleaf and Open-Meteo, and to Open-Meteo only from the script". The test is changed to allow exactly that one host.
- Tests: rounding (never more than 1 decimal leaves the browser), no prompt without a click, fallback to the reader's city, CSP lists exactly one extra host.

### Open questions B1–B3

- **B1** Remember the place per device until cleared (recommended), or ask every visit?
- **B2** Should the edition's printed weekly weather (the `weather` field in the edition, for Tartu) also follow the reader's place? Recommended no: the edition is printed once, for the reader's city; only the live sky follows the device.
- **B3** Is it acceptable that the reader's browser contacts Open-Meteo directly? It is the only way to have live weather on GitHub Pages. The alternative is no live weather on the public site.

---

## Part C — Pages you click look like The Loop (Firefox)

### What happens today

Most pieces already open inside The Loop's reading room in its own typography (value 6). What does not: pieces that could not be captured, the extra links under an item (`more`), and every link inside an article.

### Options

1. **Firefox Reader View, today, no work** (recommended first step). Built into Firefox: the page icon in the address bar, or F9. Set it once to serif, a warm or dark theme, and a narrow width, and most article pages look plain and close to The Loop. The About page would say this in one paragraph.
2. **An existing add-on**: *Tranquility Reader* (addons.mozilla.org) turns pages into a clean reading view on click and lets you set fonts and colours; *Stylus* applies a user style to chosen sites. Both are established add-ons; neither is ours, so we do not control their updates or what they can read.
3. **Our own small add-on, "Timeleaf Reader"**: a WebExtension that, on a click of its toolbar button (never automatically), runs Mozilla's Readability library on the page and shows the article in The Loop's fonts, colours and measure, with a link back to the edition. Signed by Mozilla as an *unlisted* add-on and installed from a file, so it is not public in the store. Permission: `activeTab` only (it can read a page only when clicked). Roughly a day's work plus Mozilla's automatic signing.

Recommendation: 1 now (a sentence on the About page), and 3 only if Reader View feels too unlike The Loop after a few weeks of use. Option 2 is listed because the owner asked for a link; it adds a third party with broad page access for little gain over Reader View.

### Open question C1

Start with Reader View (1), or go straight to our own add-on (3)?

---

## Order of work, if accepted

1. Part C, option 1: a paragraph on the About page. (Smallest; no risk.)
2. Part A: templates and CSS, with screenshots at 390 px, 1000 px and 1400 px in the PR.
3. Part B: the present-weather note on the public site, then location by permission.
4. Part C, option 3, only if asked.

## Risks

- **Part A** can drift into decoration. Check against value 15 with screenshots in the PR; drop anything that does not carry information or a ritual.
- **Part B** handles location, which is personal data. The rounding, the click-only prompt, device-only storage and the unchanged CSP are what make it acceptable; the tests must pin all four.
- **Part C, option 3** means maintaining an add-on and its signing. Reader View costs nothing.

## Acceptance

- A: the front page reads as a newspaper front page in a screenshot at 1400 px, and is one plain column at 390 px; contrast tests pass; no new script; no image textures.
- B: with no click, no permission prompt appears and behaviour is unchanged; the public site shows the present-weather note for Tartu; after allowing, the sky and weather line follow the device's place within 15 minutes; the only request beyond the site's own origin goes to api.open-meteo.com; no value with more than 1 decimal is sent or stored; "Back to Tartu" restores the default.
- C (option 1): the About page tells the reader how to use Reader View.
