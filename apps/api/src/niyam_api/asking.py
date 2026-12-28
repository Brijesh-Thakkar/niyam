"""Answers questions in the background, one step at a time (PRD 7.1, ANS-14).

The question is only in the memory of this process. It is never stored and never logged.
"""

import logging
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from threading import Lock
from time import perf_counter

from sqlalchemy import Connection, text

from niyam_answers.answer import Answered, Answerer, Outcome, Step
from niyam_answers.question import Stop, check_question
from niyam_api.answer_cost import most_for_an_answer
from niyam_api.answer_store import (
    Accepted,
    AnswerStore,
    Ask,
    Failure,
    Limit,
    NotRunningError,
    Record,
    Switch,
    switch_is_on,
)
from niyam_api.answer_view import answer_out, record_of
from niyam_api.database import Database
from niyam_api.floor import Floor
from niyam_api.logs import describe_error
from niyam_api.schemas import AnswerOut, ReleaseOut
from niyam_api.states import State
from niyam_api.workers_ai import CallsStoppedError, QuotaUsedUpError, WorkersAi
from niyam_api.workers_ai import Outcome as CallOutcome
from niyam_core.canonical import sha256_of
from niyam_core.clock import IST, Clock
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_core.entities import ENTITIES
from niyam_retrieval.search import Search

ANSWERS = logging.getLogger("niyam.answers")
AT_ONCE = 2
"""The small server has little memory, and a visitor hardly notices the wait."""
LAST_CALL = timedelta(seconds=120)
"""No call starts later than this, so its timeout still ends before the answer is given up."""

type MakeService = Callable[[float], WorkersAi]
"""Makes the way to the models for one question. The number is the most neurons that it may use."""

_RELEASE = text(
    "SELECT o.topic, o.entity, min(o.fetched_at) AS fetched_at FROM instruments o"
    " WHERE EXISTS (SELECT 1 FROM release_items i JOIN paragraph_versions v"
    " USING (paragraph_id, version) WHERE i.release_id = :release"
    " AND (v.instrument_id, v.original_sha256) = (o.instrument_id, o.original_sha256))"
    " GROUP BY o.topic, o.entity ORDER BY o.topic, o.entity"
)


class AskingOffError(Exception):
    """No question is taken now."""


class SwitchedOffError(Exception):
    """The builder turned the model calls off while an answer was being written (SEC-28)."""


class TooLateError(Exception):
    """The answer takes too long, so no other call may start."""


@dataclass(frozen=True)
class Today:
    """What the page shows before a question."""

    release: ReleaseOut | None
    takes_questions: bool
    questions_left: int


class GuardedService:
    """Checks the switch and the time before every single call."""

    def __init__(
        self, service: WorkersAi, store: AnswerStore, clock: Clock, started: datetime
    ) -> None:
        """Use one service for one question."""
        self._service = service
        self._store = store
        self._clock = clock
        self._started = started

    def run(self, model: str, body: Mapping[str, object], max_tokens_out: int = 0) -> CallOutcome:
        """Call a model once, or raise."""
        if not self._store.is_on(Switch.MODEL_CALLS):
            raise SwitchedOffError
        if self._clock.now() - self._started > LAST_CALL:
            raise TooLateError
        return self._service.run(model, body, max_tokens_out)


class Asking:
    """Takes questions, answers them in the background, and shows the result."""

    def __init__(
        self,
        store: AnswerStore,
        database: Database,
        clock: Clock,
        make_service: MakeService,
        floor: Floor | None,
    ) -> None:
        """Without a floor, no question is taken: it decides when to refuse (ADR 0006)."""
        self.store = store
        self._database = database
        self._clock = clock
        self._make_service = make_service
        self._floor = floor
        self._most = most_for_an_answer()
        self._pool = ThreadPoolExecutor(AT_ONCE, thread_name_prefix="answer")
        self._lock = Lock()
        self._search: Search | None = None
        self._fits: dict[str, bool] = {}

    def today(self) -> Today:
        """Say what can be asked now."""
        live = self._database.live_release_model()
        with self._database.transaction() as connection:
            return Today(
                release=_describe(connection, live[0]) if live else None,
                takes_questions=self._open_release(connection, live) is not None,
                questions_left=self.store.questions_left(connection, self._most),
            )

    def ask(self, ask: Ask) -> Accepted | Stop:
        """Accept a question, or say why it must stop. A stopped one leaves nothing behind."""
        live = self._database.live_release_model()
        with self._database.transaction() as connection:
            release = self._open_release(connection, live)
        if release is None or self._floor is None:
            raise AskingOffError
        if stop := check_question(ask.question, ask.entity, is_confirmed=ask.is_confirmed):
            return stop
        accepted = self.store.accept(ask, release, self._most)
        if accepted.is_new and accepted.state is State.QUEUED:
            job = self._pool.submit(
                self._run, accepted.answer_id, ask, release, self._floor.value, self._clock.now()
            )
            job.add_done_callback(partial(self._ended, accepted.answer_id, release))
        return accepted

    def show(self, answer_id: str) -> AnswerOut | None:
        """Return progress or the result, or None if there is no such answer."""
        with self._database.transaction() as connection:
            row = self.store.read(connection, answer_id)
            if row is None:
                return None
            has_rule_text = switch_is_on(connection, Switch.RULE_TEXT)
            return answer_out(connection, row, has_rule_text=has_rule_text)

    def close(self, *, wait: bool = False) -> None:
        """Take no more work. An answer that is cut off has failed after 3 minutes."""
        self._pool.shutdown(wait=wait, cancel_futures=not wait)

    def _open_release(
        self, connection: Connection, live: tuple[str, str | None] | None
    ) -> str | None:
        """Return the live release if questions about it can be answered now."""
        if live is None or self._floor is None or live[1] != EMBEDDING_MODEL:
            return None
        release = live[0]
        if release not in self._fits:
            pieces = connection.scalars(
                text("SELECT piece_sha256 FROM release_pieces WHERE release_id = :release"),
                {"release": release},
            )
            self._fits[release] = sha256_of(sorted(pieces)) == self._floor.pieces_sha256
        is_open = self._fits[release] and all(switch_is_on(connection, one) for one in Switch)
        return release if is_open else None

    def _run(self, answer_id: str, ask: Ask, release: str, floor: float, started: datetime) -> None:
        timer = perf_counter()
        self.store.move(answer_id, State.CHECKING)
        service = self._make_service(self._most)
        guarded = GuardedService(service, self.store, self._clock, started)

        def on_step(step: Step) -> None:
            self.store.move(answer_id, State(step.value))

        def failed(state: State, reason: str) -> tuple[State, str | None, Record]:
            return state, reason, Record(release, neurons=service.neurons, ms=_ms(timer))

        try:
            search = self._live_search(release).with_service(guarded)
            result = Answerer(search, guarded, floor).answer(
                ask.question, ask.entity, ask.as_of, is_confirmed=ask.is_confirmed, on_step=on_step
            )
        except SwitchedOffError:
            state, reason, record = failed(State.FAILED, Failure.SWITCHED_OFF)
        except TooLateError:
            state, reason, record = failed(State.FAILED, Failure.STOPPED)
        except QuotaUsedUpError:
            state, reason, record = failed(State.LIMIT_REACHED, Limit.NEURONS)
        except CallsStoppedError:
            state, reason, record = failed(State.FAILED, Failure.MODELS)
        else:
            if isinstance(result, Stop):  # the same checks let it through a moment ago
                raise RuntimeError("the checks changed their mind")
            state, reason = _state_of(result)
            record = record_of(result, service.neurons, _ms(timer))
        self.store.finish(answer_id, state, reason, record)
        _log(answer_id, release, state=state.value, reason=reason, ms=record.ms)

    def _ended(self, answer_id: str, release: str, job: Future[None]) -> None:
        """Whatever went wrong, the visitor should not wait 3 minutes to hear it."""
        if job.cancelled() or (error := job.exception()) is None:
            return
        _log(answer_id, release, level=logging.ERROR, **describe_error(error))
        if not isinstance(error, NotRunningError):
            self.store.finish(
                answer_id, State.FAILED, Failure.ERROR, Record(release, neurons=self._most)
            )

    def _live_search(self, release: str) -> Search:
        """Read a release into memory the first time that somebody asks about it."""
        with self._lock:
            if self._search is None or self._search.corpus.release != release:
                nothing = self._make_service(0)  # every question brings its own
                self._search = Search(self._database.engine, release, EMBEDDING_MODEL, nothing)
            return self._search


def _state_of(result: Answered) -> tuple[State, str | None]:
    match result.outcome:
        case Outcome.ANSWERED:
            return State.ANSWERED, None
        case Outcome.REFUSED if result.reason:
            return State.REFUSED, result.reason.value
        case _:
            return State.FAILED, Failure.MODELS


def _describe(connection: Connection, release: str) -> ReleaseOut:
    rows = connection.execute(_RELEASE, {"release": release}).all()
    oldest = min(row.fetched_at for row in rows)
    return ReleaseOut(
        release_id=release,
        corpus_date=oldest.astimezone(IST).date(),
        topics=tuple(dict.fromkeys(row.topic for row in rows)),
        entity_types=tuple(
            code for name, code in ENTITIES.items() if any(row.entity == name for row in rows)
        ),
    )


def _ms(started: float) -> int:
    return round((perf_counter() - started) * 1000)


def _log(answer_id: str, release: str, level: int = logging.INFO, **fields: object) -> None:
    ANSWERS.log(
        level,
        "answer",
        extra={"fields": {"answer_id": answer_id, "release": release, **fields}},
    )
