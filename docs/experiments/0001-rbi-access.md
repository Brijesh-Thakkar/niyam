# 0001: Can our fetcher open RBI's pages?

**Status:** run on 23 December 2026. **Requirements:** COR-01 to COR-04, LAW-04.

## Question

Can a plain, slow and honest program open the pages that Phase 1 needs, from the builder's computer and from GitHub's runners?

It decides how Phase 1 gets its pages. If a place is refused, use the manual path from there (COR-02). Never work around a block.

## Method

`make rbi-access` reads `robots.txt` on each of the two hosts, then asks for five pages once each, at least 10 seconds apart: the notifications feed, the list of Master Directions, one Direction, one page of previous versions and one amendment. The addresses are in `packages/corpus/src/niyam_corpus/access_check.py`.

1. **On the builder's computer:** `make rbi-access`.
2. **On GitHub:** start the `rbi-access` workflow by hand. The table is in the job's summary.

A page counts as real if its status is 200, its type is right, it isn't a known kind of block or error page, and it has enough visible words, including a few expected ones. The feed must be valid RSS with at least one item. The limits for words are guesses, made without opening the pages. So compare the number of words with what a browser shows, once. A page that fails with "too few words" may still be real.

The check keeps no page text.

## Result

**Both places opened all five pages.** There was one run from each.

| Place | Pages that look real | robots.txt, both hosts |
|---|---|---|
| Builder's laptop, in India | 5 of 5 | status 418 |
| GitHub's runner | 5 of 5 | status 418 |

Every page had status 200. The rest is the size in bytes, the visible words and the start of the SHA-256:

| Page | GitHub | Laptop | Same hash |
|---|---|---|---|
| Notifications feed | 232,160 · 31,124 · `85e0979b7c85` | 232,160 · 31,124 · `85e0979b7c85` | yes |
| List of Master Directions | 767,959 · 7,890 · `507642d622db` | 767,959 · 7,891 · `98608a634a1a` | **no** |
| One Master Direction | 459,890 · 23,262 · `14e472853baf` | 459,890 · 23,262 · `a59fa1a2c2d4` | **no** |
| Previous versions | 62,547 · 332 · `9c6db38fffa0` | 64,106 · 332 · `3e06b59ec9d0` | **no** |
| One amendment | 113,886 · 1,335 · `a7a58ed5da83` | 113,891 · 1,336 · `a42976f21b80` | **no** |

The answers took 2.2 to 3.6 seconds on GitHub and 0.2 to 4.0 on the laptop. The saved output holds no date or time. The date above is when it was saved, and the builder reports that the two runs were minutes apart.

### What this means

- **The hash of a raw page can't show whether a rule changed.** Four of the five pages had a different hash on the two fetches. One of them, the Master Direction, had the same size and the same number of words both times. Phase 1 must keep the raw hash as evidence of what was fetched (COR-03), and compare the **parsed text** to find changes.
- **Two pages differed by one visible word:** the list and the amendment. So even a count of visible words isn't stable.
- **No rules for robots could be read.** We keep the slow pace (COR-01), and asked about access in [the letter to RBI](../rbi-permission.md), sent on 24 December 2026. There is no reply yet. Status 418 is an unusual answer, and some sites use it to refuse programs. We don't know why RBI's site sends it.

### What it doesn't show

- The two fetches differ in both time and place, so this doesn't say which of them made the pages differ.
- "Looks real" rests on a few words and on limits that were guesses. Nobody has compared the word counts with a browser yet.
- One run from each place says nothing about next week, or about a run every day.

## Decision

**Phase 1 fetches automatically from GitHub. The manual path (COR-02) is the fallback.** Access can change at any time, so a refusal must end the run and be reported. It is never worked around.

## First tasks for Phase 1

1. **Find out why the hashes differ.** The cause hasn't been checked. Fetch one page twice from the same place, at the usual slow pace, and compare the two copies in private storage.
2. **Find the one visible word** that differs in the list and in the amendment, and make sure that the comparison of parsed text doesn't report it as a change of a rule.
