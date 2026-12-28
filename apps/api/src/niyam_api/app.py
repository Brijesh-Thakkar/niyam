"""The API application."""

import re
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response

from niyam_answers.question import Stop
from niyam_api.access import undeclared_routes
from niyam_api.answer_store import Ask, KeyReusedError, TokenUsedError
from niyam_api.asking import Asking, AskingOffError
from niyam_api.database import Database, DatabaseUnavailableError
from niyam_api.embedding_model import WrongModelError, check_embedding_model
from niyam_api.errors import Refused, error_response
from niyam_api.middleware import RequestContextMiddleware, SignedRequestMiddleware, context_of
from niyam_api.schemas import (
    AcceptedOut,
    AnswerOut,
    Meta,
    QuestionIn,
    StopOut,
    StoppedOut,
    StrictModel,
)
from niyam_core.clock import Clock, today_ist

ANSWER_ID = re.compile(r"ans_[0-9a-f]{32}")


class Health(StrictModel):
    """The process is running, or the service is ready."""

    status: Literal["ok"] = "ok"


async def question_in(request: Request) -> QuestionIn:
    """Read a question from the exact bytes. A strict schema takes dates only from JSON text."""
    try:
        if request.headers.get("content-type") != "application/json":
            raise ValueError("not JSON")
        return QuestionIn.model_validate_json(await request.body())
    except ValidationError, ValueError:
        # Outside this line nothing is kept of what was sent.
        raise RequestValidationError([]) from None


def create_app(
    *,
    signing_keys: Sequence[bytes],
    database: Database,
    clock: Clock,
    asking: Asking,
    is_demo: bool = False,
) -> FastAPI:
    """Build the app. Raise ``RuntimeError`` if a route has no access rule (SEC-04).

    ``is_demo`` only labels invented rules. The program that uses them isn't in this package.
    """

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        asking.close()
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
        # Somebody opens the page more often than somebody asks, so old rows go here too.
        asking.store.clean()
        today = asking.today()
        return Meta(
            today_ist=today_ist(clock),
            release=today.release,
            takes_questions=today.takes_questions,
            questions_left_today=today.questions_left,
            is_demo=is_demo,
        )

    @app.post("/api/v1/questions", status_code=202, response_model=None)
    def ask(
        request: Request, given: Annotated[QuestionIn, Depends(question_in)]
    ) -> AcceptedOut | JSONResponse:
        client_ip = context_of(request.scope).client_ip
        assert client_ip  # noqa: S101 - every request that gets here was signed
        try:
            taken = asking.ask(
                Ask(
                    idempotency_key=given.idempotency_key,
                    token=given.turnstile_token,
                    client_ip=client_ip,
                    question=given.question,
                    entity=given.entity_type,
                    as_of=given.as_of,
                    is_confirmed=given.is_confirmed,
                )
            )
        except AskingOffError:
            raise Refused("asking_is_off") from None
        except TokenUsedError:
            raise Refused("bot_check_failed") from None
        except KeyReusedError:
            raise Refused("key_reused") from None
        if isinstance(taken, Stop):
            stop = StopOut(problem=taken.problem, message=taken.message, named=taken.named)
            return JSONResponse(StoppedOut(stop=stop).model_dump(mode="json"), status_code=422)
        return AcceptedOut(answer_id=taken.answer_id, state=taken.state)

    @app.get("/api/v1/answers/{answer_id}")
    def answer(answer_id: str) -> AnswerOut:
        found = asking.show(answer_id) if ANSWER_ID.fullmatch(answer_id) else None
        if found is None:
            raise HTTPException(404)
        return found

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> Response:
        return error_response(error.status_code, context_of(request.scope).request_id)

    @app.exception_handler(Refused)
    async def refused(request: Request, error: Refused) -> Response:
        return error_response(error.status, context_of(request.scope).request_id, error)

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
