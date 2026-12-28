"""Tests for the app: access, signatures, limits, errors and routes."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI, Request
from sqlalchemy import event
from starlette.responses import StreamingResponse
from starlette.routing import Mount, Route

from fake_edge import Headers, Response, call, signed_headers
from fake_release import fake_asking
from local_postgres import DatabaseUrls
from niyam_api.access import ACCESS_RULES, Access, undeclared_routes
from niyam_api.app import create_app
from niyam_api.database import Database
from niyam_api.middleware import MAX_BODY_BYTES
from niyam_api.signing import RequestParts
from niyam_core.clock import FixedClock

KEY = bytes([1, 2] * 16)
OLD_KEY = bytes([3, 4] * 16)
UNKNOWN_KEY = bytes([5, 6] * 16)
NOW = datetime(2027, 3, 31, 18, 30, tzinfo=UTC)
HEALTH = RequestParts("GET", b"/healthz", b"", b"")
READY = RequestParts("GET", b"/readyz", b"", b"")
META = RequestParts("GET", b"/api/v1/meta", b"", b"")


@pytest.fixture
def running(database: DatabaseUrls) -> Iterator[Database]:
    opened = Database(database.api.render_as_string(hide_password=False))
    yield opened
    opened.close()


@pytest.fixture
def app(running: Database) -> FastAPI:
    """The app with a working database."""
    return create_app(
        signing_keys=[KEY, OLD_KEY],
        database=running,
        clock=FixedClock(NOW),
        asking=fake_asking(running, FixedClock(NOW), KEY),
    )


@pytest.fixture
def stopped() -> Database:
    return Database("postgresql://niyam_api@/niyam?host=/nonexistent")


@pytest.fixture
def app_without_database(stopped: Database) -> FastAPI:
    return create_app(
        signing_keys=[KEY],
        database=stopped,
        clock=FixedClock(NOW),
        asking=fake_asking(stopped, FixedClock(NOW), KEY),
    )


@pytest.fixture
def connections(stopped: Database) -> list[object]:
    """Every attempt to connect to the stopped database."""
    attempts: list[object] = []
    event.listen(stopped._engine, "do_connect", lambda *arguments: attempts.append(arguments))
    return attempts


def send(
    app: FastAPI,
    parts: RequestParts,
    headers: Headers | None = None,
    *,
    chunks: list[bytes] | None = None,
) -> Response:
    """Send one request, correctly signed unless headers are given."""
    if headers is None:
        headers = signed_headers(KEY, parts, at=NOW)
    return asyncio.run(call(app, parts, headers, chunks=chunks))


def without_ids(response: Response) -> tuple[int, dict[str, str], dict[str, object]]:
    """Everything a caller can compare between two responses."""
    headers = {name: value for name, value in response.headers.items() if name != "x-request-id"}
    error = {
        name: value for name, value in response.json()["error"].items() if name != "request_id"
    }
    return response.status, headers, error


# Access rules


def test_every_route_has_an_access_rule(app: FastAPI) -> None:
    assert undeclared_routes(app.routes) == []
    declared = {(method, route.path) for route in app.routes for method in route.methods}  # type: ignore[attr-defined]
    assert declared == set(ACCESS_RULES)


def test_healthz_is_the_only_unsigned_route() -> None:
    unsigned = [route for route, access in ACCESS_RULES.items() if access is Access.UNSIGNED]
    assert unsigned == [("GET", "/healthz")]


def test_a_route_without_a_rule_is_found(app: FastAPI) -> None:
    @app.get("/forgotten")
    def forgotten() -> None: ...

    @app.post("/healthz")
    def other_method() -> None: ...

    assert undeclared_routes(app.routes) == ["GET /forgotten", "POST /healthz"]


def test_routes_that_cannot_have_a_rule_are_found() -> None:
    found = undeclared_routes([Mount("/files", routes=[]), Route("/any", endpoint=FastAPI())])

    assert len(found) == 2
    assert found[1] == "any method /any"


def test_the_app_does_not_start_with_an_undeclared_route(
    monkeypatch: pytest.MonkeyPatch, stopped: Database
) -> None:
    monkeypatch.delitem(ACCESS_RULES, ("GET", "/readyz"))

    with pytest.raises(RuntimeError, match="GET /readyz"):
        create_app(
            signing_keys=[KEY],
            database=stopped,
            clock=FixedClock(NOW),
            asking=fake_asking(stopped, FixedClock(NOW), KEY),
        )


# Routes


def test_healthz_needs_no_signature_and_no_database(
    app_without_database: FastAPI, connections: list[object]
) -> None:
    response = send(app_without_database, HEALTH, [])

    assert (response.status, response.json()) == (200, {"status": "ok"})
    assert connections == []


def test_readyz_answers_when_the_database_does(app: FastAPI) -> None:
    response = send(app, READY)

    assert (response.status, response.json()) == (200, {"status": "ok"})


def test_readyz_refuses_a_release_of_another_model(
    app: FastAPI, running: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(running, "live_release_model", lambda: ("2027.01", "another"))

    response = send(app, READY)

    assert response.status == 503
    assert "another" not in str(response.json())


@pytest.mark.parametrize("parts", [READY, META], ids=["readyz", "meta"])
def test_signed_routes_report_a_stopped_database(
    app_without_database: FastAPI, parts: RequestParts
) -> None:
    response = send(app_without_database, parts)

    assert response.status == 503
    assert response.json()["error"]["code"] == "unavailable"


@pytest.mark.parametrize("parts", [READY, META], ids=["readyz", "meta"])
def test_routes_check_the_database_themselves(
    app: FastAPI, running: Database, monkeypatch: pytest.MonkeyPatch, parts: RequestParts
) -> None:
    # The database stops after the nonce was stored.
    gone = Database("postgresql://u@/n?host=/nonexistent")
    use_nonce = running.use_nonce

    def then_stop(nonce: str, *, expires_at: datetime, now: datetime) -> bool:
        is_new = use_nonce(nonce, expires_at=expires_at, now=now)
        monkeypatch.setattr(running, "_engine", gone._engine)
        return is_new

    monkeypatch.setattr(running, "use_nonce", then_stop)

    assert send(app, parts).status == 503


def test_meta_describes_the_service(app: FastAPI) -> None:
    response = send(app, META)

    assert response.status == 200
    assert response.json() == {
        "service": "niyam-api",
        "today_ist": "2027-04-01",  # 18:30 UTC on 31 March is midnight in India
        "database": "ok",
        "release": None,
        "takes_questions": False,
        "questions_left_today": 16,
        "is_demo": False,
    }


@pytest.mark.parametrize("path", [b"/docs", b"/redoc", b"/openapi.json"])
def test_the_api_description_is_not_served(app: FastAPI, path: bytes) -> None:
    assert send(app, RequestParts("GET", path, b"", b"")).status == 404


def test_no_cors_headers_are_sent(app: FastAPI) -> None:
    headers = [*signed_headers(KEY, META, at=NOW), (b"origin", b"https://example.invalid")]

    response = send(app, META, headers)

    assert response.status == 200
    assert not [name for name in response.headers if name.startswith("access-control")]


# Signatures


def test_an_unsigned_request_never_reaches_the_database(
    app_without_database: FastAPI, connections: list[object]
) -> None:
    good = signed_headers(KEY, META, at=NOW)
    attempts: list[Headers] = [
        [],
        good[:3],
        [*good, good[0]],
        signed_headers(UNKNOWN_KEY, META, at=NOW),
        signed_headers(KEY, READY, at=NOW),
        signed_headers(KEY, META, at=NOW - timedelta(seconds=61)),
        signed_headers(KEY, META, at=NOW + timedelta(seconds=6)),
    ]

    for headers in attempts:
        assert send(app_without_database, META, headers).status == 401
    assert connections == []

    # The same check does see a correctly signed request.
    send(app_without_database, META)
    assert connections != []


def test_the_previous_key_is_accepted(app: FastAPI) -> None:
    assert send(app, META, signed_headers(OLD_KEY, META, at=NOW)).status == 200


def test_a_replay_is_refused_like_any_other_bad_request(app: FastAPI) -> None:
    headers = signed_headers(KEY, META, at=NOW)
    assert send(app, META, headers).status == 200

    replayed = send(app, META, headers)

    unsigned = send(app, META, [])
    unknown_key = send(app, META, signed_headers(UNKNOWN_KEY, META, at=NOW))
    unknown_path = send(app, RequestParts("GET", b"/nothing", b"", b""), [])
    assert replayed.status == 401
    assert without_ids(replayed) == without_ids(unsigned)
    assert without_ids(replayed) == without_ids(unknown_key)
    assert without_ids(replayed) == without_ids(unknown_path)


def test_two_simultaneous_requests_with_one_nonce_give_one_success(app: FastAPI) -> None:
    async def race(headers: Headers) -> list[int]:
        responses = await asyncio.gather(call(app, META, headers), call(app, META, headers))
        return sorted(response.status for response in responses)

    for _ in range(10):
        assert asyncio.run(race(signed_headers(KEY, META, at=NOW))) == [200, 401]


def test_a_changed_query_is_refused(app: FastAPI) -> None:
    headers = signed_headers(KEY, META, at=NOW)

    assert send(app, replace(META, query=b"extra=1"), headers).status == 401


# Limits and errors


@pytest.fixture
def echo(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> RequestParts:
    """A simple route that takes a body."""
    monkeypatch.setitem(ACCESS_RULES, ("POST", "/echo"), Access.SIGNED)

    @app.post("/echo")
    def echo(value: list[int]) -> int:
        return len(value)

    return RequestParts("POST", b"/echo", b"", b"[1,2,3]")


def json_type(headers: Headers) -> Headers:
    return [*headers, (b"content-type", b"application/json")]


def test_the_route_receives_the_body(app: FastAPI, echo: RequestParts) -> None:
    headers = json_type(signed_headers(KEY, echo, at=NOW))

    response = send(app, echo, headers, chunks=[b"[1,", b"2,3", b"]"])

    assert (response.status, response.body) == (200, b"3")


def test_a_body_of_exactly_8_kb_is_accepted(app: FastAPI, echo: RequestParts) -> None:
    parts = replace(echo, body=b"[1]" + b" " * (MAX_BODY_BYTES - 3))

    assert send(app, parts, json_type(signed_headers(KEY, parts, at=NOW))).status == 200


@pytest.mark.parametrize("with_length", [True, False], ids=["with a length", "without a length"])
def test_a_larger_body_is_refused(app: FastAPI, echo: RequestParts, *, with_length: bool) -> None:
    parts = replace(echo, body=b"[1]" + b" " * (MAX_BODY_BYTES - 2))
    headers = json_type(signed_headers(KEY, parts, at=NOW))
    if with_length:
        headers.append((b"content-length", str(len(parts.body)).encode()))

    # Without a length, it arrives in small pieces that are each under the limit.
    pieces = [parts.body[start : start + 1000] for start in range(0, len(parts.body), 1000)]
    response = send(app, parts, headers, chunks=pieces)

    assert response.status == 413
    assert response.json()["error"]["code"] == "too_large"


def test_an_announced_large_body_is_refused_before_it_is_read(app: FastAPI) -> None:
    response = send(app, HEALTH, [(b"content-length", b"8193")], chunks=[b""])

    assert response.status == 413


def test_invalid_input_is_not_repeated(app: FastAPI, echo: RequestParts) -> None:
    parts = replace(echo, body=b'["my-private-text"]')

    response = send(app, parts, json_type(signed_headers(KEY, parts, at=NOW)))

    assert response.status == 422
    assert b"my-private-text" not in response.body


def test_an_unexpected_error_shows_only_a_request_id(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(ACCESS_RULES, ("GET", "/broken"), Access.SIGNED)

    @app.get("/broken")
    def broken() -> None:
        raise RuntimeError("password is hunter2")

    response = send(app, RequestParts("GET", b"/broken", b"", b""))

    assert response.status == 500
    assert set(response.json()["error"]) == {"code", "message", "request_id"}
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
    assert b"hunter2" not in response.body


def test_other_client_errors_use_the_same_shape(app: FastAPI) -> None:
    wrong_method = send(app, replace(META, method="DELETE"))

    assert wrong_method.status == 405
    assert wrong_method.json()["error"]["code"] == "method_not_allowed"


def test_the_callers_request_id_is_ignored(app: FastAPI) -> None:
    first = send(app, HEALTH, [(b"x-request-id", b"chosen")])
    second = send(app, HEALTH, [])

    assert "chosen" not in first.headers["x-request-id"]
    assert first.headers["x-request-id"] != second.headers["x-request-id"]


def test_an_error_after_the_response_started_is_not_hidden(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(ACCESS_RULES, ("GET", "/partial"), Access.SIGNED)

    async def pieces() -> AsyncIterator[bytes]:
        yield b"start"
        raise RuntimeError("stopped halfway")

    @app.get("/partial")
    async def partial() -> StreamingResponse:
        return StreamingResponse(pieces())

    # The server must see the error, so it cuts the connection instead of ending it normally.
    with pytest.raises(RuntimeError, match="stopped halfway"):
        send(app, RequestParts("GET", b"/partial", b"", b""))


def test_a_route_can_see_that_the_caller_left(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(ACCESS_RULES, ("GET", "/left"), Access.SIGNED)

    @app.get("/left")
    async def left(request: Request) -> bool:
        await request.body()
        return await request.is_disconnected()

    assert send(app, RequestParts("GET", b"/left", b"", b"")).json() is True


def test_shutdown_closes_the_database(app: FastAPI, running: Database) -> None:
    messages = [{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}]
    running.ping()
    assert running._engine.pool.checkedin() == 1  # type: ignore[attr-defined]

    async def run() -> None:
        async def receive() -> dict[str, str]:
            return messages.pop(0)

        async def send(_: object) -> None: ...

        await app({"type": "lifespan", "asgi": {"version": "3.0"}, "state": {}}, receive, send)

    asyncio.run(run())

    assert running._engine.pool.checkedin() == 0  # type: ignore[attr-defined]


def test_a_websocket_is_closed(app: FastAPI) -> None:
    sent = []

    async def connect() -> None:
        async def receive() -> dict[str, str]:
            return {"type": "websocket.connect"}

        async def send(message: object) -> None:
            sent.append(message)

        await app({"type": "websocket", "path": "/api/v1/meta", "headers": []}, receive, send)

    asyncio.run(connect())

    assert sent == [{"type": "websocket.close", "code": 1008}]
