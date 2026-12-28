"""What happens to every request before it reaches a route."""

import logging
from collections.abc import MutableMapping, Sequence
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any
from uuid import uuid4

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from niyam_api.access import needs_signature
from niyam_api.database import Database, DatabaseUnavailableError
from niyam_api.errors import error_response
from niyam_api.logs import REQUESTS, describe_error
from niyam_api.signing import Refusal, RequestParts, SignatureError, verify
from niyam_core.clock import Clock

MAX_BODY_BYTES = 8 * 1024
CONTEXT = "niyam.context"


@dataclass(slots=True)
class RequestContext:
    """Facts about one request, kept for its log line."""

    request_id: str
    refusal: Refusal | None = None
    error: Exception | None = None
    client_ip: str | None = field(default=None, repr=False)
    """The visitor's address, from the signed header. It is never logged (OPS-02)."""


def context_of(scope: MutableMapping[str, Any]) -> RequestContext:
    """Return the context that ``RequestContextMiddleware`` made."""
    context = scope[CONTEXT]
    assert isinstance(context, RequestContext)  # noqa: S101 - for the type checker
    return context


class RequestContextMiddleware:
    """Gives each request an ID and a log line, and turns an unexpected exception into a 500."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app``. This must be the outermost middleware."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one connection."""
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            # There are no websocket routes, and signatures don't cover them.
            await send({"type": "websocket.close", "code": 1008})
            return

        # Always our own ID: one from the caller could put text of their choice in our logs.
        context = RequestContext(request_id=uuid4().hex)
        scope[CONTEXT] = context
        status: int | None = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["x-request-id"] = context.request_id
            await send(message)

        started = perf_counter()
        try:
            await self.app(scope, receive, send_with_id)
        except Exception as error:
            context.error = error
            if status is not None:
                raise  # the response has started, so the server has to cut it off
            await error_response(500, context.request_id)(scope, receive, send_with_id)
        finally:
            _log(scope, context, status, perf_counter() - started)


def _log(scope: Scope, context: RequestContext, status: int | None, seconds: float) -> None:
    # The template, such as /answers/{id}, and never the address that was asked for: a caller can
    # put anything in that. A refused request never reaches a route, so it has no template.
    route = scope.get("route")
    fields: dict[str, object] = {
        "request_id": context.request_id,
        "method": scope["method"] if route else None,
        "route": getattr(route, "path", None),
        "status": status,
        "ms": round(seconds * 1000, 1),
    }
    if context.refusal:
        fields["refusal"] = context.refusal.value
    if context.error:
        fields |= describe_error(context.error)
    level = logging.ERROR if context.error else logging.INFO
    REQUESTS.log(level, "request", extra={"fields": fields})


class SignedRequestMiddleware:
    """Limits the body size, then refuses anything the edge Worker didn't sign (SEC-05, SEC-16)."""

    def __init__(
        self, app: ASGIApp, *, signing_keys: Sequence[bytes], database: Database, clock: Clock
    ) -> None:
        """Wrap ``app``. ``RequestContextMiddleware`` must be outside this one."""
        self.app = app
        self.signing_keys = signing_keys
        self.database = database
        self.clock = clock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one connection."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        context = context_of(scope)
        body = await _read_body(scope, receive)
        if body is None:
            await error_response(413, context.request_id)(scope, receive, send)
            return

        if needs_signature(scope["method"], scope["path"]):
            try:
                await self._check(scope, body)
            except SignatureError as error:
                context.refusal = error.reason
                await error_response(401, context.request_id)(scope, receive, send)
                return
            except DatabaseUnavailableError as error:
                context.error = error
                await error_response(503, context.request_id)(scope, receive, send)
                return

        await self.app(scope, _replay(body, receive), send)

    async def _check(self, scope: Scope, body: bytes) -> None:
        parts = RequestParts(
            method=scope["method"],
            path=scope["raw_path"],
            query=scope["query_string"],
            body=body,
        )
        verified = verify(self.signing_keys, parts, scope["headers"], self.clock)
        # Only a correctly signed request gets this far, so nobody else can use the database.
        is_new = await run_in_threadpool(
            self.database.use_nonce,
            verified.nonce,
            expires_at=verified.nonce_expires_at,
            now=self.clock.now(),
        )
        if not is_new:
            raise SignatureError(Refusal.REPLAYED)
        context_of(scope).client_ip = verified.client_ip


async def _read_body(scope: Scope, receive: Receive) -> bytes | None:
    """Read the whole body, or return None as soon as it is known to be too large."""
    for name, value in scope["headers"]:
        if name == b"content-length" and int(value) > MAX_BODY_BYTES:
            return None
    # The length header can be absent, so count what actually arrives as well.
    body = b""
    more = True
    while more:
        message = await receive()
        body += message.get("body", b"")
        if len(body) > MAX_BODY_BYTES:
            return None
        more = message.get("more_body", False)
    return body


def _replay(body: bytes, receive: Receive) -> Receive:
    """Give the route the body that was already read, then whatever comes after it."""
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if sent:
            return await receive()
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return replay
