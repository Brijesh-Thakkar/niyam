"""Run the real API against a real Postgres for a moment: `make api-demo`.

It prints four requests and the API's own log, then stops everything, even after a failure.
"""

import http.client
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from secrets import token_hex
from tempfile import TemporaryFile
from types import FrameType

from sqlalchemy import URL

from fake_edge import Headers, signed_headers
from local_postgres import POSTGRES_MAJOR, allow_api_login, local_postgres, new_database
from niyam_api.migrate import upgrade
from niyam_api.signing import RequestParts
from niyam_core.clock import SystemClock

META = RequestParts("GET", b"/api/v1/meta", b"", b"")
HEALTH = RequestParts("GET", b"/healthz", b"", b"")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _request(port: int, parts: RequestParts, headers: Headers) -> tuple[int, str]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        sent = {name.decode(): value.decode() for name, value in headers}
        connection.request(parts.method, parts.path.decode(), headers=sent)
        response = connection.getresponse()
        return response.status, response.read().decode()
    finally:
        connection.close()


@contextmanager
def _running_api(database: URL, key: str) -> Iterator[int]:
    port = _free_port()
    environment = {
        "EDGE_SIGNING_KEY": key,
        "DATABASE_URL": database.render_as_string(hide_password=False),
        "PORT": str(port),
    }
    with TemporaryFile("w+") as log:
        api = subprocess.Popen(
            [sys.executable, "-m", "niyam_api"], env=environment, stdout=log, stderr=log
        )
        try:
            _wait_until_up(api, port)
            yield port
        finally:
            api.terminate()
            try:
                api.wait(timeout=10)
            except subprocess.TimeoutExpired:
                api.kill()
                api.wait()
            log.seek(0)
            print(f"\nThe API's log:\n{log.read()}")


def _wait_until_up(api: subprocess.Popen[bytes], port: int) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if api.poll() is not None:
            raise RuntimeError(f"the API stopped with exit code {api.returncode}")
        try:
            _request(port, HEALTH, [])
        except ConnectionRefusedError:
            time.sleep(0.05)
        else:
            return
    raise RuntimeError("the API didn't start in time")


def _show(port: int, title: str, parts: RequestParts, headers: Headers, expected: int) -> bool:
    status, body = _request(port, parts, headers)
    result = "as expected" if status == expected else f"WRONG, expected {expected}"
    print(f"\n{title}\n  {parts.method} {parts.path.decode()} -> {status} ({result})\n  {body}")
    return status == expected


def _stop(_: int, __: FrameType | None) -> None:
    raise SystemExit("stopped")


def main() -> int:
    """Run the demo. Return 0 only if every response was the expected one."""
    signal.signal(signal.SIGTERM, _stop)  # so that `kill` also runs the clean-up
    key = token_hex(32)
    print(f"Starting Postgres {POSTGRES_MAJOR} (owned by process {os.getpid()})")
    with local_postgres() as server, new_database(server) as urls:
        print(f"Migrating as {urls.owner.username}")
        upgrade(urls.owner)
        allow_api_login(urls.superuser)
        print(f"Starting the API as {urls.api.username}, with a random signing key")
        with _running_api(urls.api, key) as port:
            signed = signed_headers(bytes.fromhex(key), META, at=SystemClock().now())
            results = [
                _show(port, "1. Health, unsigned", HEALTH, [], 200),
                _show(port, "2. Meta, signed", META, signed, 200),
                _show(port, "3. Meta, unsigned", META, [], 401),
                _show(port, "4. Meta, the signed request again", META, signed, 401),
            ]
    print("Stopped the API and Postgres, and deleted the data.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
