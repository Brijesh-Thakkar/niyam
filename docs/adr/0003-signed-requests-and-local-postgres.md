# 0003: Signed requests and local Postgres

**Status:** accepted, 23 December 2026. **Requirements:** SEC-04, SEC-05, SEC-19, SEC-22, OPS-02.

## Context

The API will have a public address on Render, but only our edge Worker should use it. The Worker is where the bot check and first limits run, so anyone who can call the API directly skips them.

## Decision

- **Every request is signed** with HMAC-SHA256, under the rules in `contracts/request-signing`. The API and the Worker test against the same vectors. Only `GET /healthz` is unsigned.
- **Deny by default.** Unknown paths need a signature too, and the app won't start if a route has no access rule.
- **Used nonces are in Postgres.** Memory would forget them on every restart or sleep, and two instances wouldn't share them. A primary key makes "first use wins" atomic. The nonce is stored only after the signature passes, so unsigned traffic can't wake or fill the database.
- **Nonces are kept for 3 minutes**, longer than the 60 seconds a request is valid. A slow database can't then reopen a gap for a replay.
- **The API has its own database role.** It can add and delete nonces and nothing else. A separate owner role runs migrations.
- **Tests and the demo use Postgres 18**, the version planned for Neon. Locally they start a throwaway server on a unix socket, from the `pixeltable-pgserver` package. CI uses a service container. A test fails if the server isn't version 18.
- **We run that package's Postgres programs directly**, not through its launcher. The launcher keeps a lock in a per-user runtime folder, which is outside this repository. Setting `XDG_RUNTIME_DIR` to a folder in `.cache/` doesn't work: the launcher's `platformdirs` library refuses a runtime folder below any group-writable folder, and Ubuntu makes new folders group-writable by default. Running the programs directly needs no runtime folder.

## Alternatives rejected

- **A shared secret in a header.** Anyone who sees one request could reuse it for any other.
- **Mutual TLS or a private network.** The free hosting plans don't give us either between the two hosts.
- **Redis for nonces.** One more service to run and secure, for a few writes a minute.
- **SQLite or mocks in tests.** They can't show that roles, locks and time limits work.
- **Docker for local tests.** The working rules don't allow it.

## Consequences

- Every signed request writes to the database, so the API can't serve signed routes without it. It answers 503.
- The Worker's clock and the API's clock must agree to within a few seconds.
- `local_postgres.py` depends on where the package keeps its programs, so an update of the package can break it. The tests would show that at once.
- Local and CI minor versions can differ. Only the major version is checked.
- An operator must once give the `niyam_api` role a password and the right to sign in. The migration creates it without either.
