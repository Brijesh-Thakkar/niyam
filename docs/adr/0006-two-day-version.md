# 0006: A small version first, v0.1

**Status:** accepted, 24 December 2026. **Requirements:** the order of the phases in PRD 16.

## Context

The PRD plans about 16 weeks. Before that, the builder wants a small version that works from end to end, to learn early where the difficulties are.

## Decision

Build **v0.1** first.

| In v0.1 | Later |
|---|---|
| 8 Directions: Know Your Customer and Managing Risks in Outsourcing, each for Commercial Banks, Small Finance Banks, Urban Co-operative Banks and Non-Banking Financial Companies | The other topics |
| Filters for the type of institution and the date | Change alerts |
| Search, answers with quotes, the verifier, and refusals | The small model |
| A public Ask page | The list of withdrawn circulars |
| About 40 questions, checked by the builder | The evaluation with 300 questions and a second labeller |

**No accuracy is claimed until that evaluation is done.** The 40 questions find mistakes. One person checked them, and they are too few to measure anything.

**Nothing in the ten non-negotiables changes.** So the 40 questions and the code that scores them come before the answering pipeline (number 7), and a person approves the corpus before it is public (number 5).

## The 40 questions never score a Claude model

Recorded on 24 December 2026. `claude-opus-5-6` suggested the 40 questions, and the builder approves them. That model is L2 in the PRD, one of the models to be tested, and EVL-02 doesn't allow a tested model to suggest questions. So:

- The 40 questions never score a Claude model: not L1, not L2, and not a system that uses one.
- They may choose the embedding model, find mistakes in search, and check answers from the other models.
- The full evaluation needs new questions, which no tested model has suggested.

## Search in v0.1

Recorded on 24 December 2026, before any search was measured.

- **The rule for choosing the embedding model (RET-03).** `make eval-search` counts, for `bge-m3` and `qwen3-embedding-0.6b`, the approved development questions whose right paragraph is among the first 8 of R4. The model with the most wins. If they are equal, `bge-m3` wins. We choose once, and nothing else in the results can change the choice.
- **The BM25 index is built in memory from the pieces of the release, when search starts.** The PRD plans an index file in the release. For about 3,000 pieces the index takes a moment to build, and the same pieces always give the same index. So the hashes of the pieces cover it, and there is no file that could differ from them.
- **Vector search compares the question with every allowed piece.** There is no approximate index. It would save little at this size, and with a filter it can miss pieces.
- **One filter runs before every path (RET-05).** It returns the parts in force, and each path refuses to run without that result.
- **If Workers AI fails, search fails.** It never returns the result of BM25 alone, because nobody would see that it is worse.
- **A piece stays under 350 tokens by our own count.** The reranker's tokenizer can't be downloaded here, so `niyam_retrieval.tokens` counts too many on purpose: a token for every 3 letters, and one for every digit, sign and capital of an abbreviation. A build fails if a piece is over the limit. The reranker cuts at 512, so about 160 tokens are left for the question and for mistakes in the count.
- **A piece belongs to one version of one paragraph.** A part with other dates than the paragraph around it gets its own pieces.
- **The baselines without filters exist only in `packages/evals`.** The API doesn't depend on that package.

## Answers in v0.1

Recorded on 24 December 2026, before any answer was written or measured.

- **A floor instead of a regression (PRD 7.4).** The PRD fits a logistic regression on the development questions, and chooses its threshold on the validation questions. We have 12 development questions and no validation set, so a fit would mean nothing. Two simple signals decide instead: a floor on the best score of the reranker, and what the writer itself says is missing.
- **The rule for the floor, fixed now:** the highest value that refuses no answerable development question. A question is refused if its best score is *below* the floor, so the floor is the lowest best score among those questions. `make eval-answers SPLIT=development` works it out and saves it in `config/answers-v0.1.json`. After the first test run it can't change any more.
- **The writer** is `@cf/google/gemma-4-26b-a4b-it`. **The support check** is `@cf/openai/gpt-oss-20b`, from another family (ANS-11). Neither is a Claude model, so the 40 questions may score them.
- **The writer gives its reason to refuse inside `missing`**, as a code word at its start: `not_covered`, `case_facts` or `legal_advice`. So the answer format stays the one of PRD 7.5. The page shows our own sentence for that reason, never the writer's words.
- **One question gets at most two drafts.** The second is asked for if the first isn't valid JSON, or if a claim fails the verifier.
- **The verifier also reads the words around a quote** in the stored paragraph: its whole sentence, and the words that introduce a list, such as "A bank shall:". Otherwise a quote could stop just before "not", and an item of a list would have no duty at all.
- **A claim without a duty word is allowed**, such as "The limit is 5 days". A claim with one needs the same strength in the rule.
- **Answers are saved by the API only (ANS-14)**, as [ADR 0007](0007-ask-page.md) describes. `make ask` saves none.

## Alternatives rejected

- **The phases in the PRD's order.** Nothing could answer a question for about 10 weeks.
- **A demo without the verifier or the filters.** Those are the point of the project.

## Consequences

- The PRD stays the source of truth. "Later" moves a requirement, and drops none.
- Any page or text about v0.1 must say how few Directions it covers.
- Code for v0.1 is kept, so it follows the same rules and checks as the rest.
