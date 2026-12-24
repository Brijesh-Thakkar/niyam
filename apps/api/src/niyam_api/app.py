"""The API application."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import date
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException
from starlette.responses import Response

from niyam_api.access import undeclared_routes
from niyam_api.database import Database, DatabaseUnavailableError
from niyam_api.embedding_model import WrongModelError, check_embedding_model
from niyam_api.errors import error_response
from niyam_api.middleware import RequestContextMiddleware, SignedRequestMiddleware, context_of
from niyam_core.clock import Clock, today_ist


class StrictModel(BaseModel):
    """Refuses unknown fields and type conversions (SEC-16)."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Health(StrictModel):
    """The process is running, or the service is ready."""

    status: Literal["ok"] = "ok"


class Meta(StrictModel):
    """What the site needs to know about the service."""

    service: Literal["niyam-api"] = "niyam-api"
    today_ist: date
    database: Literal["ok"] = "ok"
    release: None = None  # no corpus exists yet


def create_app(*, signing_keys: Sequence[bytes], database: Database, clock: Clock) -> FastAPI:
    """Build the app. Raise ``RuntimeError`` if a route has no access rule (SEC-04)."""

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        database.close()

    app = FastAPI(
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
        lifespan=lifespan,
        # Off until OPS-01 decides what may be recorded. FastAPI turns it on by default.
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )

    @app.get("/healthz")
    async def healthz() -> Health:
        return Health()

    @app.get("/readyz")
    def readyz() -> Health:
        database.ping()
        # Also here, because a release can go live after the start (RET-04).
        check_embedding_model(database)
        return Health()

    @app.get("/api/v1/meta")
    def meta() -> Meta:
        database.ping()
        return Meta(today_ist=today_ist(clock))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> Response:
        return error_response(error.status_code, context_of(request.scope).request_id)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, _: RequestValidationError) -> Response:
        # FastAPI's own handler repeats the caller's input. This one doesn't.
        return error_response(422, context_of(request.scope).request_id)

    @app.exception_handler(WrongModelError)
    @app.exception_handler(DatabaseUnavailableError)
    async def unavailable(request: Request, error: Exception) -> Response:
        context = context_of(request.scope)
        context.error = error
        return error_response(503, context.request_id)

    if undeclared := undeclared_routes(app.routes):
        raise RuntimeError(f"routes without an access rule: {', '.join(undeclared)}")

    # The last one added is the outermost.
    app.add_middleware(
        SignedRequestMiddleware, signing_keys=signing_keys, database=database, clock=clock
    )
    app.add_middleware(RequestContextMiddleware)
    return app
