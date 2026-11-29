# Proposal 0006 — Read Substack pieces from their RSS feeds, through Cloudflare, then finish going private

**Status:** Reviewed 2026-11-29 (Claude Fable 5.2), **changed by the review**; waits for the owner's answers to Q21 and Q22
**Carries out:** [proposal 0005](0005-private-hosting.md) (the owner confirmed "go private" again on 2026-11-29) · **Needs:** ADR 0005 (reading room), ADR 0006 (Cloudflare + Access), both merged

## Review: what changed and why

The first draft said GitHub's machines can read Substack's feeds, on the strength of one test run. The review repeated the test on twelve runners and **that claim is wrong**:

| Asked from | `*.substack.com` feed | `*.substack.com` and `substack.com` API | Substack on its own domain (feed and API) | Pictures (`substackcdn.com`) |
|---|---|---|---|---|
| GitHub runners (12, three machine types) | **403 on 11 of 12** | 403 on the same 11 | 200 on 12 of 12 | 200 on 12 of 12 |
| Cloudflare (5 runs) | **200**, whole feed, on 9 of 10 requests (one 429) | 429 every time | API 429 | not asked |
| The owner's PC | 200 | 200 | 200 | 200 |

So Substack refuses GitHub's addresses for everything under `substack.com`, whatever is asked and whatever the User-Agent (a browser User-Agent got the same 403). The first draft's test happened to land on the one runner in twelve that is let through. This also explains the deploy exactly: the nine pieces that failed are the nine on `*.substack.com`; the two Substack pieces on their own domains were captured.

Consequences for the proposal:

1. **Option A as drafted (capture reads feeds from GitHub) would have fixed almost nothing.** It is replaced by A′: the feed is fetched **from Cloudflare** by a small relay, or by B (the owner's PC).
2. **The owner's Q18 "yes" was given on the wrong evidence** and is asked again as Q21.
3. **The candidate fetch is taken out of this proposal.** People's profiles, likes and restacks live on the `substack.com` API, which neither GitHub nor Cloudflare can reach. That is not "some weeks miss them" (the draft's Q19) but "every week, unless the fetch runs at home". It decides what the paper is made from and gets its own proposal (0007). Until then editions are drafted on the owner's PC, as edition 1 was.
4. Things the draft left open are now checked (below): the paywall marker, that the feed's HTML gives the same page as the API's, feed size, and pictures.

## Why

The private paper is built and locked: `timeleaf.pages.dev` deploys behind the login and passes its outside check (re-enabled 2026-11-29, run 46232019461). What fails is filling it: capture brings in **8 of 17** pieces of edition 1. The owner accepts a link out for a piece that cannot be brought inside, but nine of seventeen is most of the paper.

## Evidence (all 2026-11-29)

1. **The feeds hold the whole article.** For all ten Substack pieces of edition 1, the feed's `content:encoded` has the same text as the post API's `body_html` (1–4 % longer: Substack's footer).
2. **After Timeleaf's sanitiser the two are the same page.** Four pieces (thezvi, psychotechnology, astralcodexten.com, bengoldhaber) were run through `capture.sanitise.sanitise` from both sources: the output was **byte-for-byte identical**, pictures included. No change to the sanitiser is needed.
3. **Paid posts are recognisable.** In a feed, a paid post carries only its free part and ends with a paragraph that holds nothing but a "Read more" link to the post itself. On a mostly paid publication 18 of 20 feed items end that way and all 18 are `only_paid` in its archive; across five free publications, 0 of 88 do. (Two smaller feeds had 1 and 2 such items, consistent with their paid posts.)
4. **Cloudflare receives whole feeds.** A throwaway function on Cloudflare got the complete feed (20 items, 20 with full text, up to 2.3 MB) for four of five publications, and thezvi's twice; one answered 429, so requests need spacing and a retry.
5. **Pictures are not blocked.** `substackcdn.com` answered every GitHub runner; capture can keep fetching pictures directly.
6. **Feed size.** The largest feed seen is 2.3 MB (thezvi: twenty long posts). Capture's page limit is 5 MB.
7. **A feed holds the newest 20 posts.** For thezvi that is about four weeks.

All probe branches and throwaway Cloudflare projects were deleted after use.

## Options

| | A′. Feed relay on Cloudflare (recommended) | B. Run capture on the owner's PC | A (draft). Feeds straight from GitHub |
|---|---|---|---|
| What | A tiny function on Cloudflare fetches `https://<name>.substack.com/feed` when GitHub is refused; capture reads the piece out of it | A self-hosted runner, or a weekly command, on the owner's Windows PC | — |
| Evidence | Feed 200 from Cloudflare on 9 of 10 requests | 200 for everything | **403 on 11 of 12 runners: rejected** |
| Works with the PC off | Yes | No: that week's Substack pieces link out until it runs | — |
| New moving parts | One function (~50 lines), one secret, ~100 lines of Python + tests | A runner service on a personal machine that would hold the deploy token and parse other people's HTML; unsafe while the repository is public | — |
| Also fixes the candidate fetch | Publications only (0007) | Everything | — |
| Value 11, "a no is a no" | **Needs a decision (Q22)** | No tension: it is the reader's own connection, like any feed reader | — |

**Recommendation: A′**, with the fallback the owner already accepted (a piece that cannot be fetched links out). B stays the answer for 0007 if the owner wants friends' likes and restacks in the paper.

### The principle question behind A′ (Q22)

ADR 0005 says capture announces itself honestly and never retries a 403 as a browser, because "a site that refuses Timeleaf has declined to be copied". Asking again from another network after a 403 is close to that line, and the owner should decide it knowingly. The reviewer's reading is that it stays on the right side, for three reasons: the refusal is aimed at GitHub's address range, not at Timeleaf (a browser gets the same 403 there, and Timeleaf's honest User-Agent gets 200 from Cloudflare and from a home connection); a feed is what a publication offers to be read elsewhere; and the relay still sends the honest User-Agent and still takes a 403 or 429 **from Cloudflare** as a no. If the owner reads it differently, the choice is B.

## What changes (option A′)

1. **The relay** (`tools/feed-relay/_worker.js`, its own Pages project `timeleaf-feeds`, deployed by the existing workflow with the existing token; no new Cloudflare permission):
   - Answers one request shape only: `GET /feed?host=<name>.substack.com`. The host must match `^[a-z0-9-]+\.substack\.com$`; the path is always `/feed`; redirects are not followed. It cannot be used to fetch anything else.
   - Requires a shared key in a header (`FEED_RELAY_KEY`, a new GitHub secret, set on the project by `scripts/cloudflare.py`). Without it: 404.
   - Sends Timeleaf's honest User-Agent, passes Substack's status through, returns the body only when it is XML and under 5 MB. Stores and logs nothing.
   - Not behind Access (a workflow cannot log in by email). `scripts/cloudflare.py verify` gains a check that it answers 404 without the key.
2. **Capture** (`src/timeleaf/capture/sources.py`, `library.py`): a new `substack_feed()` tried before `substack()`:
   - Ask `https://<host>/feed` directly (this is what works on the owner's PC and for own-domain Substacks everywhere). On 403 from a `*.substack.com` host, and only if a relay is configured, ask the relay. One feed request per host per run, cached; 429 is retried with the client's existing back-off.
   - Parse with `lxml.etree` (`resolve_entities=False, no_network=True`); the feed is hostile input like any page.
   - Find the item whose link path is `/p/<slug>`. Take `content:encoded`, `title`, `dc:creator`, `pubDate`, `description`, the channel title (publication) and the `enclosure` (cover).
   - **Paywall:** if the body ends with the lone "Read more" link to the post itself, remove that paragraph and set `paywalled`.
   - Post not in the feed, or no feed: fall through to the post API, then the plain page, as today; then the link out.
   - `via` gains `"substack-rss"`: in `Raw`, in `Capture` (`models.py`) and in `docs/schemas/capture.schema.json`.
3. **The deploy workflow** gives the capture step two values, the relay's address and `FEED_RELAY_KEY`. ADR 0006 says the capture step gets no secrets, and a test enforces it. This is a deliberate, narrow exception: the key only lets its holder read public feeds through the relay; the Cloudflare token stays out of that step. The test and ADR 0006 are updated to say exactly that.
4. **Tests:** feed fixtures (subdomain, own domain, paid post, post missing from the feed, malformed XML, an entity-expansion attempt, a feed over the size limit); relay rules (wrong host, extra path, missing key, redirect); the identical-after-sanitising check as a regression test.
5. **Do stage D3 soon after** (commit the library). Until then every deploy captures every edition again, and a piece older than its feed's newest 20 posts can only come from the API, which GitHub cannot reach, so old editions would slowly lose pieces to links. Once the library is committed, a piece is captured once, in its own week.

## Then: finish the switch-over ([runbook](../runbook.md), *Switch-over*)

| Step | Who | State |
|---|---|---|
| A. Cloudflare account, token, Zero Trust, three secrets | Owner | **Done** (2026-11-28) |
| B1. Deploy to `timeleaf.pages.dev` behind the login | Workflow | **Done**, running again since 2026-11-29 (Q20) |
| B2. Owner logs in on a phone and reads a piece | Owner | To do (possible now: 8 pieces open inside) |
| This proposal: relay + feed capture | Claude | After Q21 and Q22 |
| C. Attach timeleaf.ee, lock it, change DNS | Owner + Claude, one sitting | To do |
| D. GitHub Pages off, repository private, commit the library | Claude, with the owner's go | To do |
| Automatic weekly publishing | — | Waits for proposal 0007 (where the weekly fetch runs) |

## Acceptance

- A deploy from GitHub captures the free `*.substack.com` pieces of the current edition, with their pictures, and names in the log (by number) the ones it could not. Missing a piece is allowed (owner, 2026-11-29); it then links out.
- The library's `via` shows `substack-rss` for them; no post API is asked when the feed has the post.
- A paid post shows only its free part and the "rest is for paying subscribers" line, with no stray "Read more".
- The relay answers 404 without the key and refuses any host that is not `<name>.substack.com`, checked from outside on every deploy.
- Then proposal 0005's acceptance, except automatic publishing, which moves to 0007.

## Owner's answers so far

- **Fallback (2026-11-29):** "if u cant get something on the website its ok to use link as fallback." A piece that cannot be brought inside keeps its summary and a link to the original, and this is not a failure.
- **Q18 (2026-11-29):** Yes to feeds. *Given on the first draft's evidence; asked again as Q21.*
- **Q20 (2026-11-29):** Yes; the private deploy on `pages.dev` is switched back on.

## Questions for the owner

- **Q21.** GitHub cannot read Substack's feeds after all. Fetch them through a small relay on Cloudflare (A′, recommended), or on your PC (B)?
- **Q22.** Are you comfortable that asking for a public feed from Cloudflare, after GitHub's addresses were refused, respects the writers and Substack (the reasoning is above)? If not, the answer to Q21 is B.
- **For 0007, not blocking this:** do you want friends' likes and restacks in the paper enough to run the weekly fetch on your PC? They cannot be fetched from anywhere else.
