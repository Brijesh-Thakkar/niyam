"""A plain HTTP client for programs on this computer. It never uses a proxy."""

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
    port: int, path: str, headers: Mapping[str, str] | None = None, *, method: str = "GET"
) -> Reply:
    """Send one request to 127.0.0.1. The path is sent exactly as given."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        connection.request(method, path, headers=dict(headers or {}))
        response = connection.getresponse()
        return Reply(
            status=response.status,
            headers={name.lower(): value for name, value in response.getheaders()},
            body=response.read().decode(),
        )
    finally:
        connection.close()
