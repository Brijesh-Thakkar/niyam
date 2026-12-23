# Phase 0: what we built, and what it taught us

Facts come from the code, `docs/adr`, `docs/experiments` and the git history. "Not recorded" means that the repository gives no reason.

## 1. What Phase 0 built

1. A live web page that shows whether the service works, but can't answer questions about rules yet.
2. A **Worker** (a small program on Cloudflare's servers) that signs each request and passes it to an **API** (a program that other programs call) on Render.
3. A Postgres database that, so far, holds only used one-time codes.
4. Automatic checks for code, secrets, dependencies and the API's **container image** (a package with a program and everything it needs).
5. A slow, honest page fetcher, and first tests of RBI's site and of Cloudflare's AI models.

```mermaid
sequenceDiagram
    participant B as Browser
    participant W as Worker (Cloudflare)
    participant A as API (Render)
    participant D as Postgres (Neon)
    B->>W: GET /api/v1/meta
    W->>W: Check route, address and rate limit
    W->>A: New request with time, one-time code and signature
    A->>A: Check format, time and signature
    A->>D: Store the one-time code
    D-->>A: New, or already used
    A->>D: Is the database working?
    D-->>A: Yes
    A-->>W: JSON with the date in India
    W->>W: Check every field
    W-->>B: Clean JSON and security headers
```

## 2. The main decisions

### Request signing with a timestamp and a one-time code

- **What:** the Worker and the API share a secret key. The Worker uses it to compute an **HMAC-SHA256**: a code that only a key holder can make, and that changes if the request changes. It also covers the time and a **nonce** (a random code used once). The API accepts a request for 60 seconds, and each nonce once.
- **Why:** the API has a public address. Anyone who called it directly would skip the Worker's limits.
- **Rejected:** a fixed secret in a header, because one seen request could be reused for any other. Mutual TLS (both sides show certificates) or a private network, because the free plans don't offer them between our hosts. Redis for nonces, because it is one more service to run.
- **Open first:** [contracts/request-signing/README.md](../../contracts/request-signing/README.md)

### Separate database roles for the owner and the API

- **What:** a **role** is a database account with its own rights. The owner changes tables. The API can add nonces, delete them and read their expiry time, and nothing else.
- **Why:** if the API is broken into, the attacker gets only those few rights. This is called **least privilege**.
- **Rejected:** running **migrations** (scripts that change tables) when the API starts, because the API would then need the owner's rights.
- **Open first:** [v0001_request_nonces.py](../../apps/api/src/niyam_api/migrations/versions/v0001_request_nonces.py)

### Legal dates in India time with an injected clock

- **What:** a rule dated 1 April starts at 00:00 in India, which is 18:30 **UTC** (world standard time) on 31 March. Code never reads the computer's clock itself: it receives a `Clock`. This is **dependency injection**, and lets a test choose the time.
- **Why:** our servers run in UTC, so their own date is wrong for India for five and a half hours every day.
- **Rejected:** setting the server to India time (a hidden setting that a new host could change), storing India times (logs and databases use UTC), adding a fixed 5:30 (the named zone follows any change in law), and patching time in tests (it hides which code needs the time).
- **Open first:** [clock.py](../../packages/core/src/niyam_core/clock.py)

### The Worker that forwards only named routes

- **What:** only `GET /api/v1/meta`, without a query, is forwarded. The Worker builds a new request and copies nothing that the visitor sent. The visitor's address comes from a header that Cloudflare sets.
- **Why:** a new API route stays private until someone names it here. This is an **allowlist**.
- **Rejected:** a general proxy (a program that passes everything on) with a block list, because a forgotten route would be public. A separate host for the page, because it adds a second **origin** (site address) or a second deployment.
- **Open first:** [worker.ts](../../apps/edge/src/worker.ts)

### Pinned versions, the 7-day wait and the CI checks

- **What:** **pinning** means naming one exact version, usually by its **hash** (a fingerprint of its content). Normal updates wait 7 days, but security fixes needn't. **CI** (checks that GitHub runs on each pull request) runs lint, types, tests, and scans for secrets and known vulnerabilities.
- **Why:** a hijacked package could steal a token or change what we ship. Why 7 days and not another number is not recorded.
- **Rejected:** version tags for GitHub Actions, because a tag can be moved to bad code. Caching in CI, because a poisoned cache could carry code between runs.
- **Open first:** [ci.yml](../../.github/workflows/ci.yml), then [ADR 0002](../adr/0002-ci-and-supply-chain.md)

### The polite fetcher

- **What:** it asks RBI's site for one page at a time, at least 10 seconds apart, under its own name. It opens only RBI's hosts, and stops the whole run at the first sign of a block.
- **Why:** the PRD demands it (COR-01, COR-04). Why 10 seconds is not recorded.
- **Rejected:** disguising the program, changing addresses or working around a block. COR-01 forbids them without giving a reason, and no ADR compares other designs. If RBI refuses us, a person saves the pages from a browser (COR-02).
- **Open first:** [fetch.py](../../packages/corpus/src/niyam_corpus/fetch.py)

## 3. What went wrong, and what it taught us

### The 32-bit base image

- **What happened:** the Dockerfile pinned its base image by **digest** (the image's hash), but that digest was for 32-bit Linux (`linux/386`). In CI, the image build stopped with `uv: not found`, although `uv` had just been unpacked. A warning further down named the wrong platform. The likely reason is that our 64-bit `uv` can't start on a 32-bit system. How the wrong digest was chosen is not recorded.
- **Fix:** pin the digest that covers every platform (commit `2045c41`), and make CI check for `linux/amd64` (`03fa9f3`).
- **Lesson:** a pin guarantees the same thing every time, not the right thing. Read the whole log, because the first error can mislead.

The CI log and the CodeQL alert below are saved only on the builder's computer, in `.cache`, which git ignores.

### The CodeQL finding, and the slow IP pattern

- **What happened:** **CodeQL** (a tool that searches code for security mistakes) gave a high-severity alert for `apps/web/test/build.test.ts`. The test looked for unsafe scripts with a **regular expression** (a text pattern) that missed `<SCRIPT>` in capitals. The fault was in the test, so it could have passed on a bad page.
- **Fix:** the test now reads the page with an HTML parser, and must notice 16 bad examples (`e701016`).
- **The slow pattern:** the Worker's check for IP addresses could match colons in very many ways, and tried them all. This is **backtracking**. A comment in `apps/edge/test/worker.test.ts` says that 4,000 colons took 5 to 11 seconds. Now there is a length limit, and patterns that match in only one way (`b6dac3b`). The saved alert doesn't mention this problem, and who found it is not recorded.
- **Lesson:** test code needs care too, and a pattern can be correct but dangerously slow.

### The `DATABASE_URL` that was cut off

- **What happened:** the address was copied from `nano`, which hides the end of a long line. The API started, but couldn't use its database, so it answered **503** ("not available"). The Worker treated every 503 as a sleeping API, so the page said "waking".
- **Fix:** the Worker now recognises the API's own error and says "unavailable" (`1711600`). `make smoke` names the cause, and the runbook shows how to compare the end of the address.
- **Lesson:** "asleep" and "broken" need different messages. A wrong message sends you to the wrong place.

### The retired model that returned 410

- **What happened:** Cloudflare's price page still listed `qwen3-30b-a3b-fp8`, but both calls returned **410** ("gone for good"). Cloudflare had retired it on 20 November 2026.
- **Fix:** we removed it from the test and the PRD.
- **Lesson:** never retry a 410. Phase 4 must raise an alert, and must not switch models silently.

### RBI pages whose hash changes

- **What happened:** we fetched five pages once from a laptop and once from GitHub. Four had different hashes. The notifications feed had the same one. So "changes on every visit" is a fair worry, but two visits don't prove it, and the cause is unknown.
- **Decision:** keep the raw hash as evidence of what was fetched, and compare the **parsed text** (the words without the page's code) to find changes in rules.
- **Lesson:** different bytes don't mean a different rule.

## 4. What isn't proven yet

- **The small model:** queued on Kaggle, no result yet.
- **The product itself:** no rule is stored, no question is answered, and no accuracy is measured.
- **RBI access:** one run from each place says nothing about next week. The letter to RBI hasn't been sent.
- **The AI models:** one call for each case shows that a call works, not how good a model is.
- **The image:** Render builds its own, so the image that CI scanned isn't exactly the one that runs.
- **The live site:** the README's list of checks on the real services has no ticks yet.
