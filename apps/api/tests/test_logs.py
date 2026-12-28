"""Tests for the logs: what they hold, and what they must never hold (OPS-02)."""

import asyncio
import io
import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI

from fake_edge import CLIENT_IP, Headers, call, signed_headers
from fake_release import fake_asking
from local_postgres import DatabaseUrls
from niyam_api.access import ACCESS_RULES, Access
from niyam_api.app import create_app
from niyam_api.database import Database
from niyam_api.logs import configure_logging
from niyam_api.signing import RequestParts
from niyam_core.clock import FixedClock

KEY = bytes([1, 2] * 16)
NOW = datetime(2027, 3, 31, 18, 30, tzinfo=UTC)
META = RequestParts("GET", b"/api/v1/meta", b"q=my-private-query", b"my-private-body")


@pytest.fixture
def output() -> Iterator[io.StringIO]:
    """Everything logged during the test."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    # basicConfig(force=True) closes the handlers it removes, so take pytest's out first.
    root.handlers.clear()
    stream = io.StringIO()
    configure_logging(stream)
    yield stream
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def app(database: DatabaseUrls) -> Iterator[FastAPI]:
    opened = Database(database.api.render_as_string(hide_password=False))
    yield create_app(
        signing_keys=[KEY],
        database=opened,
        clock=FixedClock(NOW),
        asking=fake_asking(opened, FixedClock(NOW), KEY),
    )
    opened.close()


def lines(output: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in output.getvalue().splitlines()]


def send(app: FastAPI, parts: RequestParts, headers: Headers | None = None) -> str:
    """Send one request and return its ID."""
    headers = signed_headers(KEY, parts, at=NOW) if headers is None else headers
    return asyncio.run(call(app, parts, headers)).headers["x-request-id"]


def test_a_request_is_logged_with_its_route_and_time(app: FastAPI, output: io.StringIO) -> None:
    request_id = send(app, META)

    (line,) = lines(output)
    assert line.pop("ms") >= 0
    assert datetime.fromisoformat(line.pop("time")).utcoffset() is not None
    assert line == {
        "level": "info",
        "event": "request",
        "request_id": request_id,
        "method": "GET",
        "route": "/api/v1/meta",
        "status": 200,
    }


def test_the_reason_for_a_refusal_is_logged(app: FastAPI, output: io.StringIO) -> None:
    headers = signed_headers(KEY, META, at=NOW)
    send(app, META, headers)
    send(app, META, headers)
    send(app, META, [])

    refusals = [(line["status"], line.get("refusal")) for line in lines(output)]
    assert refusals == [(200, None), (401, "replayed"), (401, "missing_header")]


def test_logs_hold_nothing_private(
    app: FastAPI, output: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(ACCESS_RULES, ("GET", "/broken/{value}"), Access.SIGNED)

    @app.get("/broken/{value}")
    def broken(value: str) -> None:
        raise RuntimeError(f"my-private-error {value}")

    path = RequestParts("GET", b"/broken/my-private-path", META.query, META.body)
    unknown = RequestParts("GET", b"/my-private-path", META.query, META.body)
    sent: list[Headers] = []
    for parts in (META, path, unknown):
        headers = signed_headers(KEY, parts, at=NOW)
        sent.append(headers)
        send(app, parts, headers)
        send(app, parts, headers)  # a replay, so the refusal path is covered as well

    text = output.getvalue()
    assert len(lines(output)) == 6
    assert "RuntimeError" in text
    assert "/broken/{value}" in text
    assert "my-private" not in text
    assert KEY.hex() not in text
    assert CLIENT_IP not in text
    for headers in sent:
        values = dict(headers)
        assert values[b"x-niyam-signature"].decode() not in text
        assert values[b"x-niyam-nonce"].decode() not in text


def test_a_stopped_database_is_logged_without_its_address(output: io.StringIO) -> None:
    stopped = Database("postgresql://niyam_api:hunter2@/niyam?host=/nonexistent/private-host")
    app = create_app(
        signing_keys=[KEY],
        database=stopped,
        clock=FixedClock(NOW),
        asking=fake_asking(stopped, FixedClock(NOW), KEY),
    )

    send(app, META)

    (line,) = lines(output)
    assert (line["level"], line["status"]) == ("error", 503)
    assert (line["error"], line["error_cause"]) == ("DatabaseUnavailableError", "OperationalError")
    assert "hunter2" not in output.getvalue()
    assert "private-host" not in output.getvalue()


def test_the_servers_own_logs_are_json_without_error_text(output: io.StringIO) -> None:
    try:
        raise RuntimeError("my-private-error")
    except RuntimeError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application")
    logging.getLogger("uvicorn.access").info("GET /api/v1/meta?q=my-private-query")

    (line,) = lines(output)
    assert line["event"] == "Exception in ASGI application"
    assert line["error"] == "RuntimeError"
    assert "my-private" not in output.getvalue()
