# ADR 0005 — A private reading room: capture, sanitise, self-host, private build only

- **Status:** Accepted · 2026-11-28
- **Serves:** PRINCIPLES values 6 (one place, one vibe), 11 (respect writers), 12 (private by default); US-2, US-10
- **Context documents:** [proposal 0001, P1](../proposals/0001-feedback-round-1.md), [DECISIONS.md](../proposals/DECISIONS.md) notes 6 and 7

## Context

The reader asked to read every piece, with its pictures, inside Timeleaf instead of on Substack or LessWrong. Doing that means keeping a copy of other people's work. Republishing that copy on a public website would break value 11 and, for paid posts, Substack's terms. Personal, private copies for one reader are what read-later apps do. Today the repository and timeleaf.ee are public (free GitHub Pages needs a public repository), and the private hosting (Cloudflare Pages + Access) does not exist yet.

## Decision

1. *(Changed by [ADR 0007](0007-substack-feeds-through-a-relay.md): Substack posts are read from the publication's feed first, through Timeleaf's relay where GitHub is refused; the post API is the fallback.)* **Capture** at edition time: `timeleaf capture` fetches the full text of every linked item through the same polite `Http` client as the fetcher: Substack's post API (`/api/v1/posts/<slug>` on the post's own host, so custom domains work), LessWrong's GraphQL (`contents { html }`), and `trafilatura` for any other page. It never logs in, so a paid post has only the free part Substack serves to anyone.
2. **Sanitise** with `nh3` (ammonia) and an explicit allow-list; an `lxml` pass before it turns embeds into a plain "Embedded post: <url>" line. The sanitiser runs again when a page is rendered, so a tampered library file cannot inject markup.
3. **Self-host pictures**: download, convert to WebP at most 1200 px wide, strip metadata, cap 30 per item and 10 MB per file. Pages then load nothing from other servers (the CSP stays `img-src 'self' data:`; captured HTML can never carry a `data:` URL, because the sanitiser allows only http(s) and library file names).
4. **Store** one JSON per item in `readers/<id>/library/<edition-date>/` (the `Capture` model, `docs/schemas/capture.schema.json`), next to its pictures.
5. **Private build only.** Reading-room pages (`/read/<date>/<n>/`) are produced only by `timeleaf build --private`. The public build never reads the library and its output is byte-for-byte what it was before (a test builds it with and without a library and compares). The private build is `noindex` and has the reading room out of the sitemap.
6. **Until the repository is private**, the library is git-ignored, and the weekly workflow runs `capture` only to prove it works: nothing is uploaded, committed or deployed. The hosting change (Cloudflare) removes the ignore line, keeps the library in the private store, and deploys the private build behind Cloudflare Access.

7. **An honest User-Agent, and a "no" is a no.** Capture always announces itself as `timeleaf/<version> (+https://timeleaf.ee/about)`. Unlike the candidate fetcher, it never retries a 403 with a browser User-Agent (`Http(ua_fallback=False)`): a site that refuses Timeleaf has declined to be copied, and the item falls back to the summary and a link out (value 11).
8. **Hostile input is contained.** Captured pages choose URLs we then fetch (pictures, redirects), so capture's client refuses any host that resolves to a non-public address and any non-default port, on every redirect hop (an SSRF guard). Pictures get one try, a 20-second read deadline, and a host that fails twice is skipped for the run; only JPEG, PNG, GIF and WebP are decoded. Any error inside one item, of any kind, marks that item failed (the reason is the error's class name only) and the run continues. A new attempt replaces a good capture only if it succeeds. In the workflow, capture runs in its own job with read-only permissions and no stored git credentials.

## Consequences

- **Copyright.** Captured texts are personal copies for one reader. They must never reach a public URL, a public repository, a public workflow artifact or a public log; `timeleaf capture` prints item numbers and counts, never titles. Every page credits the writer and links the original ("Original on <host>"). A writer who asks to be left out is removed from the library by hand (delete their `<n>.json` and pictures) until there is a setting for it.
- **Paywalls.** Only the free part is ever captured; the page says "The rest is for paying subscribers of <publication>" with a link. Logging in to capture paid text is out of scope.
- **Storage.** A week is roughly 17 items × (50–200 KB of HTML + up to 30 pictures at 20–150 KB): expect 5–30 MB per edition, about 1 GB a year. That is why it will live in a private store (a private repository or R2), not in the site repository's history.
- **Fragility.** Substack's and LessWrong's APIs are undocumented; when they change, capture fails per item and the reading-room page falls back to the paper's summary and a clear link out. Editions are never blocked by capture (`continue-on-error` in the workflow).

## Deferred

- **The secondary `more[]` links** of an item are not captured. They still open the original.
- **The colophon does not yet report uncaptured items.** Value 8 (honest about blind spots) would have the edition say which pieces could not be brought inside; today that is only in the library's `<n>.json` files.
- **Capture runs before human review.** In the workflow it runs right after the edition is drafted, in parallel with the pull request, so it fetches pieces a person may still remove. Nothing it fetches is published, but once the library is stored privately, capture should move to after approval (on merge, or after the automatic checks for `review: "auto"` papers).
- **Private hosting**: deploying the private build is decided in [ADR 0006](0006-cloudflare-pages-behind-access.md). Storing the library and removing the `.gitignore` line (`**/library/`) wait for the repository to be private (runbook, *Switch-over*, step D3).
