"""Keyed hashes of what may not be stored: a visitor's address and a question (SEC-29).

The keys come from the signing key, so the database alone can't say which address or question a hash
belongs to. Each use has a key of its own.
"""

import hashlib
import hmac
from collections.abc import Sequence
from datetime import datetime, timedelta
from ipaddress import IPv6Address, ip_address, ip_network

from niyam_core.canonical import canonical_json


class PrivateHashes:
    """Makes the hashes. During a rotation it also knows those of the previous key."""

    def __init__(self, signing_keys: Sequence[bytes]) -> None:
        """The first key is the current one."""
        self._keys = tuple(signing_keys)

    def visitor(self, address: str, now: datetime) -> list[str]:
        """Return the hashes of this visitor that can be from the last hour. Store the first.

        The key changes every day, so nobody can be followed from one day to the next.
        """
        days = (now.date(), (now - timedelta(hours=1)).date())
        purposes = dict.fromkeys(f"visitor {day.isoformat()}" for day in days)
        return self._all(purposes, _network(address))

    def request(self, *parts: object) -> list[str]:
        """Return the hashes of a request, to see whether another one is the same."""
        return self._all(["request"], canonical_json(parts))

    def _all(self, purposes: Sequence[str] | dict[str, None], text: str) -> list[str]:
        return [
            hmac.digest(
                hmac.digest(key, f"niyam {purpose}".encode(), hashlib.sha256),
                text.encode(errors="surrogatepass"),
                hashlib.sha256,
            ).hex()
            for key in self._keys
            for purpose in purposes
        ]


def _network(address: str) -> str:
    """One household usually has a whole /64 of IPv6 addresses, so it counts as one visitor."""
    found = ip_address(address)
    if isinstance(found, IPv6Address):
        if found.ipv4_mapped:
            return str(found.ipv4_mapped)
        return str(ip_network((found, 64), strict=False))
    return str(found)
