# 0007: The public Ask page

**Status:** accepted, 29 December 2026. **Requirements:** ANS-14, LAW-01 to LAW-05, SEC-04 to SEC-10, SEC-16 to SEC-19, SEC-21, SEC-22, SEC-26 to SEC-28, UI-03, UI-04, UI-06, UI-07.

## Context

The answering pipeline worked only on the builder's computer. The page opens it to strangers, on free plans that can stop the API at any time, with models that cost neurons.

## Decision

- **A question returns an ID at once, and the page asks for progress.** The answer is written in a thread of the API's own process. There is no queue, because one process on a free plan has nothing to share it with. If the process stops, the answer stays unfinished. After 3 minutes, anyone who reads it gets `failed`.
- **The page asks every 3 seconds, and every 6 after 30 seconds.** The PRD says 2 seconds, but the Worker allows 30 requests in 60 seconds for one visitor.
- **Nothing stores the question's text.** We keep the answer, its release, the hash of the prompt, the models, the IDs of the evidence, the checks, tokens, time and neurons, for 30 days. We also keep one keyed hash of the whole request, as SEC-29 allows. It shows whether an idempotency key comes back with another question. The key isn't in the database.
- **One transaction holds all limits (SEC-26):** 5 questions for a visitor in an hour, 40 in a day and 8,000 neurons in a UTC day. Before each model call, the highest estimate is booked. Afterwards it is corrected to the real number. The free plan gives 10,000, so 2,000 are left for the builder's own commands, which nothing counts.
- **A visitor is a keyed hash of the address.** Its key comes from the signing key and changes every day. The hash is deleted after a day. The clean-up runs when somebody asks a question or opens a page, because nothing else wakes the API. So a row can stay longer while nobody visits.
- **Two switches are rows in the database**, read on every use, so they work at once. The API's role can read them and can't change them. `make switch` changes them with the owner's address, which is typed each time and never kept.
- **Without the rule text there are no summaries either.** A summary repeats the rule in other words.
- **The Worker checks the Turnstile token, and the API accepts it once.** Cloudflare says that quick reuse may slip through. The API stores only a hash of the token. When the page tries again because the API was asleep, it sends the same token and the same idempotency key, and the Worker gives Cloudflare the same key too. So the question counts once.
- **Without a Turnstile key, questions are refused and the rest works.** Cloudflare's published test keys work only when the Worker runs locally.
- **The content policy allows `https://challenges.cloudflare.com` for scripts and frames**, and nothing else new.
- **The demo is a program of its own**, `apps/api/devtools/demo_api.py`. The image doesn't contain it, and it accepts only a database that listens on a socket in a folder. The API has no setting that could turn it on.
- **In the demo, the page never says that a rule comes from RBI.**

## Alternatives rejected

- **A real queue.** It needs another service, and v0.1 has one process.
- **Streaming the answer.** Claims would appear before the verifier has seen them.
- **Switches as settings in Render.** A change there starts a new process, which takes longer than 10 seconds.

## Consequences

- Asking stays off until a release is live **in the production database** and `config/answers-v0.1.json` has a measured floor. No command publishes a release to production yet.
- The page needs three outside services at once: Turnstile, Render and Workers AI. If one fails, it says that something is wrong, and never gives a worse answer.
- The tests use a stand-in for Cloudflare. The real widget must be checked once on the live site.
