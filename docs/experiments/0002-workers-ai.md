# 0002: Do the Workers AI calls work?

**Status:** not run yet. **Requirements:** PRD 7.5, 9.2 and 15.2, SEC-21.

## Question

Do the calls for embedding, reranking and answering work on Cloudflare's free plan? Do the three candidate answer models follow the JSON format of PRD 7.5?

## Method

`make try-workers-ai` makes one call for each case, with a short invented rule about a made-up library. No RBI text is sent. **One call for each case shows whether a call works. It is not a benchmark.** RET-03 and the choice of the public model need the development questions, in later phases.

| Step | Models | What is checked, in code |
|---|---|---|
| Embedding | `bge-m3`, `qwen3-embedding-0.6b` | Vector size, and whether the matching sentence scores above an unrelated one |
| Reranking | `bge-reranker-base` | Whether the right paragraph comes first out of five |
| Answering | `gemma-4-26b-a4b-it`, `qwen3-30b-a3b-fp8`, `gpt-oss-20b` | One question that the text answers and one that it doesn't: valid JSON, exact quotes, and a refusal of the second |

If a model refuses `response_format`, it is asked once more without it. The run stops before its estimate passes 1,000 neurons. A failed call counts as the most that it could have used.

The token needs only the Workers AI permissions. Delete it afterwards if nothing else uses it.

### What Cloudflare's docs said on 23 December 2026

- **`qwen3-30b-a3b-fp8` may be gone.** The pricing page lists it, but its model page returns 404 and the list of models leaves it out. We found no notice that it was withdrawn. Its request format comes from the types in Cloudflare's `workerd` repository.
- **The JSON mode page lists none of the three answer models,** and says that Cloudflare can't guarantee the schema. Gemma's own page accepts a schema inside `json_schema.schema`. For the other two, it goes directly into `json_schema`. The check sends each model its own form.
- **Thinking can only be turned off for Gemma** with a documented setting for this endpoint. The other two may spend part of their 1,500 output tokens on it. If one is cut off, `ended_by` says `length`.
- **Embedding and reranking don't document any token count.** Without one, their neurons are estimated from the length of the text, and `neurons_basis` says so.

## Result

**Not run yet.** The measurements will be in `results/phase-0/workers-ai.json`.

## Decision

Not made yet.
