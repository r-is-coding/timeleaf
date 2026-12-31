# Decisions and review: proposals 0001–0003

**Date:** 2026-11-27 · **Reviewer:** Claude (Fable 5.2) · **Decided by:** the owner

This page is the outcome of the review. Where it differs from a proposal's text, this page wins.

## Owner's answers

| # | Question | Answer |
|---|---|---|
| Q1 | Does anyone else read *The Loop*? | Not now. Timeleaf grows by giving others **their own** papers, a friend first |
| Q2 | Cloudflare for the private part? | Yes |
| Q3 | Transformer and AISN as roundups (links count as votes)? | Yes |
| Q4 | The friend's interests? | They fill in the questionnaire themselves |
| Q5 | Who pays for the friend's drafting? | The owner. Cap: $2 per edition (default) |
| Q6 | Can the owner read the friend's paper? | **Yes** |
| Q7 | Weekly "your paper is ready" email? | No |
| Q8 | *The Loop*: PR approval or automatic? | **Automatic** (see review note 1) |
| Q9 | Move DNS to Cloudflare? | Yes |
| Q10 | Design references | [Asterisk](https://asteriskmag.com/issues/16/the-dream-of-an-aristotelian-machine), [Gi Effektivt](https://gieffektivt.no/) |
| Q11 | Printable edition? | No |
| Q12 | Colour | Designer's choice; **one fixed look for every paper** for now (no per-paper accents) |

## Review notes (changes to the proposals)

1. **Automatic publishing waits for private hosting.** Q8 says publish automatically, but today the paper is on a public site, and value 10 says nothing goes public without a person approving it. So `review` is a per-reader setting, and *The Loop* stays on `"pr"` until it is behind a login (0002 phase 2). The switch to `"auto"` is then a one-line change.
2. **Q6 changes value 12.** It now reads: a reader's paper is private to them **and the owner of Timeleaf**. The questionnaire and the privacy note say so in plain words, so the friend knows before they sign up.
3. **No shared shelf yet** (0002). `config/shelf.json` is cut from v1. The questionnaire asks for at least three trusted people or publications; add a shelf only if a real reader turns out to need one.
4. **No design bake-off** (0003). The owner delegated the choice, so the three mock-ups are skipped. The designer implements direction **B, "Edition"**, informed by the two references, and the owner reacts to the real thing. One accent colour for all papers (Q12); the "accent per paper" idea is dropped.
5. **No print stylesheet** (Q11) and **no email** (Q7). Both are removed from scope.
6. **The repo stays public until the Cloudflare move.** Making it private now would take the site offline, because free GitHub Pages needs a public repo. Until then, **no friend's data is committed**; the friend is onboarded only after the move.
7. **Order of work:**
   1. 0001 P3, P2, P4, P5, and the per-reader refactor (0002 phase 1), with *The Loop* as the only reader and no change to its address.
   2. Design (0003), in parallel.
   3. Reading room and per-reader private builds (0001 P1, 0002 phases 2 and 4): code can be written and tested now, but it only goes live after the owner creates the Cloudflare account and moves DNS.
   4. Onboard the friend (0002 phase 3).

## Round 2: proposals 0004 and 0005 (owner, 2026-11-29)

| # | Question | Answer |
|---|---|---|
| Q13 | Typeface | Keep Fraunces and Source Serif, with a much smaller masthead |
| Q14 | Weather sets the paper's tint? | Yes |
| Q15 | *The Loop*'s city | **Tartu, Estonia** |
| Q16 | Move behind a login now (0005)? | **Yes** (the owner first said no, then chose private the same day, so that every article can be read inside the site) |
| Q17 | No public page at all? | Accepted: the whole site is behind the login for now |
| New | Day or night edition | **Follows the real sun over the reader's city**: night edition after sunset, day edition after sunrise |

Consequences:

1. **0004 (Skyline) is accepted and built now.**
2. **0005 (private hosting) is accepted.** The whole site moves behind a login on Cloudflare, and every piece is read inside Timeleaf. Other writers' full articles and pictures are never published on a public page (value 11); that is why reading inside the site requires the login. One simplification for this first step: *The Loop* stays at the site's root. Per-reader paths arrive when the friend is onboarded.
3. **One small script, as an enhancement.** A static page cannot know the time, so following the sun needs JavaScript. One small script, served from the site itself, works out whether the sun is above the horizon at the reader's city and sets the day or night edition. With scripts off, the page follows the device's light or dark setting, as before. The Content-Security-Policy changes from `script-src 'none'` to `script-src 'self'`. PRINCIPLES value 13 keeps "works without JavaScript"; value 14's "nothing that moves unless the reader moves it" gains this one exception, because the thing that moves is the sun.
4. **Automatic publishing** (Q8) switches on once the site is behind the login; until the switch-over, editions still arrive as pull requests.

## Round 3: proposal 0006 (owner, 2026-11-29)

| # | Question | Answer |
|---|---|---|
| — | A piece that cannot be brought inside | **Links out**, and that is not a failure |
| Q20 | Private deploy on `pages.dev` back on? | Yes |
| Q21 | Substack feeds: relay on Cloudflare or the owner's PC? | **Cloudflare** |
| Q22 | Is asking from Cloudflare, after GitHub's addresses were refused, within value 11? | **Yes** |
| Q28 | Substack refuses Python's client through the relay but not curl's: fetch the relayed feeds with curl? | **Yes** ("ok", 2026-11-29) |

Consequences:

1. **0006 is accepted as reviewed.** GitHub's runners are refused by everything under `substack.com` (403 on 11 of 12), so capture reads a publication's feed, through a small locked relay on Cloudflare when asked from GitHub.
2. **Value 11's "a no is a no" is read per network, not per attempt:** a refusal aimed at a hosting provider's address range is not a refusal of Timeleaf. A 403 or 429 to the relay itself is still a no, and capture still never pretends to be a browser.
3. **The weekly candidate fetch gets its own proposal (0007).** People's profiles, likes and restacks can be reached only from a home connection. Until 0007, editions are drafted on the owner's PC and automatic weekly publishing waits.

## Round 4: proposal 0008 (owner, 2026-11-29)

| # | Question | Answer |
|---|---|---|
| Q23 | Plain page, coloured by the sky, no spires or strips? | **Yes** |
| Q24 | How much sky in the paper? | **"Clear to see"**, the strongest of the three in the mock-up |
| Q25 | A thin strip of pure sky colour along the top? | Yes |
| Q26 | A one-line weather sentence? | Yes, **about the present only**; the sentence about the week goes |
| Q27 | Where "now" comes from | Live, through the site's own function (not answered in words; taken from "only about present") |

Consequences:

1. **0008 replaces Skyline (0004).** The spires, the week's sky strips and the four weekly tints are removed. Day and night by the sun stay.
2. **An edition no longer keeps its week's sky.** Every page shows the sky of the moment it is opened. The weather stored in old edition files is no longer drawn.
3. **Value 14's exception** is reworded from the sun to the sky: colour and weather line are set once when a page opens.

## Round 5: hosting, weather and the editor (owner, 2026-12-17)

1. **Editions are drafted by hand in Claude Code**, not by the API editor, for now. No `ANTHROPIC_API_KEY` is needed. The owner allows those editions to go straight to `main`.
2. **The paper stays public on GitHub Pages.** Going private (proposal 0005, runbook stage C) is skipped. The private Cloudflare copy is switched off: its deploy workflow is disabled.
3. **No weather at all.** The present-weather line, the weather colour, the stored weekly weather and the sunset line are removed. Day and night, and the clear-sky colour, still follow the sun. This replaces 0008's weather parts and proposal 0009 part B.
4. **Proposals 0009 (parts A and C) and 0010 are accepted for building without a separate review**, with these choices: 0009 A option 1 (rituals only), 0009 C option 1 (Reader View, on the About page), 0010 A and B now, 0010 C1 (X second-hand) now, 0010 D (PauseAI's channels) not while the paper is public.

## Round 6: the place follows the reader (owner, 2026-12-31)

1. **The city is the one of the device's time zone.** The dateline, the day or night edition and the colour of the sky use that zone's main city. In the paper's own time zone (Europe/Tallinn) it stays Tartu, and so it does when the zone is unknown or scripts are off. No permission prompt, nothing stored, nothing sent. This was chosen over the browser's precise location (proposal 0009 part B), and built without a separate proposal.

## What needs the owner

- The three Cloudflare steps in proposal 0005 (Account ID, API token, Zero Trust), the three `gh secret set` commands (the third, `READER_EMAILS`, is the login email).
- Send the questionnaire to the friend once it exists (`docs/onboarding.md`).
