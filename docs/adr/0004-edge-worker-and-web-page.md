# 0004: Edge Worker and web page

**Status:** accepted, 23 December 2026. **Requirements:** SEC-05, SEC-16 to SEC-18, SEC-21 to SEC-23, UI-02, UI-03, UI-07, LAW-03.

## Context

Visitors need one public address. The API sleeps when nobody uses it and accepts only signed requests, so something else must serve the page, sign requests and explain the wait.

## Decision

- **One Worker serves both.** Cloudflare serves the built page as static files, so it works while the API sleeps. The Worker runs first only for `/api/*`, and answers 404 for any other unknown address. One origin means no CORS headers.
- **A list of one route.** Only `GET /api/v1/meta` without a query is forwarded. A new route needs a code change here.
- **Requests are built from scratch.** Nothing the visitor sends is copied. The address comes from `CF-Connecting-IP`, which Cloudflare sets itself.
- **Responses are checked too.** The status, type, size and exact fields must match, and the Worker writes the JSON again. The page checks the same fields with the same code.
- **A sleeping API is a normal state.** Timeouts, network errors, 502, 503 and 504 become "waking". The exception is a 503 with the API's own JSON error: the API is awake, so it becomes "unavailable", without `Retry-After`. The page retries for up to 90 seconds. The Worker itself never retries.
- **Bad settings stop signing, not the page.** A Worker has no start-up step that could refuse, so it checks its settings on each request and returns 503.
- **The security headers have one source,** `security-headers.ts`. The build writes the `_headers` file from it.
- **Local runs use the real programs.** The signing key is random, and passed only in wrangler's environment: never in a file or an argument.

## Choices of tools

- **`@cloudflare/vitest-plugin`, not `vitest-pool-workers`.** Cloudflare renamed the package and stopped updating the old name. The new one supports Vitest 5. Tests run in the real Workers runtime.
- **TypeScript 6.0, not 7.** typescript-eslint doesn't support 7 yet.
- **Our own lint rule against raw HTML.** `eslint-plugin-react` doesn't support ESLint 10.
- **No install scripts.** esbuild and workerd have one each, and both work without it.

## Alternatives rejected

- **Cloudflare Pages or a separate static host.** That means a second origin, or a second deployment.
- **A general proxy with a block list.** A forgotten route would be public.
- **Rendering the page in the Worker.** It would use the CPU limit for text that never changes.

## Consequences

- The checks are exact, so a new field in the API's response needs two steps: first a Worker that accepts it as optional, then the API.
- Anyone can make the Worker call the API until rate limits are added.
- Without JavaScript, the page shows only its name and the notice.
- `API_ORIGIN` isn't set yet. Until it is, a deployed Worker answers 503 on the API route.
