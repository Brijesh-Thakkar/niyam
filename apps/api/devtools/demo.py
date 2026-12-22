"""Run the real API against a real Postgres for a moment: `make api-demo`.

It prints four requests and the API's own log, then stops everything, even after a failure.
"""

import os
import sys
from secrets import token_hex
from tempfile import TemporaryFile

from fake_edge import Headers, signed_headers
from http_client import get
from local_postgres import POSTGRES_MAJOR, allow_api_login, local_postgres, new_database
from niyam_api.migrate import upgrade
from niyam_api.signing import RequestParts
from niyam_core.clock import SystemClock
from processes import running_api, stop_cleanly_on_signals

META = RequestParts("GET", b"/api/v1/meta", b"", b"")
HEALTH = RequestParts("GET", b"/healthz", b"", b"")


def _show(port: int, title: str, parts: RequestParts, headers: Headers, expected: int) -> bool:
    sent = {name.decode(): value.decode() for name, value in headers}
    reply = get(port, parts.path.decode(), sent, method=parts.method)
    result = "as expected" if reply.status == expected else f"WRONG, expected {expected}"
    print(f"\n{title}\n  {parts.method} {parts.path.decode()} -> {reply.status} ({result})")
    print(f"  {reply.body}")
    return reply.status == expected


def main() -> int:
    """Run the demo. Return 0 only if every response was the expected one."""
    stop_cleanly_on_signals()
    key = token_hex(32)
    print(f"Starting Postgres {POSTGRES_MAJOR} (owned by process {os.getpid()})")
    with local_postgres() as server, new_database(server) as urls:
        print(f"Migrating as {urls.owner.username}")
        upgrade(urls.owner)
        allow_api_login(urls.superuser)
        print(f"Starting the API as {urls.api.username}, with a random signing key")
        with TemporaryFile("w+") as log:
            try:
                with running_api(urls.api, key, log) as port:
                    signed = signed_headers(bytes.fromhex(key), META, at=SystemClock().now())
                    results = [
                        _show(port, "1. Health, unsigned", HEALTH, [], 200),
                        _show(port, "2. Meta, signed", META, signed, 200),
                        _show(port, "3. Meta, unsigned", META, [], 401),
                        _show(port, "4. Meta, the signed request again", META, signed, 401),
                    ]
            finally:
                log.seek(0)
                print(f"\nThe API's log:\n{log.read()}")
    print("Stopped the API and Postgres, and deleted the data.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
