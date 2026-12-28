"""A plain HTTP client that sends a path exactly as given. It never uses a proxy."""

import http.client
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Reply:
    """What a server sent back. Header names are in lower case."""

    status: int
    headers: dict[str, str]
    body: str


def get(
    port: int,
    path: str,
    headers: Mapping[str, str] | None = None,
    *,
    method: str = "GET",
    body: bytes | None = None,
) -> Reply:
    """Send one request to 127.0.0.1. The path is sent exactly as given."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    return exchange(connection, path, headers, method=method, body=body)


def exchange(
    connection: http.client.HTTPConnection,
    path: str,
    headers: Mapping[str, str] | None = None,
    *,
    method: str = "GET",
    body: bytes | None = None,
) -> Reply:
    """Send one request on this connection, then close it."""
    try:
        connection.request(method, path, body=body, headers=dict(headers or {}))
        response = connection.getresponse()
        return Reply(
            status=response.status,
            headers={name.lower(): value for name, value in response.getheaders()},
            body=response.read().decode(errors="replace"),
        )
    finally:
        connection.close()
