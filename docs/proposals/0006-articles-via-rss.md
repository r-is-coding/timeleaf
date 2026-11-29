# Proposal 0006 — Read Substack pieces from their RSS feeds, then finish going private

**Status:** Draft, for review · 2026-11-29
**Carries out:** [proposal 0005](0005-private-hosting.md) (the owner confirmed "go private" again on 2026-11-29, after a day of "external links for now") · **Needs:** ADR 0005 (reading room), ADR 0006 (Cloudflare + Access), both merged

## Why

Everything for the private paper is built and the lock works: the `pages.dev` copy deployed behind the login and passed its outside check (run 46205686249). What fails is filling it. In that run capture brought in **8 of 17** pieces; all 9 failures were `*.substack.com` posts, and those pieces fall back to a link out. A private paper where half the pieces still send you to Substack does not meet proposal 0005's acceptance ("reads a full article … without leaving timeleaf.ee").

Capture asks Substack's post API (`https://<host>/api/v1/posts/<slug>`) once per piece. From GitHub's and Cloudflare's machines Substack answers that API with 403 or 429 some of the time, and the weekly candidate fetch hits the same wall.

## Evidence (2026-11-29)

**1. The feeds hold the whole article.** For every Substack piece in edition 1 (including two on custom domains), the RSS item's `content:encoded`, compared with the post API's `body_html`, from the owner's PC:

| Piece | RSS text (chars) | API text (chars) | Pictures in RSS |
|---|---|---|---|
| thezvi · claude-and-levent-alpoge-prove-the | 43,124 | 42,143 | 10 |
| thezvi · jensen-huang-reinstated-as-nvidia | 49,956 | 48,292 | 6 |
| thezvi · gpt-62-astra-and-sol-the-system-card | 30,828 | 30,396 | 23 |
| thezvi · ai-196-the-return | 98,123 | 95,409 | 18 |
| artificialintelligenceact · newsletter-115 | 7,571 | 7,462 | 1 |
| psychotechnology · opioid-withdrawal | 34,671 | 33,211 | 9 |
| openwisdom · an-urgent-message | 24,025 | 23,925 | 1 |
| bengoldhaber · jhana-meditation | 8,535 | 8,241 | 3 |
| astralcodexten.com · anima-bicameral | 18,869 | 18,173 | 1 |
| blissbrah.blog · how-to-jhana | 3,479 | 3,371 | 1 |

The RSS copy is 1–4 % longer: the same body plus Substack's footer (subscribe and share buttons), which the sanitiser already drops. All ten posts were free ("audience: everyone").

**2. The feeds answer GitHub and Cloudflare.** A throwaway workflow on GitHub's runners (branch deleted afterwards) got **200 from all seven feeds**. The earlier Cloudflare probe (PR #12) got 200 from RSS and 429 from every API. In the same GitHub run the post API also answered 200, so the blocking is intermittent: it depends on the runner's address and how many requests are made, and it cannot be relied on in either direction.

**3. Fewer requests.** A feed is one request per publication; edition 1's nine Substack pieces need five feed requests instead of nine API calls, and fewer requests is exactly what a rate limit rewards.

**Not tested:** whether `substackcdn.com` serves the pictures to GitHub's runners (the probe's picture check did not find a URL to ask). Pieces captured from LessWrong and the web in the same run did get their pictures, but none were on Substack's CDN.

## Options

| | A. Feeds first (recommended) | B. Self-hosted runner on the owner's PC | C. A, with B kept as a fallback |
|---|---|---|---|
| What | Capture reads `https://<host>/feed`, finds the post by its slug, uses `content:encoded`. API and plain page only if the post is not in the feed | The weekly workflow and the deploy run on the owner's Windows PC, where Substack answers normally | A in code; set up B only if A misses pieces for two weeks running |
| Works when the PC is off | Yes | No: the edition waits | Yes |
| New moving parts | One parser (~80 lines + tests) | A runner service, its updates, and a home machine that holds the deploy token and parses hostile HTML | As A |
| Fixes the candidate fetch too | Partly (publications yes, people's likes and restacks no; see below) | Yes | Partly |
| Respect for writers (value 11) | Same as today: the feed is what Substack publishes for readers and feed readers | Same | Same |

**Recommendation: A.** It needs nothing running at home, uses the one route that worked from every network tested, and does not weaken the security story of ADR 0006 (a self-hosted runner would put the deploy token and the hostile-HTML parsing on a personal machine).

## What changes (option A)

1. **Capture (`src/timeleaf/capture/sources.py`).** A new `substack_feed(http, url)` before the existing `substack()`:
   - Fetch `<scheme>://<host>/feed` once per host per run (cached, like `Substack.profile`), with the honest User-Agent and the SSRF guard already on capture's client.
   - Parse with `lxml.etree` and `resolve_entities=False, no_network=True` (the feed is hostile input too).
   - Match the item whose `<link>` path ends in `/p/<slug>`. Take `content:encoded` as the HTML, `title`, `dc:creator` (authors), `pubDate` (date), `description` (subtitle), the channel `title` (publication) and the `enclosure` image (cover).
   - Not in the feed (older than the newest ~20 posts), or the feed fails: fall through to the post API, then to the plain page, as today.
   - `Raw.via` becomes `"substack-rss"` so the library shows which route worked.
2. **Paywalls.** The feed does not say whether a post is paid. For paid posts Substack's feed carries only the free part (the same part the API gives), so nothing extra is captured. To keep the "The rest is for paying subscribers" line honest, `paywalled` is set when the feed body contains Substack's paywall marker; the exact marker is checked against one real paid post during implementation, and if none is reliable, the API is asked for that one post only.
3. **Candidate fetch (`src/timeleaf/fetch/substack.py`).** `Substack.archive()` reads the publication's feed when the archive API fails, so followed publications still arrive. **People's likes and restacks** (`activity`, `profile`) have no feed. They stay on the API, best effort: when Substack refuses, the edition is made without that week's recommendations and the colophon says so (value 8). Whether that is good enough is Q19.
4. **Capture moves after the decision to publish** (ADR 0005, *Deferred*), as planned for stage D3, once the library is committed. Not part of this change, listed so it is not forgotten.
5. **Tests:** feed fixtures (Substack subdomain, custom domain, a paid post, a post missing from the feed, a malformed feed, an entity-expansion attempt) and a check that the footer is gone after sanitising.

## Then: finish the switch-over (already written, [runbook](../runbook.md), *Switch-over*)

| Step | Who | State |
|---|---|---|
| A. Cloudflare account, token, Zero Trust, three secrets | Owner | **Done** (2026-11-28) |
| B1. First deploy to `timeleaf.pages.dev` behind the login | Workflow | **Done**, then the workflow was disabled; re-enable with `gh workflow enable deploy-cloudflare.yml` |
| B2. Owner logs in on a phone and reads a piece | Owner | To do, after this change |
| C. Attach timeleaf.ee, lock it, change DNS | Owner + Claude, one sitting | To do |
| D. GitHub Pages off, repository private, commit the library, *The Loop* publishes automatically | Claude, with the owner's go | To do |

The private deploy can be re-enabled now, in parallel with this change: it already captures every non-Substack piece, and it holds nothing public.

## Acceptance

- A deploy from GitHub captures the free Substack pieces of the current edition, with their pictures, and names in the log (by number) the ones it could not. Missing a piece is allowed (owner, 2026-11-29); it then links out, as today.
- No other route is asked when the feed has the post (visible in the library's `via`).
- A paid post shows only its free part and the "rest is for paying subscribers" line.
- The weekly run produces an edition when Substack's API refuses, with publications from their feeds and the gap in recommendations stated in the colophon.
- Then proposal 0005's acceptance: every address shows the login to strangers; the owner reads a full article on a phone at timeleaf.ee; the repository is private.

## Owner's answers so far

- **Fallback (2026-11-29):** "if u cant get something on the website its ok to use link as fallback." So a piece that cannot be brought inside, by any route, keeps its summary and a link to the original, and this is not a failure. It also makes option B (the home-PC runner) less needed: it would only be worth setting up if many pieces fall back every week.

- **Q18 (2026-11-29):** Yes, option A (feeds); B only if many pieces fall back every week.
- **Q20 (2026-11-29):** Yes, the private deploy on `pages.dev` is switched back on now.

## Questions for the owner

- **Q18.** Option A (feeds), keeping B as a fallback only if A falls short?
- **Q19.** Fine if a week's paper sometimes misses your friends' likes and restacks when Substack refuses, with the colophon saying so?
- **Q20.** Re-enable the private deploy on `pages.dev` now, before this change lands, so you can try the login and the reading room on your phone this week?
