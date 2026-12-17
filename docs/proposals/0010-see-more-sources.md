# Proposal 0010 — See more: the EA Forum, any website, X, and PauseAI's channels

**Status:** Draft for review · 2026-12-17 · **Author:** Claude (Opus 5.5, in Claude Code)
**Related:** [PLAN-buzz.md](../PLAN-buzz.md) (X), [proposal 0006](0006-articles-via-rss.md) and ADR 0007 (feeds and the relay), `src/timeleaf/blind.py` (the colophon's blind spots)

## The brief, in the owner's words (2026-12-17)

> can u make it so that it sees these things? This edition cannot see X, the EA Forum, PauseAI's internal channels, or sites other than Substack and LessWrong.

Every edition ends with that sentence, written by `blind.py` from what the paper reads. This proposal takes the four blind spots one at a time, cheapest first. Each part can be accepted or refused on its own. As a part is built, its blind spot leaves the sentence (value 8: the sentence must stay true).

Note: since 2026-12-17 editions are drafted by hand in Claude Code instead of by the API editor. Nothing here depends on which editor is used: every part only adds candidates.

| Blind spot | Difficulty | Cost | Recommendation |
|---|---|---|---|
| The EA Forum | Small | None | Build now |
| Sites other than Substack and LessWrong | Small to medium | None | Build now, with a short list of feeds |
| X | Second-hand: medium. Direct: large | Second-hand: none. Direct: a paid API | Second-hand now (PLAN-buzz Stage 0); direct only after the owner sets a budget |
| PauseAI's internal channels | Medium, and mostly a policy question | None | Only after the paper is private, and only with PauseAI's permission |

---

## Part A — The EA Forum

**Evidence (2026-12-17, one probe from the owner's PC):** the Forum's RSS feed `https://forum.effectivealtruism.org/feed.xml?view=frontpage-rss&karmaThreshold=30` answered 200 with an RSS document. Its GraphQL endpoint answered 429. On 2026-11-27 automated requests met a bot check. The lesson from proposal 0006 applies: one probe proves nothing. Before building, probe the feed from about 10 GitHub runners and from Cloudflare, as was done for Substack.

**Plan:**
1. A new fetcher `fetch/eaforum.py` reads the frontpage RSS feed with a karma threshold, keeps posts in the window, and stores them in a new `eaforum` list in the candidates with title, author, date, link and excerpt. The Forum runs the same software as LessWrong, so the item shape matches.
2. If GitHub runners are blocked, fetch the feed with `curl` in a workflow step through the existing relay, exactly as PR #18 does for Substack.
3. `sources.json` gets `"eaforum": true`. `blind.py` marks the EA Forum as read when it is on.
4. The editor's instructions treat the EA Forum like LessWrong: karma counts as breadth (`"85 karma on the EA Forum"`).

Karma is not in the RSS feed. If the ranking needs it and GraphQL stays blocked, rank by order in the feed (the Forum's own frontpage ranking) and say so.

**Open question A1:** what karma threshold? Recommended 30, so a week brings in about 10 to 20 posts.

---

## Part B — Sites other than Substack and LessWrong

**Plan:** a general feed reader. `sources.json` gets a `feeds` list of `{"name", "url"}`, each an RSS or Atom feed. `fetch/feeds.py` reads them, keeps entries in the window, and adds them to `seeds` with `publication` set, so everything downstream (roundups, co-citation, the source cap, the reading room) works unchanged. Paywalled or short feeds give only an excerpt, which the paper already handles.

A starting list, for the owner to cut or extend (each needs its feed URL checked):
- Labs: the Anthropic, OpenAI and Google DeepMind blogs and research pages
- Research and policy: METR, Epoch AI, the AI Security Institute (UK), the Future of Life Institute
- News: Transformer and the AI Safety Newsletter are already read; possibly the Financial Times' AI coverage (paywalled) or Politico's tech policy coverage
- Movement: PauseAI's own public blog and newsletter, and PauseAI US

`blind.py`'s wording changes from "sites other than Substack and LessWrong" to "sites other than Substack, LessWrong, the EA Forum and the N feeds you follow". It stays honest: the web is still mostly unseen.

**Open question B1:** which feeds? The owner, or Fable, should cut the list above to about 10 to 15.

---

## Part C — X

The paper must not log in as the reader, use their cookies, or scrape behind a login (PLAN-buzz §4). That leaves two routes.

**C1, second-hand (recommended now): PLAN-buzz Stage 0.** The newsletters already read quote dozens of posts on X each week, with links to `x.com/<handle>/status/<id>` and the quoted text. Extract those with the quoting newsletter, the handle, the text and the section heading, and give them to the editor as `buzz.secondhand`. There is no cost and no new access. The colophon then says "X only as quoted in the newsletters you follow". It lags by a few days and is one curator's view, mostly Zvi's, so the editor must still credit the original poster, not the roundup (the reader's notes of 2026-11-27).

**C2, direct (later): PLAN-buzz Stage 1.** Read a list of about 80 to 150 accounts directly, through the official X API or an established third-party read API. Both cost money every month, and prices change often, so check current prices before choosing. This needs the answers to PLAN-buzz §8, starting with the weekly budget.

**Open question C3:** is second-hand enough for now? If not, what is the monthly budget for X data?

---

## Part D — PauseAI's internal channels

This one is mostly about permission, not code.

- **Where are they?** Discord, Slack, or something else. The owner should say which channels matter, for example announcements, policy or comms.
- **Access:** a read-only bot added by a PauseAI admin, reading only named channels. It must not use the owner's own account or token.
- **Privacy:** internal messages must never reach a public page. The public site and this public repository rule this out today (values 11 and 12). It can happen only after the paper is private: the Cloudflare copy behind Access, with the repository private as well (runbook stage D), because candidates and editions are committed.
- **Who agrees:** PauseAI, not only the owner. Colleagues post in those channels expecting an internal audience. Even a private paper with one reader is a new use of their words, so the people who run those channels should agree first, and the channel should be told.
- **What the paper does with it:** summaries of announcements and discussions with links back to the messages, never quotes of individuals without need. A new section, "Inside PauseAI", or items in "For the movement".

**Recommendation:** do not build Part D until (1) the paper and repository are private and (2) a PauseAI admin has agreed in writing to a read-only bot on named channels. Until then the blind spot stays in the colophon, which is the honest answer.

**Open questions D1–D3:**
- **D1** Which platform, and which channels?
- **D2** Who at PauseAI would approve a read-only bot?
- **D3** Does private-only for this part change the plan to stay public?

---

## Order of work, if accepted

1. Part A: probe on runners and Cloudflare, then the fetcher, the candidates field, `blind.py` and the tests.
2. Part B: the feed reader and the agreed feed list.
3. Part C1: second-hand X from roundups.
4. Part D: only after the conditions above.
5. Part C2: only with a budget.

## Acceptance

- After A and B, the colophon reads truthfully, for example: "This edition cannot see X, PauseAI's internal channels, or sites other than Substack, LessWrong, the EA Forum and 12 feeds."
- Each new source has a fixture test with no network, a count in the fetch summary line (`eaforum N`, `feeds N`), and failures listed in the colophon like any other request.
- A test run of a full week, made on the owner's PC, brings in candidates from every new source, and the source cap and the URL check still hold.
