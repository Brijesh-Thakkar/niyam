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
