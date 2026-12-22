"""Request signing between the edge Worker and this API (SEC-05).

The rules are in contracts/request-signing/README.md. These functions do no I/O. The caller
must also refuse a nonce that was used before, because that needs the database.
"""

import hashlib
import hmac
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from ipaddress import ip_address

from niyam_core.clock import Clock

MIN_KEY_BYTES = 32
MAX_AGE = timedelta(seconds=60)
MAX_AHEAD = timedelta(seconds=5)
# Longer than MAX_AGE, so a nonce can't be deleted between checking a request's age and storing
# its nonce, even if the database is slow or two servers' clocks differ a little.
NONCE_RETENTION = timedelta(seconds=180)

TIMESTAMP_HEADER = b"x-niyam-timestamp"
NONCE_HEADER = b"x-niyam-nonce"
CLIENT_IP_HEADER = b"x-niyam-client-ip"
SIGNATURE_HEADER = b"x-niyam-signature"
SIGNING_HEADERS = (TIMESTAMP_HEADER, NONCE_HEADER, CLIENT_IP_HEADER, SIGNATURE_HEADER)

_TIMESTAMP = re.compile(r"[1-9][0-9]{0,10}")
_NONCE = re.compile(r"[0-9a-f]{32}")
_SIGNATURE = re.compile(r"[0-9a-f]{64}")


class Refusal(StrEnum):
    """Why a request was refused. For the log only, never for the caller."""

    MISSING_HEADER = "missing_header"
    DUPLICATE_HEADER = "duplicate_header"
    MALFORMED_HEADER = "malformed_header"
    EXPIRED = "expired"
    TOO_EARLY = "too_early"
    BAD_SIGNATURE = "bad_signature"
    REPLAYED = "replayed"


class SignatureError(Exception):
    """The request isn't correctly signed."""

    def __init__(self, reason: Refusal) -> None:
        """Keep the reason. The message holds nothing else, so it is safe to log."""
        super().__init__(reason.value)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class RequestParts:
    """The parts of a request that are signed, exactly as they were sent."""

    method: str
    path: bytes
    query: bytes
    body: bytes


@dataclass(frozen=True, slots=True)
class VerifiedRequest:
    """A correctly signed request. Its nonce must still be stored before it is served."""

    client_ip: str
    nonce: str
    nonce_expires_at: datetime


def signed_text(parts: RequestParts, *, client_ip: str, timestamp: int, nonce: str) -> bytes:
    """Return the exact bytes that are signed."""
    fields = [
        parts.method.encode(),
        parts.path,
        parts.query,
        hashlib.sha256(parts.body).hexdigest().encode(),
        client_ip.encode(),
        str(timestamp).encode(),
        nonce.encode(),
    ]
    if any(b"\n" in field for field in fields):
        # Otherwise two different requests could have the same signed text.
        raise ValueError("a signed field contains a line feed")
    return b"\n".join(fields)


def sign(key: bytes, parts: RequestParts, *, client_ip: str, timestamp: int, nonce: str) -> str:
    """Return the signature in lowercase hex."""
    if len(key) < MIN_KEY_BYTES:
        raise ValueError(f"a signing key needs at least {MIN_KEY_BYTES} bytes")
    text = signed_text(parts, client_ip=client_ip, timestamp=timestamp, nonce=nonce)
    return hmac.new(key, text, hashlib.sha256).hexdigest()


def verify(
    keys: Sequence[bytes],
    parts: RequestParts,
    headers: Iterable[tuple[bytes, bytes]],
    clock: Clock,
) -> VerifiedRequest:
    """Check format, time and signature, in that order. Raise ``SignatureError`` on failure."""
    sent = _signing_headers(headers)
    timestamp, nonce, client_ip, signature = _parse(sent)

    signed_at = datetime.fromtimestamp(timestamp, UTC)
    now = clock.now()
    if now - signed_at > MAX_AGE:
        raise SignatureError(Refusal.EXPIRED)
    if signed_at - now > MAX_AHEAD:
        raise SignatureError(Refusal.TOO_EARLY)

    if not _matches_any(keys, parts, client_ip, timestamp, nonce, signature):
        raise SignatureError(Refusal.BAD_SIGNATURE)
    return VerifiedRequest(client_ip, nonce, signed_at + NONCE_RETENTION)


def _signing_headers(headers: Iterable[tuple[bytes, bytes]]) -> dict[bytes, bytes]:
    sent: dict[bytes, bytes] = {}
    for raw_name, value in headers:
        name = raw_name.lower()
        if name not in SIGNING_HEADERS:
            continue
        if name in sent:
            raise SignatureError(Refusal.DUPLICATE_HEADER)
        sent[name] = value
    if len(sent) != len(SIGNING_HEADERS):
        raise SignatureError(Refusal.MISSING_HEADER)
    return sent


def _parse(sent: dict[bytes, bytes]) -> tuple[int, str, str, str]:
    try:
        timestamp, nonce, client_ip, signature = (
            sent[name].decode("ascii") for name in SIGNING_HEADERS
        )
        ip_address(client_ip)
    except ValueError:
        raise SignatureError(Refusal.MALFORMED_HEADER) from None
    well_formed = (
        _TIMESTAMP.fullmatch(timestamp)
        and _NONCE.fullmatch(nonce)
        and _SIGNATURE.fullmatch(signature)
        and "%" not in client_ip  # an IPv6 zone means nothing outside the sender's machine
    )
    if not well_formed:
        raise SignatureError(Refusal.MALFORMED_HEADER)
    return int(timestamp), nonce, client_ip, signature


def _matches_any(
    keys: Sequence[bytes],
    parts: RequestParts,
    client_ip: str,
    timestamp: int,
    nonce: str,
    signature: str,
) -> bool:
    matches = False
    for key in keys:
        try:
            expected = sign(key, parts, client_ip=client_ip, timestamp=timestamp, nonce=nonce)
        except ValueError:
            return False
        # Compare with every key, so the time taken doesn't say which one matched.
        matches |= hmac.compare_digest(expected, signature)
    return matches
