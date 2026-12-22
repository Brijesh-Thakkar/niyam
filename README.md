# Niyam

Niyam is a copilot for Reserve Bank of India (RBI) rules. It is designed to answer a question with the exact paragraph that applies, for the right type of bank, on the right date, and to refuse when the evidence is weak.

> **Notice:** This is a student project. It is not affiliated with RBI, and it is not legal advice.

**Status: in development.** There is no public site and there are no results yet. The full plan is in [docs/PRD.md](docs/PRD.md).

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

This builds the page, then starts it with the Worker, the API and a temporary Postgres. It makes a new signing key each time, so it needs no settings and no Cloudflare account.

## Run the API

Set the variables described in [.env.example](.env.example), then:

```bash
MIGRATION_DATABASE_URL=... uv run python -m niyam_api.migrate    # as the owner role
uv run python -m niyam_api                                       # as the API role
```

The first migration creates the `niyam_api` role without a password. Give it one, and the right to sign in, before you start the API. The API refuses to start if a secret is missing or weak.

### Before the first deployment

These haven't been tested yet:

- [ ] **Certificates in a slim container.** The API checks a remote database's certificate against the system's certificate store. A slim image may not have one where the driver looks. Connect to the real database from the real image. If it fails, set `SSL_CERT_FILE`, or add `sslrootcert` to `DATABASE_URL`.
- [ ] **Encoded paths through Render.** A signature covers the path exactly as it was sent. Send a signed request with `%2F` and `%28` in its path through Render, and check that the API accepts the signature. A 401 with `bad_signature` in the log means a proxy changed the path.
- [ ] **The API's database role.** After the first migration, give `niyam_api` a strong password and the right to sign in: `ALTER ROLE niyam_api LOGIN PASSWORD '...'`. Then check that the API starts with that role, not with the owner's.
- [ ] **The Worker's settings.** Add `API_ORIGIN`, the API's https address, to `apps/edge/wrangler.jsonc`. Set `EDGE_SIGNING_KEY` with `wrangler secret put`, to the same value as the API's. Never set `LOCAL_DEVELOPMENT` there.
- [ ] **Security headers on Cloudflare.** Check that the page and `/api/v1/meta` both send them from the real address.
- [ ] **A sleeping API.** Let the API fall asleep, open the page, and check that it goes from "waking up" to "working" within 90 seconds.

## Licence

The [MIT licence](LICENSE) covers the source code in this repository only. It does not cover text published by the Reserve Bank of India or any other third party.
