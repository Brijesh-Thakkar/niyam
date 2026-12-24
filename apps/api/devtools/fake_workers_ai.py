"""Stands in for the connection to Cloudflare in tests. Nothing reaches the internet."""

import http.client
import json
from collections.abc import Mapping
from typing import cast

from fake_models import fake_result


class FakeAnswer:
    """What ``getresponse`` returns."""

    def __init__(self, status: int, content: bytes) -> None:
        """Keep both."""
        self.status = status
        self._content = content

    def read(self, _: int) -> bytes:
        """Return everything."""
        return self._content


class FakeCloudflare:
    """Answers with the fake models. After ``works_for`` calls it refuses everything."""

    def __init__(self, works_for: int = 10_000) -> None:
        """No call was made yet."""
        self.works_for = works_for
        self.asked: list[str] = []
        self._answer = FakeAnswer(500, b"")

    def connect(self, _: object = None) -> http.client.HTTPConnection:
        """Open a connection, as ``open_connection`` does."""
        return cast("http.client.HTTPConnection", self)

    def request(self, _: str, path: str, body: bytes, headers: Mapping[str, str]) -> None:
        """Take one call."""
        model = path.partition("/ai/run/")[2]
        self.asked.append(model)
        if len(self.asked) > self.works_for or "Authorization" not in headers:
            self._answer = FakeAnswer(500, b"{}")
            return
        reply = {"success": True, "errors": [], "result": fake_result(model, json.loads(body))}
        self._answer = FakeAnswer(200, json.dumps(reply).encode())

    def getresponse(self) -> FakeAnswer:
        """Answer the call."""
        return self._answer

    def close(self) -> None:
        """Nothing is open."""
