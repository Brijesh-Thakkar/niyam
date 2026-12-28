# Niyam

Niyam is a copilot for Reserve Bank of India (RBI) rules. It is designed to answer a question with the exact paragraph that applies, for the right type of bank, on the right date, and to refuse when the evidence is weak.

> **Notice:** This is a student project. It is not affiliated with RBI, and it is not legal advice.

**Status: in development.** An early version of [the site](https://niyam.brijesh-thakkar.workers.dev) is live. The code has a page to ask questions, but the live site doesn't answer any yet: its database holds no rules. There are no results yet. The full plan is in [docs/PRD.md](docs/PRD.md).

## Run the checks

You need Linux or macOS, `make`, [uv](https://docs.astral.sh/uv/) and [Node](https://nodejs.org/) 24.15 or later. `make audit` also needs [gitleaks](https://github.com/gitleaks/gitleaks). To install uv inside this repository only, run these two lines from its root:

```bash
mkdir -p .cache/bin
curl -LsSf https://astral.sh/uv/0.13.15/install.sh | env UV_UNMANAGED_INSTALL="$PWD/.cache/bin" sh
```

Then:

```bash
make setup    # install the locked dependencies
make check    # lint, format check, types and tests
make audit    # scan the git history for secrets, and the workflows for mistakes
make api-demo # start the API and Postgres for a moment, and show signed and unsigned requests
make site-demo # start the page, Worker, API and Postgres for a moment, and check them
```

You don't need Docker or a database: the tests and the demo start a temporary Postgres 18 and delete it afterwards.

The Makefile uses `.cache/bin/uv` and `.cache/node/bin/node` if they exist, otherwise the ones on your PATH. Downloads stay in `.cache/`, which git ignores.

## Run the site

```bash
make dev      # http://127.0.0.1:8787, until Ctrl-C
```

This builds the page, then starts it with the Worker, the API and Postgres. It makes a new signing key each time, so it needs no settings and no Cloudflare account. Your browser needs the internet, because the check against bots comes from Cloudflare, with its published test keys.

It is a **demo**: the rules are invented, a fake model answers, and every page says so. Try "What is the fee for a late book?". The deployed API can't run this way.

For the builder: with `WORKERS_AI_ACCOUNT_ID` and `WORKERS_AI_TOKEN` in the environment, `make dev` asks the real models about the live release on this computer. That uses neurons.

## Run the API

Set the variables described in [.env.example](.env.example), then:

```bash
MIGRATION_DATABASE_URL=... uv run python -m niyam_api.migrate    # as the owner role
uv run python -m niyam_api                                       # as the API role
```

The first migration creates the `niyam_api` role without a password. Give it one, and the right to sign in, before you start the API. The API refuses to start if a secret is missing or weak.

## Deploy the site

Follow [the runbook](docs/runbooks/first-deployment.md). These commands are for the builder only, and need `NIYAM_SECRETS_FILE`, the path of a private file outside this repository:

```bash
make production-database                           # prepare the production database
make cloudflare-login                              # and make cloudflare-logout
make deploy-edge API_ORIGIN=https://... DRY_RUN=1  # without DRY_RUN=1, it deploys
make smoke SITE=https://... API=https://...        # check the live site
```

### Check on the real services

The site is live, and each of these has been confirmed there. `make smoke` passed on 23 December 2026.

- [x] **The image.** Only CI builds it. The `container` job must pass on `main`.
- [x] **Certificates in a slim container.** The image sets `SSL_CERT_FILE`, and CI checks that the certificates load. Render must still connect to the real database.
- [x] **The API's database role.** `make production-database` sets it up, and proves that it can't create a table.
- [x] **The Worker's settings.** `make deploy-edge` sets `API_ORIGIN` and `EDGE_SIGNING_KEY`. Never set `LOCAL_DEVELOPMENT` there.
- [x] **Encoded paths through Render.** `make smoke` sends a signed request with `%2F` and `%28` in its path. A 401 means that a proxy may have changed the path.
- [x] **Security headers on Cloudflare.** `make smoke` checks them on the page and on `/api/v1/meta`.
- [x] **A sleeping API.** Let the API fall asleep, open the page, and check that it goes from "waking up" to "working" within 90 seconds.

## Test the risky parts

These are for the builder. The first can also be started by hand in GitHub Actions, as the workflow `rbi-access`:

```bash
make rbi-access      # can this computer open RBI's pages? one request at a time, for about a minute
make kaggle-notebook # build the notebook that tests the small-model route on Kaggle. You run it there yourself
make try-workers-ai  # do the Workers AI calls work? asks for an account ID and a token, and saves neither
```

What they test, and what came of it, is in [docs/experiments](docs/experiments).

## Build a release of the rules

These commands are for the builder. They need RBI's pages in `data/`, which is private, and they use a Postgres on this computer that keeps its files in `data/postgres`. None of them touches the production database.

A release holds what search needs, so embed the pieces first ([Search the rules](#search-the-rules)).

```bash
make release-build     # read the 8 Directions of v0.1, and make a candidate
make release-review    # show each date with the words that it comes from, and what a person must check
make release-approve   # the same, and then you approve it by typing its name
make release-publish   # make it the live release, on this computer only
make release-rollback  # go back to the release before
make release-status
make show ID="cb-kyc-2025/42(1)" DATE=2026-12-24   # one paragraph, with its status on that day
make check-dates       # let a fake clock pass midnight on 1 April 2027, when some rules change over
```

A release never changes after it is built: its manifest has the hash of every page and paragraph. No status is stored. It is worked out from the dates each time, so a rule that starts later starts by itself.

Three limits to know about:

- **We hold only today's text.** Where a footnote says that a part changed later, the status of that part, and of every larger part around it, is `unknown` before that date.
- **Most start dates are the date printed on the Direction.** The rules say that they start at once, on issue, or when they are placed on RBI's website. A person approves each of these.
- **Two items with the same printed number have no ID.** A citation stops at the part above them.

## Search the rules

This is the part that finds the evidence.

1. **One filter runs first.** It takes a release, a type of institution and a date, and returns the parts in force. Every other step refuses to run without its result. A rule that starts later gives only the note "this changes on" and its date.
2. **Two searches** give 50 pieces each: by meaning (pgvector) and by words (BM25). Their rankings are merged, and a second model reranks the best 40.
3. **The 8 best paragraphs** come back, then the paragraphs around them, the definitions of the terms that they use, and the paragraphs that they refer to, up to about 4,000 tokens. What didn't fit is named, and so is a reference that we can't follow.

If a model on Workers AI fails, there is no result. A worse one would look the same.

```bash
make pgvector     # only if Postgres stops with "illegal instruction": build pgvector for this processor
make embed        # for the builder: embed the new pieces with both models, into data/vectors/
make eval-search  # for the builder: compare five ways to search, on the development questions only
```

`make embed` and `make eval-search` show the estimated neurons and wait for a "yes". Then they ask for the Cloudflare account ID and a token, and keep neither. `make embed` can stop at any time and continue later.

`make eval-search` writes counts and IDs to `results/v0.1/search-development.json`. [ADR 0006](docs/adr/0006-two-day-version.md) has the rule that chooses the embedding model from them. It was written before the first run.

Three limits to know about:

- **The 350 tokens of a piece are our own careful count.** It isn't the reranker's tokenizer, which cuts at 512.
- **Text outside the numbered paragraphs is never found**, such as a preface or a form. `make release-review` shows how many words that is.
- **The API refuses to start with a release of another embedding model.** After changing the model, build a new release.

## Answer a question

`packages/answers` answers from that evidence. Nothing is measured yet.

1. **The question is checked first**, before any model sees it. Personal data stops it: a PAN, an Aadhaar, card, account or phone number, or an email address. If it names another type of institution than the chosen one, Niyam asks which one is meant.
2. **A floor refuses** if the best score of the reranker is too low.
3. **The writer**, Gemma 4 on Workers AI, gives quotes first and then at most 5 claims. The question and the paragraphs are sent as data, never as instructions.
4. **The verifier** is plain code. The quote must be in the stored paragraph letter for letter, and the paragraph must be in force for this type of institution. Numbers, time limits, "must" or "may", and exceptions must match. If something is wrong, the writer gets one more try, with the exact reasons.
5. **The support check** asks gpt-oss-20b, from another family, whether the quotes support each claim. Only "supported" stays.
6. **The result** is answered, refused or failed. If an essential claim falls, Niyam refuses, says why, and shows the closest paragraphs. An error at Cloudflare is "failed", never a guess. The paragraphs always come from the database.

```bash
make check-verifier    # run the verifier on invented answers, and list every mistake that it makes
make ask ENTITY=commercial_bank Q="..."   # for the builder: one answer from the live local release
make eval-answers SPLIT=development       # for the builder: set the floor, and score two systems
make eval-answers SPLIT=test              # for the builder: only with committed code, floor and hash
```

The verifier has its own test set of invented library rules: 266 wrong answers and 97 right ones. It now catches 262 of the 266, and rejects 2 of the 97. Read that number with care: the same author wrote the cases and the verifier, and tuned it after the first runs. On a second batch that it had never seen, it caught 64 of 69 and rejected 3 of 35. The counts by row are in [results/v0.1/verifier.json](results/v0.1/verifier.json).

Four limits to know about:

- **The verifier can't always tell which number belongs to what.** If one quote holds two time limits, a claim that swaps them can pass. The support check is there for that, and it isn't measured yet.
- **It can refuse a right claim**, for example "one day" where the rule says "24 hours".
- **A question can have 500 characters, but usually only about 60 words.** The search model cuts longer ones without saying so, so Niyam stops them.
- **Personal data is found by its pattern.** A name isn't noticed.

`make eval-answers` compares the full system with plain RAG, which has the same writer but no filter, floor, verifier or support check. It writes counts and IDs only. Each run on the test questions is logged in `results/v0.1/test-runs.jsonl`, also one that fails.

## The Ask page

A visitor chooses a type of institution, a date and a question. The page shows an AI-written summary beside the exact paragraphs, and which checks passed. A refusal says why, and shows the closest paragraphs. [ADR 0007](docs/adr/0007-ask-page.md) has the decisions.

- **Limits:** 5 questions for each visitor in an hour, 40 a day for everyone, and 8,000 neurons a day.
- **Privacy:** the question's text is never stored or logged. Answers are deleted after 30 days, and the keyed hash of a visitor's address after a day. Both are deleted when the API is next used after that time.
- **Bots:** the Worker checks a Turnstile token with Cloudflare, and the API accepts each token once.
- **Two switches,** for the builder. They work at once, and need no deployment:

```bash
make switch                    # show both
make switch MODEL_CALLS=off    # no question reaches a model
make switch RULE_TEXT=off      # no rule text on the site, and no summaries
```

## Check the test questions

The 40 questions of v0.1 test whether Niyam finds the right rule, for the right type of institution, on
the right date, and refuses when it should. [The annotation guide](docs/annotation-guide.md) says how
to label one. The drafts quote RBI's text, so they stay in `data/questions/`, which git ignores.

```bash
make check-questions   # compare every quote and date with the corpus, and count the set
make review-questions  # one question at a time: a approve, r reject, e write a correction, q stop
make export-questions  # write the approved ones to evals/v0.1/, with the hash of the test labels
```

- Only a person approves a question. If the question or its paragraph changes later, it comes back.
- `evals/v0.1/split.json` fixed the split before anything was measured: 12 for development and 28 for
  the test. In each group, the hash of the ID chose, not a person.
- The exported files have the SHA-256 of each quote and gold paragraph, and not RBI's words.
- `packages/evals` scores answers in code. No language model judges anything, and every result is a
  count, such as 20 of 28. With 28 test questions, one answer changes the result by 4 points, so
  small differences between systems say nothing.

## Licence

The [MIT licence](LICENSE) covers the source code in this repository only. It does not cover text published by the Reserve Bank of India or any other third party.
