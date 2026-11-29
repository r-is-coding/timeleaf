# ADR 0007 — Substack pieces from their feeds, through a relay on Cloudflare

- **Status:** Accepted · 2026-11-29 · changes [ADR 0005](0005-private-reading-room.md) (decision 1) and [ADR 0006](0006-cloudflare-pages-behind-access.md) (decision 5)
- **Serves:** PRINCIPLES values 6 (one place, one vibe), 11 (respect writers), 12 (private by default)
- **Context documents:** [proposal 0006](../proposals/0006-articles-via-rss.md), [DECISIONS.md](../proposals/DECISIONS.md) round 3 (Q21, Q22)

## Context

The private paper is built on GitHub's runners. Substack refuses those machines for everything under `substack.com`: on 2026-11-29, eleven of twelve runners got HTTP 403 for a publication's feed, its post API and `substack.com`'s own API alike, with Timeleaf's User-Agent and with a browser's. Substacks on their own domains and the picture host `substackcdn.com` answered all twelve. From Cloudflare's network the feeds answered 200 with every post whole (nine of ten requests, one 429), while the API answered 429 every time. From a home connection everything answers.

So nine of the seventeen pieces of edition 1, the ones on `*.substack.com`, could not be brought inside the paper.

A publication's feed (`/feed`) carries its newest twenty or so posts. A free post is whole there, and after Timeleaf's sanitiser it is byte for byte the page the post API gives (checked on four publications). A paid post has only its free part and ends with a paragraph that is nothing but a "Read more" link to itself.

## Decision

1. **Capture asks the feed first.** For a URL shaped like a Substack post (`/p/<slug>`, any host), `substack_feed` fetches `https://<host>/feed` once per host per run and takes the post out of it (`via: "substack-rss"`). The post API and then the plain page remain the fallbacks, and a piece that none of them gives links out, which the owner accepts.
2. **Where the publication answers 403, and only then, the feed is asked through Timeleaf's relay**, a function on Cloudflare (`tools/feed-relay/_worker.js`, Pages project `timeleaf-feeds`). Only for hosts that are `<name>.substack.com`; a Substack on its own domain is never relayed.
3. **The relay can do one thing.** `GET /feed?host=<name>.substack.com` with the key in `X-Timeleaf-Key`. The host must match a fixed pattern, the path is always `/feed`, no other parameter is accepted, redirects are not followed, the answer must be XML under 5 MB. Without the key every request gets 404. It keeps and logs nothing.
4. **A no is still a no.** The relay sends Timeleaf's honest User-Agent and passes Substack's 403 or 429 back unchanged; capture then falls back and ends at a link out. Nothing pretends to be a browser. The owner decided (Q22) that asking from Cloudflare after GitHub's address range was refused is within value 11: that refusal is aimed at a hosting provider, not at Timeleaf, and a feed is what a publication offers to be read elsewhere.
5. **The key is `FEED_RELAY_KEY`**, a GitHub secret. `scripts/cloudflare.py relay-build` writes the uploaded file with the key's SHA-256 in it, so neither the file nor Cloudflare holds the key. The deploy uploads the relay with the existing token (Pages Edit; no new permission) and `verify-relay` checks from outside, on every run, that it refuses a missing key, a wrong key, another site, a look-alike host, an extra parameter and another path. Capture is told the relay's address by that check, so a relay that failed is not used.
6. *(Changed 2026-11-29, see the amendment below.)* **The feeds are fetched before capture, with curl, by a step of their own.** That step holds the relay key, asks the relay for the feed of each `<name>.substack.com` publication the editions link (`timeleaf feed-hosts`), saves each as a file, parses nothing and prints counts only. Capture reads those files (`TIMELEAF_FEED_DIR`) after its own direct request was refused with a 403, and holds no secret at all, so ADR 0006, decision 5 holds again.
7. **Without `FEED_RELAY_KEY` nothing changes:** no relay is deployed, and pieces GitHub cannot fetch link out.

## Alternatives considered

- **Fetch the feeds straight from GitHub** (the first draft of proposal 0006). Tested on one runner, which happened to be the one in twelve that is let through. Rejected by the evidence.
- **Run capture on the owner's PC** (a self-hosted runner or a weekly command). Everything answers there and there is no question about value 11. Rejected for now: the paper would wait for a PC to be on, and a runner on a personal machine would hold the deploy token and parse other people's HTML, which is unsafe while the repository is public. It remains the only way to read people's likes and restacks (proposal 0007).
- **Retry as a browser, or through rotating addresses.** Changes nothing (the 403 does not depend on the User-Agent) and is exactly what value 11 rules out.
- **A general fetch proxy on Cloudflare.** Would also reach the API (429 there anyway) and anything else; an open door to maintain. The relay is deliberately too narrow to be one.
- **Put the relay behind Cloudflare Access with a service token.** The right tool at a larger size. It needs a fourth permission on the deploy token (service tokens) and a second kind of Access application, for a function that returns public feeds. A key checked in the function is enough, and is tested from outside on every deploy.
- **Store the key as a Pages secret.** Cloudflare would then hold the key. Writing only its hash into the uploaded file keeps the key in one place.

## Consequences

- **A second Pages project** (`timeleaf-feeds`) exists, outside the login. What it can return is public anyway; what protects it is that it is useless without the key and useless for anything but Substack feeds. Its deployments are pruned to three.
- **Old pieces fall out of feeds.** A piece is in its publication's feed for about twenty posts. Until the library is committed (runbook, stage D3), every deploy captures every edition again, so pieces of older editions will fall back to links as they leave their feeds. Committing the library soon ends that: each piece is then captured once, in its own week.
- **Paid posts** show their free part and the "rest is for paying subscribers" line, as with the API.
- **Fewer requests to Substack:** one per publication per run, where the API took one per piece.
- **Not covered:** the weekly candidate fetch. People's profiles, likes and restacks live on the `substack.com` API, which answers neither GitHub nor Cloudflare. That is proposal 0007; until then editions are drafted on the owner's PC.

## Amendment, 2026-11-29: curl, not Python, calls the relay

The first deploy with the relay still brought in no `*.substack.com` piece: the log said `relay: 5 HTTP 403`. On one GitHub runner, asking the relay for the same feed three times each way, `curl` got the whole feed every time and Python's `httpx` (HTTP/1.1 and HTTP/2) got "The feed answered 403" every time. The relay sends Substack the same request in both cases, so Substack's protection judges the client that calls the relay.

The owner was asked whether choosing the client that gets through is within value 11, since it comes closer to working around a bot check than asking from another network did. Answer: yes (DECISIONS round 3, Q28). Timeleaf still says who it is in every request, and still takes a refusal of the relay itself as a no.

Side effect, welcome: capture no longer holds any secret.

## Verified live

- The relay's rules were run under Node against the built file (missing key, wrong key, other site, look-alike host, encoded-path trick, extra parameter, two hosts, other path, POST, a real feed) on 2026-11-29.
- Capture through feeds from the owner's PC brought in 17 of 17 pieces of edition 1, eleven of them `substack-rss`, with seven feed requests.
- The first deploy with the relay is recorded in the pull request that added this ADR.
