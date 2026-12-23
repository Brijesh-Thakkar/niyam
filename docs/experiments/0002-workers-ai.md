# 0002: Do the Workers AI calls work?

**Status:** run on 23 December 2026. **Requirements:** PRD 7.5, 9.2 and 15.2, SEC-21.

## Question

Do the calls for embedding, reranking and answering work on Cloudflare's free plan? Do the three candidate answer models follow the JSON format of PRD 7.5?

## Method

`make try-workers-ai` makes one call for each case, with a short invented rule about a made-up library. No RBI text is sent. **One call for each case shows whether a call works. It is not a benchmark.** RET-03 and the choice of the public model need the development questions, in later phases.

| Step | Models | What is checked, in code |
|---|---|---|
| Embedding | `bge-m3`, `qwen3-embedding-0.6b` | Vector size, and whether the matching sentence scores above an unrelated one |
| Reranking | `bge-reranker-base` | Whether the right paragraph comes first out of five |
| Answering | `gemma-4-26b-a4b-it`, `gpt-oss-20b`, and in this run `qwen3-30b-a3b-fp8` | One question that the text answers and one that it doesn't: valid JSON, exact quotes, and a refusal of the second |

If a model refuses `response_format`, it is asked once more without it. The run stops before its estimate passes 1,000 neurons. A failed call counts as the most that it could have used.

The token needs only the Workers AI permissions. Delete it afterwards if nothing else uses it.

### What Cloudflare's docs said on 23 December 2026

- **`qwen3-30b-a3b-fp8` is retired.** The pricing page still listed it, but its model page returned 404. Before the run we found no notice. There is one: [Cloudflare retired it on 20 November 2026](https://developers.cloudflare.com/changelog/post/2026-11-05-planned-model-deprecations/). The command no longer calls it.
- **The JSON mode page lists none of the three answer models,** and says that Cloudflare can't guarantee the schema. Gemma's own page accepts a schema inside `json_schema.schema`. For the other two, it goes directly into `json_schema`. The check sends each model its own form.
- **Thinking can only be turned off for Gemma** with a documented setting for this endpoint. The other two may spend part of their 1,500 output tokens on it. If one is cut off, `ended_by` says `length`.
- **Embedding and reranking don't document any token count.** Without one, their neurons are estimated from the length of the text, and `neurons_basis` says so.

## Result

**Every call worked, except those to the retired model.** The measurements are in [`workers-ai.json`](../../results/phase-0/workers-ai.json).

**One call for each case shows that it works, not how good it is.** Nothing here says which model is better, or how fast or reliable one usually is.

| Answer model | JSON valid | Quotes exact | Refused the question that the text doesn't answer | Seconds | Neurons for the two calls |
|---|---|---|---|---|---|
| `gemma-4-26b-a4b-it` | yes, 2 of 2 | yes, 1 of 1 | yes | 2.9 and 1.0 | 10.3 |
| `gpt-oss-20b` | yes, 2 of 2 | yes, 1 of 1 | yes | 2.1 and 1.4 | 22.7 |
| `qwen3-30b-a3b-fp8` | no answer: 410 | no answer | no answer | | |

Both working models followed the schema in `response_format`, although the JSON mode page doesn't list them.

| Search model | Result | Seconds |
|---|---|---|
| `bge-m3` | 1,024 numbers. The matching sentence scored 0.83, the unrelated one 0.55 | 1.2 |
| `qwen3-embedding-0.6b` | 1,024 numbers. The matching sentence scored 0.77, the unrelated one 0.47 | 1.0 and 0.9 |
| `bge-reranker-base` | The right paragraph came first out of five | 1.0 |

The scores of the two embedding models are on different scales, so don't compare them with each other.

**Neurons:** the file's total is 131.2, but 97.9 of that is the worst case counted for the two calls that failed. The calls that worked come to about 33.3.

## Decision

- The Phase 4 candidates for the public model are `gemma-4-26b-a4b-it` and `gpt-oss-20b`. The development questions decide between them.
- **Never retry a 410.** A retired model returns 410 with code 5028, and that is permanent. The answering code in Phase 4 must not retry it, and must raise an alert. It must not switch silently to another model either (OPS-06).
