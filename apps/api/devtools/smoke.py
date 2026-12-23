"""Check the live site from outside: `make smoke SITE=https://... API=https://...`.

It prints statuses and never a key, a signature or a body.
"""

import http.client
import json
import re
import ssl
import sys
import time
from collections.abc import Callable, Mapping
from functools import partial

from addresses import https_origin
from certificates import trusted_certificates
from edge import signing_key
from fake_edge import signed_headers
from http_client import Reply, exchange
from niyam_api.signing import RequestParts
from niyam_core.clock import SystemClock
from private_errors import PrivateErrors, SafeError
from secrets_file import REPOSITORY
from site_demo import META, Checks

# The build writes this file from the Worker's own list of headers (SEC-17).
HEADERS_FILE = REPOSITORY / "apps" / "web" / "dist" / "_headers"
# No such route exists. A changed path gives 401, because the signature no longer matches.
ENCODED_PATH = f"{META}%2F%28smoke%29"
WAKE_SECONDS = 120
SECONDS_BETWEEN_TRIES = 5

type Get = Callable[[str, str, Mapping[str, str]], Reply]


def https_get(context: ssl.SSLContext, origin: str, path: str, headers: Mapping[str, str]) -> Reply:
    """Send one request to a public address, and verify its certificate."""
    host = origin.removeprefix("https://")
    connection = http.client.HTTPSConnection(host, timeout=30, context=context)
    try:
        return exchange(connection, path, {"User-Agent": "niyam-smoke", **headers})
    except (OSError, http.client.HTTPException) as error:
        raise SafeError(f"{origin} didn't answer ({type(error).__name__}).") from None


def expected_headers(text: str) -> dict[str, str]:
    """Read Cloudflare's _headers file. Names are in lower case."""
    pairs = (line.strip().split(": ", 1) for line in text.splitlines() if line.startswith("  "))
    headers = {name.lower(): value for name, value in pairs}
    if "content-security-policy" not in headers:
        raise SafeError("The built page has no list of security headers.")
    return headers


def _error_code(reply: Reply) -> str:
    """Return the server's own word for a problem, and nothing else from the body."""
    try:
        code = json.loads(reply.body)["error"]["code"]
    except ValueError, KeyError, TypeError:
        return "no code"
    return code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,40}", code) else "no code"


def _wait_for_meta(get: Get, site: str, pause: Callable[[float], None]) -> Reply:
    started = time.monotonic()
    while True:
        reply = get(site, META, {})
        waited = time.monotonic() - started
        code = _error_code(reply)
        # While Render wakes the API, it may also send a page that the Worker can't use.
        is_waking = code in {"waking", "bad_gateway"}
        if not is_waking or waited + SECONDS_BETWEEN_TRIES > WAKE_SECONDS:
            return reply
        print(f"         {reply.status} {code} after {waited:.0f} s, trying again", flush=True)
        pause(SECONDS_BETWEEN_TRIES)


def check_site(
    get: Get,
    site: str,
    api: str,
    key: bytes,
    security_headers: Mapping[str, str],
    pause: Callable[[float], None] = time.sleep,
) -> bool:
    """Run every check. Return whether all of them passed."""
    checks = Checks()

    def status(name: str, reply: Reply, expected: int) -> None:
        checks.that(f"{name} -> {reply.status}, expected {expected}", reply.status == expected)

    def headers(reply: Reply) -> None:
        for name, value in security_headers.items():
            checks.that(f"it sends the right {name}", reply.headers.get(name) == value)

    checks.title("1. The page")
    page = get(site, "/", {})
    status("GET /", page, 200)
    headers(page)

    checks.title(f"2. The API through the site (it may need up to {WAKE_SECONDS} seconds to wake)")
    meta = _wait_for_meta(get, site, pause)
    status(f"GET {META}", meta, 200)
    if meta.status != 200:
        print(f"         the Worker's code: {_error_code(meta)}")
    headers(meta)

    checks.title("3. The API directly, unsigned")
    status(f"GET {META}", get(api, META, {}), 401)

    checks.title("4. Routes that the site keeps private")
    for path in ("/readyz", "/api/readyz"):
        status(f"GET {path}", get(site, path, {}), 404)

    checks.title("5. The API directly, signed, with an encoded path")
    parts = RequestParts("GET", ENCODED_PATH.encode(), b"", b"")
    signed = signed_headers(key, parts, at=SystemClock().now())
    reply = get(api, ENCODED_PATH, {name.decode(): value.decode() for name, value in signed})
    status(f"GET {ENCODED_PATH}", reply, 404)
    if reply.status == 401:
        print("         401 means that the path was changed on the way, that this key isn't the")
        print("         API's, or that this computer's clock is wrong.")
    # The API stores the nonce of every signed request, so this one needs the database too.
    if reply.status == 503 and _error_code(reply) == "unavailable":
        print("         The API is awake, but it can't use its database. Compare DATABASE_URL in")
        print('         Render with your file: see "If it doesn\'t start" in the runbook.')
    elif _error_code(meta) == "unavailable":
        print("         The API answered here, so in step 2 the Worker itself refused. Look at its")
        print("         settings and its log in Cloudflare.")
    return checks.all_passed


def main() -> int:
    """Check the site in SITE and the API in API."""
    with PrivateErrors():
        site, api = https_origin("SITE"), https_origin("API")
        key = bytes.fromhex(signing_key())
        security_headers = expected_headers(HEADERS_FILE.read_text())
        context = ssl.create_default_context(cafile=trusted_certificates())
        passed = check_site(partial(https_get, context), site, api, key, security_headers)
    print("\nEvery check passed." if passed else "\nAt least one check is WRONG.")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
