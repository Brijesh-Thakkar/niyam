# 0005: First deployment

**Status:** accepted, 23 December 2026. **Requirements:** SEC-19, SEC-21 to SEC-23, SEC-25, SEC-26 (first filter only), OPS-02.

## Context

The site needs a public home that costs nothing, holds no long-lived cloud key in GitHub, and gives the running API as few rights as possible.

## Decision

- **Neon, Render and Cloudflare, each on a free plan.** The API runs in Singapore, near the database.
- **The API never has the owner's database address.** Migrations run from the builder's terminal, over the direct address. The API uses the pooled address and a role that can't change tables. Prepared statements are off, because the pooler gives each transaction any connection.
- **One private file for secrets,** outside the repository, with mode 600. Commands read only the value that they need. Errors show their type and never their text.
- **The builder deploys the Worker by hand.** The key goes to wrangler through standard input. The Cloudflare login has its own folder and only the rights to deploy.
- **Render deploys `main` only after every check has passed.**
- **A small image.** Its base is pinned by digest. Pin the tag's own multi-platform digest, not the digest of one platform. It has no package manager for Python, compiler or tests, runs as a numeric user, and works with a read-only file system.
- **CI builds, runs and scans the image,** and scans it again every week. A critical or high vulnerability with a fix fails the job.
- **A rough limit at the edge:** 30 API requests per address in 60 seconds. If the limiter is missing or fails, the Worker refuses.

## A gap that we accept for now

Render builds its own image from the same Dockerfile. So **the image that CI scanned is not the exact image that is deployed.** The base, uv and every Python package are pinned by hash, so the two should differ little, but nothing proves it. Deploying a scanned image by its digest comes later.

## Alternatives rejected

- **Migrations when the API starts.** The API would need the owner's rights.
- **Deploying from GitHub Actions now.** It would need a stored Cloudflare token.
- **Ready-made Trivy actions.** A pinned download with a known hash is less code to trust.
- **A pinger that keeps the API awake.** The page already explains the wait.

## Consequences

- The first visitor after 15 quiet minutes waits about a minute.
- Cloudflare counts separately in each location, so the limit isn't exact. Exact limits will be in the database.
- Many people behind one address share its limit.
- Changing the database password interrupts the API. Changing the signing key doesn't.
- The steps are in [the runbook](../runbooks/first-deployment.md).
