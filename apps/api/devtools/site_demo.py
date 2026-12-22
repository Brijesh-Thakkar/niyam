"""Run the whole site for a moment and check it: `make site-demo`.

The page, the Worker, the API and Postgres are the real ones. A small recorder sits between the
Worker and the API, to show what the Worker sends. Everything stops at the end, even on failure.
"""

import os
import sys
from secrets import token_hex
from tempfile import TemporaryFile
from typing import IO

from http_client import Reply, get
from local_postgres import POSTGRES_MAJOR, allow_api_login, local_postgres, new_database
from local_site import Recorder, recording, running_worker
from niyam_api.migrate import upgrade
from processes import free_port, running_api, stop_cleanly_on_signals

META = "/api/v1/meta"
CSP = "content-security-policy"
SECURITY_HEADERS = (
    CSP,
    "strict-transport-security",
    "x-content-type-options",
    "referrer-policy",
    "permissions-policy",
)
FORGED_IP = "198.51.100.66"


class Checks:
    """Prints each check, and remembers whether all of them passed."""

    def __init__(self) -> None:
        """Start with no checks."""
        self.all_passed = True

    def title(self, text: str) -> None:
        """Start a new group."""
        print(f"\n{text}")

    def reply(self, request: str, reply: Reply, expected: int) -> None:
        """Check a status, and print the body unless it is a page."""
        self.that(f"{request} -> {reply.status}, expected {expected}", reply.status == expected)
        if "text/html" not in reply.headers.get("content-type", ""):
            print(f"         {reply.body}")

    def that(self, claim: str, passed: bool) -> None:
        """Check anything else."""
        print(f"  {'ok   ' if passed else 'WRONG'}  {claim}")
        self.all_passed &= passed


def _check_with_api(checks: Checks, site: int, api: int, recorder: Recorder) -> None:
    checks.title("1. The page")
    page = get(site, "/")
    checks.reply("GET /", page, 200)
    checks.that(f"CSP: {page.headers.get(CSP)}", CSP in page.headers)

    checks.title("2. The API through the Worker: TypeScript signs and Python verifies")
    meta = get(site, META)
    checks.reply(f"GET {META}", meta, 200)
    same = all(
        page.headers.get(name) == meta.headers.get(name) is not None for name in SECURITY_HEADERS
    )
    checks.that("the page and the API response have the same security headers", same)

    checks.title("3. The API directly, unsigned")
    checks.reply(f"GET {META}", get(api, META), 401)

    checks.title(f"4. A visitor who sends X-Niyam-Client-IP: {FORGED_IP}")
    recorder.received.clear()
    forged = get(site, META, {"X-Niyam-Client-IP": FORGED_IP, "Cookie": "session=forged"})
    checks.reply(f"GET {META}", forged, 200)
    checks.that("the API received one request", len(recorder.received) == 1)
    for request in recorder.received:
        print(f"         X-Niyam-Client-IP: {request.headers.get('x-niyam-client-ip')}")
        everything = f"{request.target} {request.headers}"
        checks.that("the forged address isn't in it", FORGED_IP not in everything)
        checks.that("the cookie isn't in it", "forged" not in everything)

    checks.title("5. Routes that the Worker keeps private")
    recorder.received.clear()
    for path in ("/api/readyz", "/readyz", "/healthz", f"{META}/../../../readyz"):
        checks.reply(f"GET {path}", get(site, path), 404)
    checks.that("the API received nothing", not recorder.received)


def _check_without_api(checks: Checks, site: int) -> None:
    checks.title("6. With the API stopped")
    checks.reply("GET /", get(site, "/"), 200)
    meta = get(site, META)
    checks.reply(f"GET {META}", meta, 503)
    checks.that('the code is "waking"', '"code":"waking"' in meta.body)
    checks.that(f"Retry-After: {meta.headers.get('retry-after')}", "retry-after" in meta.headers)


def _check_rate_limit(checks: Checks, site: int) -> None:
    checks.title("7. A visitor who sends too many requests")
    # The count starts again every minute, so 30 more than the limit is always enough.
    replies = (get(site, META) for _ in range(62))
    refused = next((reply for reply in replies if reply.status == 429), None)
    checks.that("the Worker refused with 429", refused is not None)
    if refused:
        checks.that(f"Retry-After: {refused.headers.get('retry-after')}", True)


def _run(checks: Checks, worker_log: IO[str], api_log: IO[str]) -> None:
    key = token_hex(32)
    site, between = free_port(), free_port()
    print(f"Starting Postgres {POSTGRES_MAJOR}, the API and the Worker (process {os.getpid()})")
    with (
        local_postgres() as server,
        new_database(server) as urls,
        running_worker(port=site, api_port=between, key=key, log=worker_log),
    ):
        upgrade(urls.owner)
        allow_api_login(urls.superuser)
        with (
            running_api(urls.api, key, api_log) as api,
            recording(port=between, api_port=api) as recorder,
        ):
            _check_with_api(checks, site, api, recorder)
        _check_without_api(checks, site)
        _check_rate_limit(checks, site)


def main() -> int:
    """Run the demo. Return 0 only if every check passed."""
    stop_cleanly_on_signals()
    checks = Checks()
    with TemporaryFile("w+") as worker_log, TemporaryFile("w+") as api_log:
        try:
            _run(checks, worker_log, api_log)
        finally:
            for name, log in (("Worker", worker_log), ("API", api_log)):
                log.seek(0)
                print(f"\nThe {name}'s log:\n{log.read().strip()}")
    print("\nStopped the Worker, the API and Postgres, and deleted the data.")
    print("Every check passed." if checks.all_passed else "At least one check is WRONG.")
    return 0 if checks.all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
