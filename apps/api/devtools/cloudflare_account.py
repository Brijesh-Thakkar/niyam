"""Asks for the Cloudflare account, for the commands that call Workers AI (SEC-21).

Only the builder runs those commands. The account ID and the token stay hidden, and nothing keeps
them.
"""

import http.client
import re
import ssl

from niyam_api.workers_ai import HOST, TIMEOUT_SECONDS
from private_errors import SafeError
from private_input import ask_hidden


def ask_account() -> tuple[str, str]:
    """Return the account ID and the token."""
    account = ask_hidden("Cloudflare account ID (stays hidden): ")
    if not re.fullmatch(r"[0-9a-f]{32}", account):
        raise SafeError("An account ID has 32 characters, 0 to 9 and a to f.")
    token = ask_hidden("Workers AI token (stays hidden): ")
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", token):
        raise SafeError("That doesn't look like an API token.")
    return account, token


def open_connection(context: ssl.SSLContext) -> http.client.HTTPConnection:
    """Open a new connection to Cloudflare."""
    return http.client.HTTPSConnection(HOST, timeout=TIMEOUT_SECONDS, context=context)
