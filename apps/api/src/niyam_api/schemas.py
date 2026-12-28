"""What the public routes take and give (SEC-16). The Worker checks the same shapes again."""

from datetime import date
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from niyam_answers.question import Problem
from niyam_api.states import State
from niyam_core.entities import Entity
from niyam_corpus.dates import Status


class StrictModel(BaseModel):
    """Refuses unknown fields and type conversions (SEC-16)."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)


class QuestionIn(StrictModel):
    """A question, as the Worker sends it."""

    # Longer than a question may be, so that a visitor gets the reason and not only an error.
    question: str = Field(max_length=4_000, repr=False)
    entity_type: Entity
    as_of: date = Field(ge=date(2000, 1, 1), le=date(2100, 1, 1))
    is_confirmed: bool
    turnstile_token: str = Field(min_length=1, max_length=2_048, repr=False)
    idempotency_key: UUID


class AcceptedOut(StrictModel):
    """Where to find the answer."""

    answer_id: str
    state: State


class StopOut(StrictModel):
    """Why a question goes no further. Nothing was stored (ANS-02)."""

    problem: Problem
    message: str
    named: tuple[Entity, ...]


class StoppedOut(StrictModel):
    """The body for a question that must stop."""

    stop: StopOut


class ReleaseOut(StrictModel):
    """The live release."""

    release_id: str
    corpus_date: date
    """The day in India on which the oldest of its pages was read from RBI's site."""
    topics: tuple[str, ...]
    entity_types: tuple[Entity, ...]


class Meta(StrictModel):
    """What the site needs to know about the service."""

    service: Literal["niyam-api"] = "niyam-api"
    today_ist: date
    database: Literal["ok"] = "ok"
    release: ReleaseOut | None
    takes_questions: bool
    questions_left_today: int
    is_demo: bool


class Kind(StrEnum):
    """What a piece of a paragraph is."""

    RULE = "rule"
    QUOTE = "quote"
    LEFT_OUT = "left_out"
    """A part that doesn't apply on this day. Its words aren't here."""


class PieceOut(StrictModel):
    """Some of a paragraph's text, word for word."""

    kind: Kind
    text: str


class ParagraphOut(StrictModel):
    """One paragraph, as the database has it (ANS-12)."""

    paragraph_id: str
    version: int
    number: str
    direction: str
    reference: str
    headings: tuple[str, ...]
    status: Status
    starts_on: date | None
    ends_on: date | None
    pieces: tuple[PieceOut, ...] | None
    """None if the rule text is switched off (LAW-05)."""


class ClaimOut(StrictModel):
    """A sentence that a model wrote, and that passed every check."""

    text: str
    paragraphs: tuple[int, ...]
    """Which of the answer's paragraphs support it, counted from 0."""
    changes_on: date | None


class AnswerOut(StrictModel):
    """Progress, and then the result."""

    answer_id: str
    state: State
    reason: str | None
    release_id: str
    entity_type: Entity
    as_of: date
    is_partial: bool
    claims: tuple[ClaimOut, ...]
    conditions: tuple[str, ...]
    checks_passed: tuple[str, ...]
    paragraphs: tuple[ParagraphOut, ...]
    has_rule_text: bool
