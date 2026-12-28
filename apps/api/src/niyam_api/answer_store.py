"""Keeps answers and counts what they use, in Postgres (ANS-14, SEC-26 to SEC-29).

Every limit is checked and counted in the transaction that accepts a question. One lock makes those
transactions wait for each other, so two questions can't both take the last place.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from math import ceil
from secrets import token_hex
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from niyam_api.database import Database
from niyam_api.private_hashes import PrivateHashes
from niyam_api.states import FINAL, State, before
from niyam_core.clock import Clock
from niyam_core.entities import Entity

VISITOR_QUESTIONS_AN_HOUR = 5
QUESTIONS_A_DAY = 40
NEURONS_A_DAY = 8_000
"""Cloudflare gives 10,000. The rest is for the builder's own commands."""
MOST_AGE = timedelta(minutes=3)
"""Render can stop the process at any time. After this, an unfinished answer has failed."""
KEEP_ANSWERS = timedelta(days=30)
KEEP_VISITORS = timedelta(days=1)
_LOCK = 7_305_126  # any fixed number that nothing else uses
_UNFINISHED = [one.value for one in State if one not in FINAL]


class Switch(StrEnum):
    """What the builder can turn off with `make switch`."""

    MODEL_CALLS = "model_calls"
    RULE_TEXT = "rule_text"


class Limit(StrEnum):
    """Which limit was reached."""

    VISITOR = "visitor_hour"
    DAY = "questions_day"
    NEURONS = "neurons_day"


class Failure(StrEnum):
    """Why an answer failed."""

    STOPPED = "stopped"
    """The process was stopped, or it took too long."""
    MODELS = "models"
    SWITCHED_OFF = "switched_off"
    ERROR = "error"


class TokenUsedError(Exception):
    """This Turnstile token came before, with another question (SEC-27)."""


class KeyReusedError(Exception):
    """This idempotency key came before, with another question."""


class NotRunningError(Exception):
    """The answer isn't running any more, so nothing may be added to it."""


@dataclass(frozen=True)
class Ask:
    """What a visitor sent. It is never stored or logged as it is."""

    idempotency_key: UUID
    token: str = field(repr=False)
    client_ip: str = field(repr=False)
    question: str = field(repr=False)
    entity: Entity
    as_of: date
    is_confirmed: bool


@dataclass(frozen=True)
class Accepted:
    """The answer that a visitor can ask for."""

    answer_id: str
    state: State
    is_new: bool


@dataclass(frozen=True)
class Record:
    """What is kept of a finished answer. It has no question, and no text of a rule."""

    release: str
    shown: Mapping[str, object] | None = None
    evidence: list[str] = field(default_factory=list)
    checks: Mapping[str, object] = field(default_factory=dict)
    models: Mapping[str, str] = field(default_factory=dict)
    prompts: Mapping[str, str] = field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    neurons: float = 0.0
    ms: int = 0


class AnswerStore:
    """The answers in one database, as the API's role."""

    def __init__(self, database: Database, clock: Clock, hashes: PrivateHashes) -> None:
        """Nothing is read or written yet."""
        self._database = database
        self._clock = clock
        self._hashes = hashes

    def accept(self, ask: Ask, release: str, most_neurons: float) -> Accepted:
        """Check every limit and count the question, in one transaction (SEC-26).

        ``most_neurons`` is the most that the answer can use. It is counted now, and corrected when
        the answer is finished. The same request again gives the same answer, and counts once.
        """
        now, reserved = self._clock.now(), ceil(most_neurons)
        requests = self._hashes.request(
            ask.question, ask.entity.value, ask.as_of.isoformat(), ask.is_confirmed
        )
        with self._database.transaction() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": _LOCK})
            _clean(connection, now)
            known = connection.execute(
                text(
                    "SELECT answer_id, state, request_hmac FROM answers"
                    " WHERE idempotency_key = :key"
                ),
                {"key": ask.idempotency_key},
            ).one_or_none()
            if known:
                if known.request_hmac not in requests:
                    raise KeyReusedError
                return Accepted(known.answer_id, State(known.state), is_new=False)
            _use_token(connection, ask.token, now)
            visitors = self._hashes.visitor(ask.client_ip, now)
            limit = _limit(connection, visitors, now, reserved)
            answer_id = f"ans_{token_hex(16)}"
            connection.execute(
                text(
                    "INSERT INTO answers (answer_id, idempotency_key, request_hmac, entity, as_of,"
                    " release_id, created_at, neurons_reserved, state, reason, finished_at)"
                    " VALUES (:id, :key, :hmac, :entity, :as_of, :release, :now, :reserved,"
                    " :state, :reason, :finished)"
                ),
                {
                    "id": answer_id,
                    "key": ask.idempotency_key,
                    "hmac": requests[0],
                    "entity": ask.entity.value,
                    "as_of": ask.as_of,
                    "release": release,
                    "now": now,
                    "reserved": 0 if limit else reserved,
                    "state": (State.LIMIT_REACHED if limit else State.QUEUED).value,
                    "reason": limit.value if limit else None,
                    "finished": now if limit else None,
                },
            )
            if limit:
                return Accepted(answer_id, State.LIMIT_REACHED, is_new=True)
            connection.execute(
                text("INSERT INTO recent_visitors VALUES (:visitor, :now)"),
                {"visitor": visitors[0], "now": now},
            )
            connection.execute(
                text(
                    "UPDATE daily_use SET questions = questions + 1, neurons = neurons + :reserved"
                    " WHERE day = :day"
                ),
                {"reserved": reserved, "day": now.date()},
            )
        return Accepted(answer_id, State.QUEUED, is_new=True)

    def move(self, answer_id: str, state: State) -> None:
        """Note the next step. Raise ``NotRunningError`` if it may not follow the last one."""
        with self._database.transaction() as connection:
            moved = connection.execute(
                text(
                    "UPDATE answers SET state = :state WHERE answer_id = :id"
                    " AND state = ANY(:before) AND created_at > :oldest"
                ),
                {
                    "state": state.value,
                    "id": answer_id,
                    "before": before(state),
                    "oldest": self._clock.now() - MOST_AGE,
                },
            )
        if moved.rowcount != 1:
            raise NotRunningError

    def finish(self, answer_id: str, state: State, reason: str | None, record: Record) -> None:
        """Keep the result, and count the neurons that it really used."""
        now = self._clock.now()
        values = {
            "id": answer_id,
            "before": before(state),
            "oldest": now - MOST_AGE,
            "state": state.value,
            "reason": reason,
            "now": now,
            "release": record.release,
            "shown": _json(record.shown) if record.shown is not None else None,
            "evidence": _json(record.evidence),
            "checks": _json(record.checks),
            "models": _json(record.models),
            "prompts": _json(record.prompts),
            "tokens_in": record.tokens_in,
            "tokens_out": record.tokens_out,
            "neurons": record.neurons,
            "ms": record.ms,
        }
        with self._database.transaction() as connection:
            done = connection.execute(
                text(
                    "UPDATE answers SET state = :state, reason = :reason, finished_at = :now,"
                    " release_id = :release, shown = CAST(:shown AS jsonb),"
                    " evidence = CAST(:evidence AS jsonb), checks = CAST(:checks AS jsonb),"
                    " models = CAST(:models AS jsonb), prompts = CAST(:prompts AS jsonb),"
                    " tokens_in = :tokens_in, tokens_out = :tokens_out, neurons = :neurons,"
                    " ms = :ms WHERE answer_id = :id AND state = ANY(:before)"
                    " AND created_at > :oldest RETURNING created_at, neurons_reserved"
                ),
                values,
            ).one_or_none()
            if done is None:
                raise NotRunningError
            connection.execute(
                text(
                    "UPDATE daily_use SET neurons = greatest(0, neurons + :change) WHERE day = :day"
                ),
                {
                    "change": ceil(record.neurons) - done.neurons_reserved,
                    "day": done.created_at.astimezone(UTC).date(),
                },
            )

    def read(self, connection: Connection, answer_id: str) -> dict[str, Any] | None:
        """Return an answer, or None. One that stopped halfway has failed by now."""
        now = self._clock.now()
        _fail_the_stopped(connection, now, answer_id)
        row = connection.execute(
            text(
                "SELECT answer_id, state, reason, entity, as_of, release_id, shown, checks"
                " FROM answers WHERE answer_id = :id AND created_at > :oldest"
            ),
            {"id": answer_id, "oldest": now - KEEP_ANSWERS},
        ).one_or_none()
        return dict(row._mapping) if row else None

    def clean(self) -> None:
        """Delete what is too old, unless another request is doing that right now."""
        with self._database.transaction() as connection:
            free = text("SELECT pg_try_advisory_xact_lock(:lock)")
            if connection.scalar(free, {"lock": _LOCK}):
                _clean(connection, self._clock.now())

    def questions_left(self, connection: Connection, most_neurons: float) -> int:
        """Return how many more questions can be asked today, by everyone together."""
        row = connection.execute(
            text("SELECT questions, neurons FROM daily_use WHERE day = :day"),
            {"day": self._clock.now().date()},
        ).one_or_none()
        questions, neurons = (row.questions, row.neurons) if row else (0, 0)
        by_neurons = (NEURONS_A_DAY - neurons) // ceil(most_neurons)
        return max(0, min(QUESTIONS_A_DAY - questions, by_neurons))

    def is_on(self, switch: Switch) -> bool:
        """Read a switch. Nothing remembers it, so a change works at once (SEC-28, LAW-05)."""
        with self._database.transaction() as connection:
            return switch_is_on(connection, switch)


def switch_is_on(connection: Connection, switch: Switch) -> bool:
    """Read a switch in a transaction. One that is missing is off."""
    query = text("SELECT is_on FROM switches WHERE name = :name")
    return connection.scalar(query, {"name": switch.value}) is True


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _use_token(connection: Connection, token: str, now: datetime) -> None:
    used = connection.execute(
        text("INSERT INTO used_tokens VALUES (:token, :now) ON CONFLICT DO NOTHING"),
        {"token": hashlib.sha256(token.encode()).hexdigest(), "now": now},
    )
    if used.rowcount != 1:
        raise TokenUsedError


def _limit(
    connection: Connection, visitors: list[str], now: datetime, reserved: int
) -> Limit | None:
    """Return the limit that this question would pass, or None."""
    asked = connection.scalar(
        text(
            "SELECT count(*) FROM recent_visitors"
            " WHERE visitor_hmac = ANY(:visitors) AND asked_at > :hour_ago"
        ),
        {"visitors": visitors, "hour_ago": now - timedelta(hours=1)},
    )
    if (asked or 0) >= VISITOR_QUESTIONS_AN_HOUR:
        return Limit.VISITOR
    day = {"day": now.date()}
    connection.execute(
        text("INSERT INTO daily_use VALUES (:day, 0, 0) ON CONFLICT DO NOTHING"), day
    )
    today = connection.execute(
        text("SELECT questions, neurons FROM daily_use WHERE day = :day"), day
    ).one()
    if today.questions >= QUESTIONS_A_DAY:
        return Limit.DAY
    return Limit.NEURONS if today.neurons + reserved > NEURONS_A_DAY else None


def _fail_the_stopped(connection: Connection, now: datetime, only: str | None = None) -> None:
    """Their neurons stay counted at the highest estimate, because nobody knows the real number."""
    connection.execute(
        text(
            "UPDATE answers SET state = 'failed', reason = :reason, finished_at = :now"
            " WHERE state = ANY(:unfinished) AND created_at <= :oldest"
            " AND answer_id = coalesce(:only, answer_id)"
        ),
        {
            "only": only,
            "reason": Failure.STOPPED.value,
            "now": now,
            "unfinished": _UNFINISHED,
            "oldest": now - MOST_AGE,
        },
    )


def _clean(connection: Connection, now: datetime) -> None:
    _fail_the_stopped(connection, now)
    connection.execute(
        text("DELETE FROM answers WHERE created_at <= :oldest"), {"oldest": now - KEEP_ANSWERS}
    )
    oldest = {"oldest": now - KEEP_VISITORS}
    connection.execute(text("DELETE FROM recent_visitors WHERE asked_at <= :oldest"), oldest)
    connection.execute(text("DELETE FROM used_tokens WHERE used_at <= :oldest"), oldest)
