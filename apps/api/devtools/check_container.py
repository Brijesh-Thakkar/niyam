"""Check the API's container from outside. The `container` job in CI runs it.

It needs a migrated database in MIGRATION_DATABASE_URL, whose API role can't sign in yet, and the
container's own EDGE_SIGNING_KEY and PORT. It prints no address and no key.
"""

import os
import subprocess
import sys
import time

from fake_edge import signed_headers
from http_client import get
from local_postgres import allow_api_login
from niyam_api.database import connection_url
from niyam_api.signing import RequestParts
from niyam_core.clock import SystemClock

META = "/api/v1/meta"


def _wait_until_up(port: int) -> None:
    deadline = time.monotonic() + 30
    while True:
        try:
            get(port, "/healthz")
        except OSError:
            if time.monotonic() > deadline:
                raise RuntimeError("the container didn't answer in time") from None
            time.sleep(0.2)
        else:
            return


def main(command: list[str]) -> int:
    """Start the container with ``command``, send three requests, and stop it."""
    port, key = int(os.environ["PORT"]), bytes.fromhex(os.environ["EDGE_SIGNING_KEY"])
    allow_api_login(connection_url(os.environ["MIGRATION_DATABASE_URL"]))
    container = subprocess.Popen(command)  # noqa: S603 - the command comes from the CI job
    try:
        _wait_until_up(port)
        parts = RequestParts("GET", META.encode(), b"", b"")
        signed = signed_headers(key, parts, at=SystemClock().now())
        headers = {name.decode(): value.decode() for name, value in signed}
        passed = True
        for title, path, sent, expected in (
            ("health", "/healthz", {}, 200),
            ("signed meta", META, headers, 200),
            ("unsigned meta", META, {}, 401),
        ):
            status = get(port, path, sent).status
            print(f"{title}: {status}, expected {expected}", flush=True)
            passed &= status == expected
        return 0 if passed else 1
    finally:
        container.terminate()  # docker passes this on to the container
        container.wait(timeout=30)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
