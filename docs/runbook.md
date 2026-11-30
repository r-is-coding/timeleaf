# Runbook

How to run, fix and change Timeleaf. Commands assume the repo root and [uv](https://docs.astral.sh/uv/).

Everything about one reader is in `readers/<id>/`. Commands take `--reader <id>`; without it they use the only reader, or `primary_reader` from `config/site.json` when there are several. Today there is one reader, `richard`, whose paper is *The Loop*.

## Local setup

```bash
uv sync                                  # Python 3.12 + dependencies (from uv.lock)
uv run pre-commit install                # optional: lint, format, mypy and secret scan on commit
uv run pytest                            # tests, no network
uv run timeleaf build && uv run timeleaf serve   # http://127.0.0.1:8000
```

## The weekly cycle

1. **Friday 05:00 UTC** `weekly-edition.yml` runs once for each reader: fetch → Claude drafts → validate. What happens next depends on `review` in the reader's `reader.json`.
2. **`review: "pr"`** (*The Loop*): it opens PR **"The Loop · Edition N · DATE"** labelled `edition`.
   1. **Review the PR.** Read the run summary in the PR body, open the preview (artifact `preview-<id>-DATE` from the run), and read every item.
   2. **Edit if needed** directly in GitHub: open `readers/<id>/editions/DATE.json` in the PR → pencil icon → commit to the same branch. CI re-validates.
   3. **Merge.** `deploy.yml` publishes to https://timeleaf.ee within a couple of minutes.
3. **`review: "auto"`**: the edition is committed straight to `main`, with no PR. This is only for a paper that is not public (PRINCIPLES value 10). No reader uses it yet, and `timeleaf reader check` refuses it for the paper on the public site. *The Loop* switches to it once it is behind a login. Note that `main` must then accept pushes from the workflow's token (branch protection).

To skip a week, close the PR without merging.

## Common tasks

| Task | How |
|---|---|
| Run an edition now | Actions → *Weekly edition* → *Run workflow* (optionally for one **reader**) |
| See what it would cost without spending | Same, with **dry_run** ticked |
| Make an edition on a laptop | `uv run timeleaf fetch -o candidates.json` → `uv run timeleaf edit candidates.json` (needs `ANTHROPIC_API_KEY` or `ant auth login`) → `uv run timeleaf validate readers/<id>/editions/DATE.json --candidates candidates.json` → commit on a branch, open a PR |
| Re-draft an edition | Delete the PR branch (`edition/<id>-DATE`), run the workflow again (or locally `timeleaf edit … --force`) |
| Fix a typo in a published edition | PR that edits `readers/<id>/editions/DATE.json`; merge |
| Change friends, publications, roundups or signals | Edit `readers/<id>/sources.json` in a PR |
| Add a newsletter the reader does not subscribe to | Add `{"name", "url"}` to `publications` in `sources.json`; add the name to `roundups` if it is a round-up |
| Pass on the reader's feedback | Add it at the top of `readers/<id>/notes.md`, dated, in their words. The editor reads it every week |
| Change who the reader is or what they want | Edit `readers/<id>/profile.md` |
| Change a paper's name, sections or cost cap | Edit `readers/<id>/reader.json` |
| Set or change a reader's city | Edit `place` in `readers/<id>/reader.json` (name, latitude, longitude, IANA time zone); see *Weather and the sun* |
| Add the weather to an edition that has none | `uv run timeleaf weather [--reader <id>] [readers/<id>/editions/DATE.json]`, then commit the edition file |
| Change the editor's instructions for everyone | Edit `src/timeleaf/edit/prompt.md` in a PR; see *Changing the prompt* |
| Hide the site from search engines | Set `"indexable": false` in `config/site.json` |
| Turn on the feedback form | Create a Formspree form, set `"feedback_form_action": "https://formspree.io/f/<id>"` in `config/site.json` |

## Readers

```bash
uv run timeleaf reader list                 # who has a paper
uv run timeleaf reader check [<id>]         # is the folder complete and valid? (CI runs this for everyone)
uv run timeleaf reader add <id> --paper-name "..." [--email ...] [--substack <handle>]
uv run timeleaf reader remove <id>          # deletes readers/<id>/
```

**Adding a reader.** The new reader fills in the questionnaire in [onboarding.md](onboarding.md); the second half of that page says how to turn the answers into a folder. **Do not commit anyone's folder but the owner's while this repository is public** (docs/proposals/DECISIONS.md, review note 6): a reader's profile, sources and paper are private to them and the owner (PRINCIPLES value 12).

**What is public.** `timeleaf build` without `--reader` renders the primary reader's paper, and only that, at the site root; that is what `deploy.yml` publishes. `timeleaf build --reader <id> -o <dir>` renders another reader's paper for a local look. It is never deployed.

**Removing a reader.**
1. `uv run timeleaf reader remove <id>`, commit, merge. The folder, with every edition, is gone from the current files.
2. The old commits still contain it. To erase it from history as well: `git filter-repo --path readers/<id> --invert-paths`, force-push, and ask GitHub Support to drop cached views of the old commits. Delete the reader's `preview-<id>-*` workflow artifacts, and any older `candidates-<id>-*` ones (Actions → the run → Artifacts), or wait for them to expire (30 and 90 days). Also delete their `edition/<id>-*` branches and any `edition-failed` issue comments that name them. Edition pull requests (`refs/pull/N/head` and their descriptions) can only be removed by GitHub Support; for private papers, which publish without pull requests, there are none.
3. Once papers are behind a login: remove their address from the Cloudflare Access policy.
4. Tell them it is done.

## When something fails

**`edition-failed` issue opened.** It names the reader. Open the linked run.
- *Fetch failed / 0 requests ok*: Substack may be blocking GitHub's IP ranges. Check the canary. Run the fetch on a laptop and continue locally (table above).
- *Estimated cost is above the cap*: candidates are unusually large. Re-run with a shorter window, or locally with `--max-cost`. The cap is `max_cost_usd` in the reader's `reader.json`.
- *Editor failed validation after repair*: the log lists the rule broken (`provenance`, `friends`, `source-cap`, `sections`, `item-cap`, …). Re-run once; if it repeats, the prompt or the candidates need a look. `source-cap` repeating means the week's candidates lean on one newsletter: add publications to `sources.json`.
- *Refusal*: the model declined. Re-run; the server-side fallback should already have tried another model. If it repeats, find the candidate that triggers it.
- *`ANTHROPIC_API_KEY` missing / 401*: add or rotate the secret (below).
- *`reader check` failed* (in the first job): a reader's folder is incomplete or invalid; the log says what.

**The deploy fails at *Feed relay is deployed and answers only to its key*.** `RELAY NOT LOCKED …` names the rule that did not hold (for example "a feed without the key got HTTP 200"). Nothing was captured or uploaded after it. If the relay answers when it should not: delete it (Cloudflare → **Workers & Pages → timeleaf-feeds → Settings → Delete project**), then look at `tools/feed-relay/_worker.js`. To run without a relay meanwhile: `gh secret delete FEED_RELAY_KEY -R r-is-coding/timeleaf`; Substack pieces then link out. If it only says `ConnectError` on a first run, the new address was not up yet: run the workflow again.

**`canary-failed` issue opened.** An endpoint changed shape or blocks us. Run `uv run timeleaf canary` locally to see which: it checks the Substack profile, posts, post-by-id and activity endpoints, one publication archive, and LessWrong. Update `src/timeleaf/fetch/substack.py` and the fixtures in `tests/fixtures/`.

**Scheduled runs stopped.** GitHub disables cron workflows in public repos after 60 days without commits. Actions → *Weekly edition* → *Enable workflow*.

**Site down or certificate error.** Settings → Pages: custom domain must be `timeleaf.ee`, *Enforce HTTPS* on. Check DNS records against docs/PLAN.md §4.1.

## Secrets

| Secret | Where | Used by |
|---|---|---|
| `ANTHROPIC_API_KEY` | Settings → Environments → `edition` | weekly-edition.yml |
| `EDITION_BOT_TOKEN` (optional) | Settings → Environments → `edition` | weekly-edition.yml, to open PRs that trigger CI |

| `CLOUDFLARE_ACCOUNT_ID` | Settings → Secrets → Actions (repository) | deploy-cloudflare.yml |
| `CLOUDFLARE_API_TOKEN` | same | deploy-cloudflare.yml. Permissions: see *Switch-over*, step A2 |
| `READER_EMAILS` | same | deploy-cloudflare.yml: the addresses allowed to log in, comma-separated. Never printed |
| `FEED_RELAY_KEY` (optional) | same | deploy-cloudflare.yml: the key of the feed relay ([ADR 0007](adr/0007-substack-feeds-through-a-relay.md)). Any random text of 32 characters or more. Without it no relay is deployed |

Rotate: create the new key, update the secret, run the workflow with *dry_run*, then revoke the old key. Never paste keys into issues, PRs or chat. For the Cloudflare token: create a new token with the same permissions, `gh secret set CLOUDFLARE_API_TOKEN`, run *Deploy (Cloudflare, private)*, then delete the old token in Cloudflare.

For the relay key: `python -c "import secrets; print(secrets.token_urlsafe(48))" | gh secret set FEED_RELAY_KEY -R r-is-coding/timeleaf`, then run *Deploy (Cloudflare, private)*. Nothing else holds the key: the relay is rebuilt with the new key's hash on that run, and the old key stops working.

**Let someone in, or take them out.** Change `READER_EMAILS` (`gh secret set READER_EMAILS -R r-is-coding/timeleaf`, all addresses, comma-separated) and run *Deploy (Cloudflare, private)*. The one Access policy is rewritten to exactly that list, and because the list changed, every open session is ended: everyone logs in again, and someone taken out is out at once. If the run fails saying sessions could not be ended, do it by hand: Zero Trust → Access → Applications → each *Timeleaf (…)* application → *Revoke existing tokens*.

`EDITION_BOT_TOKEN`: a fine-grained personal access token limited to this repository with *Contents: read and write* and *Pull requests: read and write* (or a GitHub App with the same permissions). Without it, PRs are still opened, but CI does not run on them automatically; close and reopen the PR to trigger it.

## Changing the prompt

`src/timeleaf/edit/prompt.md` is the same for every reader: the values in [PRINCIPLES.md](PRINCIPLES.md) as instructions, with slots for one reader's profile, notes and sections. Nothing about a particular reader belongs in it (a test checks). What one reader wants goes in their `profile.md` or `notes.md`.

1. Get candidates for three past weeks. While the repository is public the workflow does not keep them (they hold other people's posts, and public artifacts are downloadable), so run `uv run timeleaf fetch --days 7 -o candidates.json` locally for recent weeks; once the repository is private, the `candidates-*` artifacts come back.
2. On a branch, for each: `uv run timeleaf edit candidates.json --date <that date> -o /tmp/new-<date>.json`.
3. Compare with the published edition for that week: validator warnings, item mix, voice. Write down what changed in the PR.
4. Merge only if it is better on at least two of three and worse on none.

## Reading room

Every piece of an edition, with its pictures, readable inside the paper (PRINCIPLES value 6, [ADR 0005](adr/0005-private-reading-room.md)). It is **private**: captured texts are other people's work and must never be on a public site, in a public repository, in a public workflow artifact or in a log.

```bash
uv run timeleaf capture [--reader <id>] [readers/<id>/editions/DATE.json]   # default: the latest edition
uv run timeleaf build --private [--reader <id>]     # writes _private/ (paper + /read/<date>/<n>/ pages)
uv run timeleaf serve -d _private                   # look at it locally
```

- **Where it lives.** `readers/<id>/library/<edition-date>/<n>.json` (n = the item's number in the edition) and `<n>-<k>.webp` pictures. The folder is **git-ignored** while this repository is public (DECISIONS.md, note 6). Do not force-add it.
- **What capture does.** Substack posts (any domain) from the publication's feed, `/feed`, and if the post is not in it, from `/api/v1/posts/<slug>`; LessWrong posts (GraphQL); anything else with `trafilatura`. HTML is sanitised with an allow-list; embeds become an "Embedded post: <url>" line; pictures become WebP ≤ 1200 px without metadata (at most 30 per item, 10 MB per file). Paid posts keep only the free part. Items already captured are kept; `--force` captures them again (a good capture is kept if the new attempt fails); `--max-images N` changes the cap. It prints item numbers and counts only.
- **Substack and GitHub.** Substack refuses GitHub's runners for everything under `substack.com` (not for Substacks on their own domains). In the deploy, the step *Fetch Substack feeds through the relay* downloads those feeds with curl through Timeleaf's relay on Cloudflare, project `timeleaf-feeds`, and capture reads the files ([ADR 0007](adr/0007-substack-feeds-through-a-relay.md)); the log says `Feeds fetched through the relay: N, not fetched: M`. On a laptop capture asks Substack directly and needs none of this. The log line `item N: ok via substack-rss` shows a piece came from a feed. A feed holds the newest twenty or so posts, so an old piece can only come from the API, which GitHub cannot reach: it links out.
- **When an item fails.** Its page shows the paper's own summary and a link to the original, and the edition links straight to the original. The reason is in `<n>.json` (`"status": "failed"`). Run `capture` again later to retry only the failures.
- **The public build is unaffected.** `timeleaf build` without `--private` never reads the library; a test checks that its output is identical with and without one. The private build is `noindex`.
- **In the weekly workflow** `capture` runs in its own job (`capture`, after the edition job) with read-only permissions and no git credentials, with `continue-on-error`, only to prove it works. Nothing is uploaded, committed or deployed there.
- **Where it is published.** Only by `deploy-cloudflare.yml`, to Cloudflare Pages behind a login (*Switch-over* below, [ADR 0006](adr/0006-cloudflare-pages-behind-access.md)). That workflow captures on its own runner, builds `_private/` and uploads it; it never commits, caches or uploads a workflow artifact, and tests hold it to that. The library is committed only after the repository is private (step D3).
- **A writer asks to be left out.** Delete their `<n>.json` and `<n>-*.webp` from the library and rebuild; the edition then links to the original. On Cloudflare the piece is also in every earlier deployment, each still readable (behind the login) at its own address: after the new deploy, run `uv run python scripts/cloudflare.py prune-deployments --project timeleaf --keep 1` (shell set up as in *Switch-over*).

## Switch-over to private hosting (Cloudflare)

Moves the paper from public GitHub Pages to Cloudflare Pages behind Cloudflare Access (a code by email). Decision: [proposal 0005](proposals/0005-private-hosting.md), [ADR 0006](adr/0006-cloudflare-pages-behind-access.md). Do the stages in order; each step has a **check** and an **undo**. The public site stays up until stage C, step 3.

`scripts/cloudflare.py` does the Cloudflare work. In the workflow it gets its settings from the secrets. To run it by hand (stage C), give the same three values to one shell, without putting them in its history:

```bash
read -r  CLOUDFLARE_ACCOUNT_ID && export CLOUDFLARE_ACCOUNT_ID
read -rs CLOUDFLARE_API_TOKEN  && export CLOUDFLARE_API_TOKEN
read -r  READER_EMAILS         && export READER_EMAILS
```

### A. Cloudflare account and secrets (owner, about ten minutes)

1. **Account ID.** dash.cloudflare.com → the account's overview page → copy **Account ID**.
2. **API token.** Profile icon → **My Profile → API Tokens → Create Token → Create Custom Token**, named `timeleaf-deploy`, with exactly these three permissions, all under **Account**:
   - **Cloudflare Pages** · Edit
   - **Access: Apps and Policies** · Edit
   - **Access: Organizations, Identity Providers, and Groups** · Edit (to turn on login by one-time PIN, which a new Zero Trust organisation does not have)

   No DNS permission: DNS is changed by hand in stage C. Keep the token in your password manager; stage C needs it again.
3. **Zero Trust.** Left menu → **Zero Trust** → pick a team name → **Free** plan.
4. **Secrets.** Each command asks for the value, so nothing lands in the shell history or in chat:
   ```bash
   gh secret set CLOUDFLARE_ACCOUNT_ID -R r-is-coding/timeleaf
   gh secret set CLOUDFLARE_API_TOKEN -R r-is-coding/timeleaf
   gh secret set READER_EMAILS -R r-is-coding/timeleaf     # login addresses, comma-separated
   ```
   - **Check:** `gh secret list -R r-is-coding/timeleaf` lists all three.
   - **Undo:** `gh secret delete <NAME> -R r-is-coding/timeleaf`. With any one missing, the workflow does nothing.
   - From the moment all three exist, every push to `main` deploys the private paper.

### B. First deploy, on the `pages.dev` address

1. Run it:
   ```bash
   gh workflow run deploy-cloudflare.yml --ref main -R r-is-coding/timeleaf
   gh run watch -R r-is-coding/timeleaf "$(gh run list -R r-is-coding/timeleaf --workflow deploy-cloudflare.yml --limit 1 --json databaseId --jq '.[0].databaseId')"
   ```
   - **Check:** the run is green. *Pages project exists* prints the paper's address (normally `timeleaf.pages.dev`; if that name was taken, Cloudflare gives another, and that one is used everywhere below). Both *Check the lock from outside* steps print `locked: …`; the second lists the new deployment's own address (`<id>.timeleaf.pages.dev`).
   - **Check, from anywhere:** `curl -sI https://timeleaf.pages.dev/read/2026-11-27/1/ | grep -i '^location'` shows a `cloudflareaccess.com` address, not a page.
   - **If *Check the lock … before uploading* fails:** no article was uploaded (on the first run only an empty page, which the check deletes again if it is not behind the login). If it said `HTTP 200 … served without a login`, stop and look at Zero Trust → Access → Applications. It asks the project's address, the newest deployment's own address (for the rule that covers every deployment) and every attached domain.
2. **Owner, on a phone:** open the address, type your email, enter the code, read one article with its pictures.
   - **Check:** an address that is not in `READER_EMAILS` gets no code.
- **Undo for stage B:** delete the three secrets (stops further deploys). To take down what was uploaded: Cloudflare → **Workers & Pages → timeleaf → Settings → Delete project**. The Access applications can stay (they guard nothing then) or be deleted under Zero Trust → Access → Applications.

### C. Point timeleaf.ee at Cloudflare Pages

Needs: stage B done, and the zone on Cloudflare (`dig +short NS timeleaf.ee` answers `….ns.cloudflare.com`; if not, move DNS first, DECISIONS Q9). Use the shell from the top of this section. The login rule goes on **before** DNS changes, so the domain never serves the paper without it.

Do steps 1 to 4 in one sitting. From step 1 on, the deploy workflow guards and checks the attached domains by itself, and until DNS points at Cloudflare (step 3) its check before uploading fails on them, so nothing is deployed in between.

1. **Attach the domains to the project.** (Cloudflare refuses a domain that already has an Access rule, so this comes first.)
   ```bash
   uv run python scripts/cloudflare.py attach-domain --project timeleaf --domain timeleaf.ee
   uv run python scripts/cloudflare.py attach-domain --project timeleaf --domain www.timeleaf.ee
   ```
   - **Check:** each prints `attached`; run again and it prints `already attached, status pending`.
   - **Undo:** the same two commands with `detach-domain`.
2. **Require the login on them.**
   ```bash
   uv run python scripts/cloudflare.py ensure-access --project timeleaf
   ```
   It reads the attached domains from the project; no `--domain` is needed.
   - **Check:** `application timeleaf.ee: created` and the same for `www`. Run again: everything `unchanged`.
   - If today's DNS records are proxied (orange cloud), the public site asks for the login from this moment. Go straight on to step 3.
   - **Undo:** Zero Trust → Access → Applications → delete *Timeleaf (timeleaf.ee)* and *Timeleaf (www.timeleaf.ee)*. **Never after step 3, unless the domains are detached first** (step 1's undo): a domain that points at the project without its application serves the paper to anyone. While a domain is attached, the next deploy puts its application back.
3. **DNS.** Cloudflare dashboard → timeleaf.ee → **DNS → Records**:
   - Delete the four `A` records for `@` (185.199.108.153, 185.199.109.153, 185.199.110.153, 185.199.111.153), the four `AAAA` records for `@` (2606:50c0:8000::153, 2606:50c0:8001::153, 2606:50c0:8002::153, 2606:50c0:8003::153) and the `CNAME` `www` → `r-is-coding.github.io`.
   - Make sure these two exist (Cloudflare may have added them in step 1; if not, add them): `CNAME` `@` → `timeleaf.pages.dev`, **Proxied**; `CNAME` `www` → `timeleaf.pages.dev`, **Proxied**.
   - Leave the `MX` and `TXT` records alone.
   - `CAA`: run `dig CAA timeleaf.ee`. If it lists any record, Pages can only get its certificate when the authorities Cloudflare uses are all allowed: `letsencrypt.org`, `pki.goog; cansignhttpexchanges=yes` and `ssl.com`, each as both `issue` and `issuewild` ([Cloudflare, Debugging Pages, CAA records](https://developers.cloudflare.com/pages/configuration/debugging-pages/)). Today's single `0 issue "letsencrypt.org"` is not enough. Either delete it, or add the missing five records.
   - **Check:** `dig +short timeleaf.ee` no longer shows `185.199.…`. Within 15 minutes, step 1's `attach-domain` commands print `already attached, status active`.
   - **Undo:** delete the two `CNAME` records and put back the four `A`, four `AAAA` and the `www` `CNAME` above. The public site is back within minutes.
4. **Check the lock from outside.**
   ```bash
   uv run python scripts/cloudflare.py verify --host timeleaf.ee --host www.timeleaf.ee --host timeleaf.pages.dev --attempts 30 --wait 10
   ```
   - **Check:** exit code 0 and `locked: …`.
   - **If it prints `served without a login`:** undo step 3 at once, then find out why.
   - **If a domain is still not `active` after 15 minutes:** undo step 3. Do not delete its Access application to help the check along while DNS points at the private paper. (`ensure-access` leaves `/.well-known/acme-challenge/*` open on the custom domains for exactly this check; it is the one part that could not be tried in advance.)
5. **Run the workflow once more.** There is nothing to tell it: it guards and checks whatever is attached.
   ```bash
   gh workflow run deploy-cloudflare.yml --ref main -R r-is-coding/timeleaf
   ```
   - **Check:** the run is green, and both *Check the lock from outside* steps list `timeleaf.ee` and `www.timeleaf.ee` as locked.
6. **Owner, on a phone:** https://timeleaf.ee asks for the login, then shows the paper. Send a test email to the domain if it receives mail.

### D. Close the old door

Only after stage C has held for a day. Each step is its own pull request or command.

1. **Turn off GitHub Pages.** A PR that deletes `.github/workflows/deploy.yml` (and the test `test_the_existing_public_deploy_is_untouched`); after merging: `gh api -X DELETE repos/r-is-coding/timeleaf/pages`.
   - **Check:** `gh api repos/r-is-coding/timeleaf/pages` answers 404.
   - **Undo:** revert the PR; Settings → Pages → Source: GitHub Actions, custom domain `timeleaf.ee`.
2. **Make the repository private.**
   ```bash
   gh repo edit r-is-coding/timeleaf --visibility private --accept-visibility-change-consequences
   ```
   - **Check:** `gh repo view r-is-coding/timeleaf --json visibility --jq .visibility` prints `PRIVATE`. Run *Weekly edition* with **dry_run** to see Actions still work.
   - **Undo:** the same command with `--visibility public`, but only before step 3: never once captured articles are in the history.
3. **Commit the library.** A PR that removes the `**/library/` line (and its comment) from `.gitignore`, gives the weekly workflow's capture job `contents: write` and a commit of `readers/<id>/library/`, and drops the capture step from `deploy-cloudflare.yml`, which then builds from the committed library.
   - **Check:** `git check-ignore -q readers/richard/library/x; echo $?` prints `1`; after the next weekly run, `git ls-files readers/richard/library | head` lists files.
   - **Undo:** revert the PR. Files already committed stay in history, which is why step 2 comes first.
4. **Publish *The Loop* automatically.** A PR that sets `"review": "auto"` in `readers/richard/reader.json` and lets `timeleaf reader check` accept it now that the primary paper is not public.
   - **Check:** `uv run timeleaf reader check` passes; the next weekly run commits the edition to `main` and *Deploy (Cloudflare, private)* publishes it.
   - **Undo:** set it back to `"pr"`.
5. **Keep the candidates again.** A PR that restores the 90-day `candidates-<id>-<run>` artifact in `weekly-edition.yml` (the comment there marks the place).
   - **Check:** the next run lists the artifact. **Undo:** revert.

### E. Rollback, by stage

| You are at | To go back |
|---|---|
| A | Delete the three secrets. Nothing else exists yet. |
| B | Delete the secrets; delete the Pages project (below). The public site was never touched. |
| C, steps 1–2 | `detach-domain` for both domains **first**, then delete the two domain applications. |
| C, steps 3–6 | Put the GitHub DNS records back (step 3's undo), then as for steps 1–2, in that order. The public site is back within minutes. |
| D1 | Revert the PR and turn Pages back on, then as for C. |
| D2 | Make the repository public again, then as for D1. |
| D3 and later | No way back to a public repository: its history holds other people's articles. Going public again means a new repository without the library. |

**Deleting the Pages project.** In this order, with the shell from the top of this section:

1. Detach the custom domains (`detach-domain` for each; if DNS points at the project, undo C3 first). A project with domains attached keeps serving them.
2. Delete the deployments: `uv run python scripts/cloudflare.py prune-deployments --project timeleaf --keep 0`. Cloudflare may refuse to delete a project with more than 100 deployments ([known issues](https://developers.cloudflare.com/pages/platform/known-issues/)); the workflow keeps the newest 10, so this is quick. If the live deployment is refused, the command says so and step 3 removes it.
3. Cloudflare → **Workers & Pages → timeleaf → Settings → Delete project**.

**An address answered without a login** (*Check the lock from outside, after uploading* failed, or `verify` printed `served without a login`): take the paper down first, ask why second. The workflow has already tried to delete the new deployment and says in its log whether it could. Whatever it says: if timeleaf.ee points at the project, undo C3; then delete the Pages project as above; then delete `CLOUDFLARE_API_TOKEN` (`gh secret delete`) so nothing is uploaded again until the cause is known.

## Weather and the sun

The paper takes its colour from the sky over the reader's city at the moment a page is opened, and its day or night edition from the sun ([DESIGN.md](DESIGN.md), *The sky*). The week's weather is still stored with each edition; only the sunset of the edition's day is shown from it. The city is `place` in the reader's `reader.json`.

```bash
uv run timeleaf weather [--reader <id>] [readers/<id>/editions/DATE.json]   # default: the latest edition
```

- **What it does.** One request to Open-Meteo's forecast API for the edition's day and the seven before it, in the place's time zone. Each day becomes one of four states (clear, cloudy, rain, snow) and is stored in the edition file under `weather`, with temperatures, precipitation, sunshine hours, sunrise and sunset. `timeleaf edit` does the same for every new edition of a reader who has a `place`.
- **It never blocks an edition.** If the request fails for any reason, the command says so, exits 0 and leaves the file alone; `edit` writes the edition without weather. Such an edition has no sunset line. Run `timeleaf weather` later to add it; it reaches about 90 days back.
- **The build needs no network.** The sunset line comes from the edition file; the colour is worked out in the reader's browser.
- **The weather now** (private paper only): `/sky.json`, the private site's one function (`build/sky_worker.js`, written into `_private/_worker.js` with the reader's place). To check it, log in and open `https://timeleaf.pages.dev/sky.json`: it shows place, cloud, kind, words and temperature, or `{"error": "no weather"}` (HTTP 503) when Open-Meteo did not answer; the paper then keeps the clear-sky colour and shows no weather line.
- **Credit.** The data is CC BY 4.0: the colophon links "Weather data by Open-Meteo.com". Keep that link wherever the weather is shown.
- **Day, night and colour.** `static/sun.js`, the site's only script, sets the day or night edition and the paper's colour from the sun's position over `place` (rounded to two decimals in the page). A reader without a `place` gets no script, and their pages follow the device's light or dark setting. If you change the script, `tests/test_sky.py` checks its maths, its colours and their contrast with `node` (the tests are skipped where `node` is missing).

## Changing what an edition "cannot see"

The paragraph is written by code. Sources Timeleaf knows about are in the registry in `src/timeleaf/blind.py`: when one becomes readable (X, the EA Forum), change its entry there. Things only one reader would miss go in `blind_spots` in their `reader.json`. Published editions keep the paragraph they were published with.

## Changing templates or styles

Run `UPDATE_GOLDEN=1 uv run pytest` and review the diff of `tests/golden/` in the PR: it shows exactly what readers will see change. `edition-2026-11-27.html` is the public paper; `read-2026-11-27-1.html` is a reading-room page built from an invented capture. Reading-room styles live in `static/read.css`, which only the private build ships, so changing them never changes the public pages. Pages may not carry inline styles or inline scripts (the Content-Security-Policy is `style-src 'self'; script-src 'self'`): the skyline's SVG takes its colours from classes in `style.css`. Changing a colour token means re-checking `test_every_tint_and_the_night_edition_meet_wcag` and the tables in [DESIGN.md](DESIGN.md).

## Changing the data model

Edit `src/timeleaf/models.py`, run `uv run timeleaf schema`, commit `docs/schemas/`. A breaking change bumps `schema_version` and needs a migration of the files in `readers/*/`.
