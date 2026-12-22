"""Stands in for the edge Worker: signs requests, and calls the app directly without a network."""

from collections.abc import MutableMapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from json import loads
from secrets import token_hex
from typing import Any

from starlette.types import ASGIApp

from niyam_api.signing import RequestParts, sign

CLIENT_IP = "203.0.113.7"
Headers = list[tuple[bytes, bytes]]


def signed_headers(key: bytes, parts: RequestParts, *, at: datetime) -> Headers:
    """Return the four signing headers, with a new nonce."""
    timestamp, nonce = int(at.timestamp()), token_hex(16)
    signature = sign(key, parts, client_ip=CLIENT_IP, timestamp=timestamp, nonce=nonce)
    return [
        (b"x-niyam-timestamp", str(timestamp).encode()),
        (b"x-niyam-nonce", nonce.encode()),
        (b"x-niyam-client-ip", CLIENT_IP.encode()),
        (b"x-niyam-signature", signature.encode()),
    ]


@dataclass(frozen=True)
class Response:
    """What the app sent back."""

    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:  # noqa: ANN401 - JSON can be anything
        """Parse the body."""
        return loads(self.body)


async def call(
    app: ASGIApp, parts: RequestParts, headers: Headers, *, chunks: Sequence[bytes] | None = None
) -> Response:
    """Send one request. ``chunks`` sends the body in pieces, as a request without a length does."""
    pieces = [parts.body] if chunks is None else list(chunks)
    messages: list[dict[str, Any]] = [
        {"type": "http.request", "body": piece, "more_body": index < len(pieces) - 1}
        for index, piece in enumerate(pieces)
    ]
    sent: list[MutableMapping[str, Any]] = []

    async def receive() -> MutableMapping[str, Any]:
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": parts.method,
        "scheme": "http",
        "path": parts.path.decode(),
        "raw_path": parts.path,
        "query_string": parts.query,
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 8000),
    }
    await app(scope, receive, send)
    start = sent[0]
    return Response(
        status=start["status"],
        headers={name.decode(): value.decode() for name, value in start["headers"]},
        body=b"".join(message.get("body", b"") for message in sent[1:]),
    )
