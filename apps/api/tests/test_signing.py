"""Tests for request signing (SEC-05). The shared vectors are the contract with the Worker."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from niyam_api.signing import (
    NONCE_RETENTION,
    Refusal,
    RequestParts,
    SignatureError,
    sign,
    signed_text,
    verify,
)
from niyam_core.clock import FixedClock

CONTRACT = Path(__file__).parents[3] / "contracts" / "request-signing" / "vectors.json"
CASES: list[dict[str, Any]] = json.loads(CONTRACT.read_text(encoding="utf-8"))["cases"]
SIGNED_CASES = [case for case in CASES if "signed_text" in case]

KEY = bytes([1, 2] * 16)
OTHER_KEY = bytes([3, 4] * 16)
NOW = datetime(2027, 3, 31, 18, 30, tzinfo=UTC)
TIMESTAMP = int(NOW.timestamp())
NONCE = "00" * 16
CLIENT_IP = "203.0.113.7"
PARTS = RequestParts(method="POST", path=b"/api/v1/questions", query=b"a=1", body=b"{}")


def names(case: dict[str, Any]) -> str:
    return str(case["name"])


def parts_of(case: dict[str, Any]) -> RequestParts:
    request = case["request"]
    return RequestParts(
        method=request["method"],
        path=request["path"].encode(),
        query=request["query"].encode(),
        body=request["body"].encode(),
    )


def headers(
    *, timestamp: int = TIMESTAMP, nonce: str = NONCE, client_ip: str = CLIENT_IP, signature: str
) -> list[tuple[bytes, bytes]]:
    return [
        (b"x-niyam-timestamp", str(timestamp).encode()),
        (b"x-niyam-nonce", nonce.encode()),
        (b"x-niyam-client-ip", client_ip.encode()),
        (b"x-niyam-signature", signature.encode()),
    ]


def signature_of(
    parts: RequestParts = PARTS, *, key: bytes = KEY, timestamp: int = TIMESTAMP
) -> str:
    return sign(key, parts, client_ip=CLIENT_IP, timestamp=timestamp, nonce=NONCE)


def refusal_of(
    parts: RequestParts, sent: list[tuple[bytes, bytes]], *, now: datetime = NOW
) -> Refusal | None:
    try:
        verify([KEY], parts, sent, FixedClock(now))
    except SignatureError as error:
        return error.reason
    return None


def test_the_contract_has_enough_cases() -> None:
    assert len(CASES) >= 8
    assert {case["expected"] for case in CASES} == {"accepted", *Refusal} - {Refusal.REPLAYED}


@pytest.mark.parametrize("case", CASES, ids=names)
def test_verify_follows_the_contract(case: dict[str, Any]) -> None:
    sent = [(name.encode(), value.encode()) for name, value in case["headers"]]
    keys = [bytes.fromhex(key) for key in case["keys_hex"]]
    clock = FixedClock(datetime.fromtimestamp(case["now"], UTC))

    try:
        verify(keys, parts_of(case), sent, clock)
        result = "accepted"
    except SignatureError as error:
        result = error.reason

    assert result == case["expected"]


@pytest.mark.parametrize("case", SIGNED_CASES, ids=names)
def test_sign_follows_the_contract(case: dict[str, Any]) -> None:
    sent = dict(case["headers"])
    signing = {
        "client_ip": sent["X-Niyam-Client-IP"],
        "timestamp": int(sent["X-Niyam-Timestamp"]),
        "nonce": sent["X-Niyam-Nonce"],
    }

    assert signed_text(parts_of(case), **signing) == case["signed_text"].encode()
    key = bytes.fromhex(case["signed_with_hex"])
    assert sign(key, parts_of(case), **signing) == sent["X-Niyam-Signature"]


@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        (timedelta(seconds=-60), None),
        (timedelta(seconds=-61), Refusal.EXPIRED),
        (timedelta(seconds=5), None),
        (timedelta(seconds=6), Refusal.TOO_EARLY),
    ],
    ids=["60 s old", "61 s old", "5 s ahead", "6 s ahead"],
)
def test_time_limits_are_exact(offset: timedelta, expected: Refusal | None) -> None:
    timestamp = int((NOW + offset).timestamp())
    sent = headers(timestamp=timestamp, signature=signature_of(timestamp=timestamp))

    assert refusal_of(PARTS, sent) == expected


def test_time_limits_count_fractions_of_a_second() -> None:
    sent = headers(signature=signature_of())
    limit = NOW + timedelta(seconds=60)

    assert refusal_of(PARTS, sent, now=limit) is None
    assert refusal_of(PARTS, sent, now=limit + timedelta(microseconds=1)) == Refusal.EXPIRED


def test_a_nonce_is_kept_until_well_after_its_request_expires() -> None:
    accepted = verify([KEY], PARTS, headers(signature=signature_of()), FixedClock(NOW))

    assert accepted.nonce == NONCE
    assert accepted.nonce_expires_at == NOW + NONCE_RETENTION
    assert timedelta(seconds=60) < NONCE_RETENTION


@given(
    method=st.sampled_from(["GET", "POST", "PUT", "DELETE"]),
    path=st.binary(max_size=30),
    query=st.binary(max_size=30),
    body=st.binary(max_size=60),
    client_ip=st.ip_addresses().map(str),
    timestamp=st.integers(TIMESTAMP - 60, TIMESTAMP + 5),
    nonce=st.binary(min_size=16, max_size=16).map(bytes.hex),
)
def test_changing_any_signed_value_is_refused(
    method: str, path: bytes, query: bytes, body: bytes, client_ip: str, timestamp: int, nonce: str
) -> None:
    signature = signature_of()
    original = (PARTS, TIMESTAMP, NONCE, CLIENT_IP)
    # Change one value at a time.
    changes = [
        (RequestParts(method, PARTS.path, PARTS.query, PARTS.body), TIMESTAMP, NONCE, CLIENT_IP),
        (RequestParts(PARTS.method, path, PARTS.query, PARTS.body), TIMESTAMP, NONCE, CLIENT_IP),
        (RequestParts(PARTS.method, PARTS.path, query, PARTS.body), TIMESTAMP, NONCE, CLIENT_IP),
        (RequestParts(PARTS.method, PARTS.path, PARTS.query, body), TIMESTAMP, NONCE, CLIENT_IP),
        (PARTS, timestamp, NONCE, CLIENT_IP),
        (PARTS, TIMESTAMP, nonce, CLIENT_IP),
        (PARTS, TIMESTAMP, NONCE, client_ip),
    ]
    for changed in changes:
        parts, sent_timestamp, sent_nonce, sent_ip = changed
        sent = headers(
            timestamp=sent_timestamp, nonce=sent_nonce, client_ip=sent_ip, signature=signature
        )
        expected = None if changed == original else Refusal.BAD_SIGNATURE
        assert refusal_of(parts, sent) == expected


@pytest.mark.parametrize(
    "parts",
    [
        RequestParts("GET", b"/a\nb", b"", b""),
        RequestParts("GET", b"/a", b"b\n", b""),
        RequestParts("GET\n", b"/a", b"", b""),
    ],
    ids=["path", "query", "method"],
)
def test_a_line_feed_cannot_move_text_between_fields(parts: RequestParts) -> None:
    with pytest.raises(ValueError, match="line feed"):
        signature_of(parts)
    assert refusal_of(parts, headers(signature="0" * 64)) == Refusal.BAD_SIGNATURE


@pytest.mark.parametrize(
    "value", [b"\xff", b"fe80::1%eth0", b"203.0.113.7:80", b"", b" 203.0.113.7"]
)
def test_unusual_client_addresses_are_malformed(value: bytes) -> None:
    sent = headers(signature=signature_of())
    sent[2] = (sent[2][0], value)

    assert refusal_of(PARTS, sent) == Refusal.MALFORMED_HEADER


def test_other_headers_are_ignored() -> None:
    sent = [(b"host", b"example.invalid"), *headers(signature=signature_of()), (b"accept", b"*/*")]

    assert refusal_of(PARTS, sent) is None


def test_short_keys_are_refused() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        signature_of(key=KEY[:31])


def test_errors_do_not_contain_the_key_or_signature() -> None:
    signature = signature_of(key=OTHER_KEY)

    with pytest.raises(SignatureError) as caught:
        verify([KEY], PARTS, headers(signature=signature), FixedClock(NOW))

    assert str(caught.value) == "bad_signature"
