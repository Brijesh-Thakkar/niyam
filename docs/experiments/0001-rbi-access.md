# 0001: Can our fetcher open RBI's pages?

**Status:** not run yet. **Requirements:** COR-01, COR-02, COR-04, LAW-04.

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

**Not run yet.**

| Place | Date | Pages that look real | robots.txt | Notes |
|---|---|---|---|---|
| Builder's computer | not run yet | | | |
| GitHub's runner | not run yet | | | |

## Decision

Not made yet.
