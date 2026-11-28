# ADR 0006 — Cloudflare Pages behind Cloudflare Access

- **Status:** Accepted · 2026-11-29 · supersedes [ADR 0001](0001-static-site-on-github-pages.md) at the switch-over (runbook, *Switch-over*, stage D); until then both hosts run side by side
- **Serves:** PRINCIPLES values 6 (one place, one vibe), 11 (respect writers), 12 (private by default)
- **Context documents:** [proposal 0005](../proposals/0005-private-hosting.md), [DECISIONS.md](../proposals/DECISIONS.md) round 2 (Q16, Q17), [ADR 0005](0005-private-reading-room.md)

## Context

The reading room (ADR 0005) keeps full copies of other people's articles so that a reader never has to leave the paper. Those copies may not be on a public page. Today the site is public on GitHub Pages, which on the free plan also forces the repository to be public. The owner decided on 2026-11-29 that the whole site goes behind a login, so that every article can be read inside it. In this first step *The Loop* stays at the site root; per-reader paths come with the second reader.

## Decision

1. **Host the private build on Cloudflare Pages**, as a direct-upload project (`timeleaf`, production branch `main`). GitHub Actions builds `timeleaf build --private` and uploads `_private/` with `wrangler pages deploy`, pinned to an exact version. Cloudflare never sees the repository.
2. **Put every address behind Cloudflare Access**, with login by a one-time code sent by email. A Pages project answers on three kinds of address, and each gets its own self-hosted Access application: the project's `pages.dev` address, `*.<that address>` (every deployment and preview), and the custom domains. All of them share one reusable Allow policy that lists exactly the addresses in `READER_EMAILS`. Sessions last 730 hours (a month).
3. **Configuration is code, and it converges.** `scripts/cloudflare.py ensure-access` creates what is missing and puts back anything that has drifted (a widened policy, a second policy, a shorter session). It runs on every deploy, before anything is uploaded. It guards the address Cloudflare reports for the project, not one worked out from the project's name.
4. **Check from outside, twice.** `scripts/cloudflare.py verify` asks each address for `/` and for a reading-room page without signing in. Only a redirect to a `*.cloudflareaccess.com` login passes. A 200 fails at once. A 401 or 403 does not pass either, because Cloudflare can refuse a script for reasons that say nothing about what a browser would be shown. The deploy runs this before uploading (so a missing lock stops the run with nothing uploaded) and again after (including the new deployment's own address, which exercises the wildcard rule).
5. **While the repository is public, captured articles exist only on the runner and on Cloudflare.** `deploy-cloudflare.yml` has `contents: read`, no artifacts, no caches and no commits, and tests read the workflow file to keep it so. The Cloudflare secrets are given only to the steps that call Cloudflare; the capture and build steps get none. The workflow does nothing at all until the three secrets exist.
6. **The custom domain moves last, by hand** (runbook, stage C): attach the domain to the project, require the login on it, and only then change DNS. No workflow attaches or detaches a domain or touches DNS, and the deploy token has no DNS permission.

## Alternatives considered

- **Keep GitHub Pages public and add a private subdomain** (say `read.timeleaf.ee` on Cloudflare, with the public paper linking into it). The public site would keep working unchanged and the move would be smaller. Rejected: it is two sites to design, build and keep in step; every piece would send the reader through a login in the middle of reading; the public edition would still show summaries of pieces the reader can only finish elsewhere; and the repository would have to stay public, so the library could never be committed and the friend could never be onboarded (DECISIONS note 6). The owner chose one private site (Q16, Q17).
- **GitHub Pages from a private repository** (GitHub Pro). Makes the repository private but the site stays public: access control for Pages sites needs GitHub Enterprise. It does not solve the problem.
- **HTTP basic auth or a shared password in front of a static host** (Netlify, a Pages Function). One password for everyone, nothing to revoke for one person, and a password to keep somewhere. Access gives each reader their own login with nothing to remember, and removing a reader is one changed list.
- **Encrypting the pages and decrypting in the browser.** Needs JavaScript to read anything (value 13), and the encrypted articles would still be published to the world.
- **A small server with accounts** (a VPS, or Workers with a database). Patching, uptime and a user table for a weekly paper with two readers.
- **Cloudflare Pages connected to the GitHub repository** (Cloudflare builds). Gives Cloudflare access to the repository and builds every branch as a public-until-locked preview. Direct upload keeps the build in one place, lets the lock be checked before the upload, and means only `main` is ever deployed.
- **Terraform for the Access configuration.** The right tool at a larger size. Here it would add a state file to store safely and a second toolchain, for four resources.
- **Access policies written inside each application.** Three copies of the reader list that can drift apart. One reusable policy is corrected in one place.

## Consequences

- **Readers log in.** One code by email, then a month without being asked. Someone not on the list is never sent a code. There is no public page at all for now (Q17); a public "what is Timeleaf" page can come later as its own decision.
- **A second vendor holds the paper.** Cloudflare stores the private build and decides who gets in. Access is free for up to 50 users; Pages is free at this size.
- **The token is powerful.** It can change who is let in. It has three account-level permissions (Cloudflare Pages, Access: Apps and Policies, Access: Organizations, Identity Providers, and Groups; all Edit) and nothing else, lives only in GitHub Actions secrets, and is given to three steps.
- **`READER_EMAILS` is a secret until the repository is private.** After that the addresses can live in each reader's `reader.json`, and the secret can be replaced by reading them from there.
- **Capture shares a runner with the deploy token for now.** ADR 0005 runs capture in a job of its own because it parses hostile HTML. Here the build has to reach the upload without an artifact, so capture, build and upload are one job. The token is kept out of the capture step's environment, and no dependency cache is used. Once the library is committed (step D3), this workflow stops capturing and the separation is back.
- **Every deploy captures again** until the library is committed, because nothing is kept between runs. That is slow (minutes per edition) and asks the source sites for the same pages on every push to `main`. It is acceptable for the few weeks between this change and step D3, and a reason not to linger there.
- **Rollback** is a DNS change back to GitHub Pages until the repository holds captured articles (stage D3). After that there is no way back to a public repository.
- **Headers become possible.** Cloudflare Pages can send real response headers (`_headers`), so the Content-Security-Policy could move out of the `<meta>` tag. Not done here.

## Not verified against a live account

The code was written without Cloudflare credentials, from Cloudflare's API reference and the OpenAPI schema it is generated from. Three things could not be confirmed there and are marked `UNVERIFIED` in `scripts/cloudflare.py` or called out in the runbook:

1. That a missing Pages project answers 404 (the reference says only "4XX"). Any other answer stops the run, so the failure is loud.
2. That an address behind Access redirects to the login before the project's first upload. If it does not, the first run stops before uploading; the runbook says how to run it once without that check.
3. That Pages can validate a custom domain while Access guards it, given the public `/.well-known/acme-challenge/*` exception this script adds, and whether a domain attached through the API gets its DNS record made for it. The runbook checks both by hand and says what to do if the domain does not become active.
