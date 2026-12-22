"""Checks the public addresses that the deployment commands are given."""

import os
import re

from private_errors import SafeError

# One label at least, then a final one of letters only, so an IP address isn't accepted.
_ORIGIN = re.compile(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")


def https_origin(name: str) -> str:
    """Return the address in this variable: https, a host in lower case, and nothing after it."""
    value = os.environ.get(name, "")
    if len(value) > 200 or not _ORIGIN.fullmatch(value):
        raise SafeError(f"{name} must look like https://name.example.com, with nothing after it.")
    return value
