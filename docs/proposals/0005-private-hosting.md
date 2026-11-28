# Proposal 0005 — Private hosting: the paper behind a login

**Status:** Accepted 2026-11-29, see [DECISIONS.md](DECISIONS.md) (first step keeps *The Loop* at the site root)
**Carries out:** proposal 0002 phase 2 and [DECISIONS](DECISIONS.md) notes 1 and 6 · **Needs:** the reading room (merged, PR #6)

## Why now

The reading room is built, but other people's full articles can only go live once the site is private. Until then, readers still leave Timeleaf to read. This is the last step before "everything is read inside the site" is true on your phone.

## What changes

| | Today | After |
|---|---|---|
| Host | GitHub Pages, public | Cloudflare Pages, behind Cloudflare Access (login by a code emailed to you) |
| Address | timeleaf.ee | timeleaf.ee/richard/ (each reader gets their own path; the root lists the papers you may open) |
| Articles | Link out | Read inside, with pictures |
| Repository | Public | Private |
| Captured articles | Not stored | Committed to the private repository under `readers/<id>/library/` (about 8 MB per edition) |
| Publishing | You approve a pull request | Automatic after the checks (your Q8 answer), since nothing is public any more |

**One difference from proposal 0002:** there is no public landing page in this first step. The whole domain is behind the login, which is the simplest setup to get right. A public "what is Timeleaf" page can be added later.

## Order of work (the site stays up throughout)

1. **Owner:** three things in Cloudflare (below). About ten minutes.
2. **Code (one PR):** a deploy job that builds the private site and uploads it to a Cloudflare Pages project. (Per-reader paths and a root page listing papers come when the friend is onboarded; in this first step *The Loop* stays at the root.)
3. **Lock it before it holds anything:** Access rules on **both** the project's own `pages.dev` address and its preview addresses. Every Pages project gets a public `pages.dev` address, and without a rule there the private paper would be readable by anyone who guessed it. An automated check then confirms that both addresses answer with the login page, not content.
4. **Try it:** you log in on your phone at the `pages.dev` address and read an article.
5. **Switch over:** point timeleaf.ee at Cloudflare Pages, add its Access rule, and check again.
6. **Close the old door:** turn off GitHub Pages, make the repository private, start committing the library, set *The Loop* to publish automatically, and re-enable the candidates archive.

**Undo:** until step 6, switching back is one DNS change to GitHub's addresses. After step 6 it also means making the repository public again, which should not be done once captured articles are in its history.

## What the owner does in Cloudflare

Menu names may differ slightly; say if something doesn't match.

1. **Account ID.** dash.cloudflare.com → click **timeleaf.ee** → on the Overview page, right-hand column, copy **Account ID**.
2. **API token.** Profile icon (top right) → **My Profile → API Tokens → Create Token → Create Custom Token**. Name it `timeleaf-deploy`. Exactly these three permissions, checked against Cloudflare's API reference on 2026-11-29 (the reference says "Write" where the dashboard says "Edit"):
   - Account · **Cloudflare Pages** · Edit: create the Pages project, upload the site, attach the domain
   - Account · **Access: Apps and Policies** · Edit: the login rule on every address of the site
   - Account · **Access: Organizations, Identity Providers, and Groups** · Edit: turn on login by a one-time code, which a new Zero Trust organisation does not have

   No DNS permission. An earlier draft of this page asked for Zone · DNS · Edit, but no code changes DNS: the records are changed once, by hand, at the switch-over (runbook, *Switch-over*, step C3).

   Create it and copy the token; it is shown once. Keep it in your password manager: the switch-over needs it again.
3. **Turn on Zero Trust.** Left menu → **Zero Trust**. Pick any team name, choose the **Free** plan. Cloudflare may ask for a payment card even though the plan costs nothing.
4. **Give three values to the repository**, from this Claude Code session, so they never appear in chat. Each command asks for the value:
   ```
   ! gh secret set CLOUDFLARE_ACCOUNT_ID -R r-is-coding/timeleaf
   ! gh secret set CLOUDFLARE_API_TOKEN -R r-is-coding/timeleaf
   ! gh secret set READER_EMAILS -R r-is-coding/timeleaf
   ```
   `READER_EMAILS` is the address you will log in with (several, separated by commas, once there are more readers). It is a secret and not a file because the repository is still public. It becomes the Access rule and is never printed. It goes into `readers/richard/reader.json` only after the repository is private.

Once all three exist, the next push to `main` (or a manual run of *Deploy (Cloudflare, private)*) puts the paper on its `pages.dev` address, behind the login. Everything after that is in [the runbook](../runbook.md), *Switch-over to private hosting*.

## Costs and limits

- Cloudflare Pages and Access: free at this size (Access is free for up to 50 users).
- GitHub Actions on a private repository: 2,000 free minutes a month; the weekly run uses a few.
- Repository growth: about 8 MB per edition per reader, roughly 400 MB a year. If that becomes awkward, the library moves to Cloudflare R2 storage.

## Acceptance

- timeleaf.ee and the `pages.dev` addresses all show a login page to anyone not signed in.
- Signed in on a phone, the owner reads a full article with its pictures without leaving timeleaf.ee.
- A weekly run publishes an edition with no pull request and no manual step.
- The repository is private, and email to the domain still works.

## Questions for the owner

- **Q16.** Go ahead with this order?
- **Q17.** Fine to have no public page at all for now?
