"""Answers a question from beginning to end: checks, search, writer, verifier, support check.

The result is an answer, a refusal or a failure. RBI's words in it always come from the database
(ANS-12). Nothing is stored or logged here.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Protocol

from niyam_answers.chat import (
    CHECKER_MODEL,
    WRITER_MODEL,
    ChatService,
    ModelFailedError,
    Usage,
)
from niyam_answers.exact import Span
from niyam_answers.prompts import PROMPTS
from niyam_answers.question import Stop, check_question
from niyam_answers.rule_text import not_in_force
from niyam_answers.support import Statement, Support, check_support
from niyam_answers.verifier import (
    Checked,
    CheckedClaim,
    Citation,
    Failure,
    Passage,
    Row,
    Verifier,
)
from niyam_answers.writer import Request, Writer
from niyam_core.entities import Entity, entity_name
from niyam_retrieval.corpus import Corpus, Part, Scope, SearchError, in_force
from niyam_retrieval.search import Evidence, Result, Why

NEAREST = 3
"""How many paragraphs a refusal shows."""
SUPPORT = "support"
CHECKS = (*(row.value for row in Row), SUPPORT)
"""A claim is shown only if it passed all of these."""


class Step(StrEnum):
    """What is happening to a question. They come in this order, and never go back."""

    SEARCHING = "searching"
    WRITING = "writing"
    VERIFYING = "verifying"


class Outcome(StrEnum):
    """How a question ended."""

    ANSWERED = "answered"
    REFUSED = "refused"
    FAILED = "failed"
    """Something broke. It is never a guess, and never counts as a refusal."""


class Reason(StrEnum):
    """Why there is a refusal (PRD 7.4)."""

    NOT_COVERED = "not_covered"
    WEAK_EVIDENCE = "weak_evidence"
    CASE_FACTS = "case_facts"
    LEGAL_ADVICE = "legal_advice"


MEANING = {
    Reason.NOT_COVERED: "The rules that Niyam holds don't cover this.",
    Reason.WEAK_EVIDENCE: "Niyam found no paragraph that proves an answer well enough.",
    Reason.CASE_FACTS: "The answer depends on facts about your case.",
    Reason.LEGAL_ADVICE: "This asks for legal advice, which Niyam doesn't give.",
}


@dataclass(frozen=True)
class ShownCitation:
    """A place in a paragraph, as the database has it."""

    paragraph_id: str
    version: int
    quote: str
    start: int
    end: int
    paragraph: str
    changes_on: date | None
    """When a later text starts, or this one ends."""


@dataclass(frozen=True)
class ShownParagraph:
    """A paragraph to show beside the claims, or with a refusal."""

    part: Part
    left_out: tuple[Span, ...]
    """The places in its text that don't apply on this day. They must not be shown."""


@dataclass(frozen=True)
class ShownClaim:
    """A claim that passed every check."""

    text: str
    is_essential: bool
    citations: tuple[ShownCitation, ...]

    @property
    def note(self) -> str:
        """Say when the first of its paragraphs changes, or nothing."""
        days = [one.changes_on for one in self.citations if one.changes_on]
        return f"This changes on {min(days):%d %B %Y}." if days else ""


@dataclass(frozen=True)
class Dropped:
    """A claim or a condition that isn't shown."""

    text: str
    by: str
    reasons: tuple[str, ...]
    checks: tuple[str, ...]
    """Which of ``CHECKS`` failed. Unlike the reasons, this never holds a word of a model."""
    draft: int
    """1 if the writer could still repair it, and 2 for its last try."""


@dataclass
class Answered:
    """The result for one question."""

    outcome: Outcome
    release: str
    entity: Entity
    day: date
    reason: Reason | None = None
    claims: tuple[ShownClaim, ...] = ()
    conditions: tuple[str, ...] = ()
    is_partial: bool = False
    """The writer says that a part of the question isn't covered."""
    nearest: tuple[Evidence, ...] = ()
    """For a refusal: the closest paragraphs."""
    paragraphs: tuple[ShownParagraph, ...] = ()
    """The cited paragraphs, or the closest ones. Only what is in force on this day."""
    evidence: tuple[Evidence, ...] = ()
    best_score: float | None = None
    dropped: list[Dropped] = field(default_factory=list)
    writer_says_missing: str = ""
    """For the builder only. The page never shows it."""
    problem: str = ""
    usage: Usage = field(default_factory=Usage)

    @property
    def models(self) -> dict[str, str]:
        """The two models that may have been asked."""
        return {"writer": WRITER_MODEL, "checker": CHECKER_MODEL}

    @property
    def prompts(self) -> dict[str, str]:
        """The hash of each prompt (PRD 7.5)."""
        return {one.name: one.sha256 for one in PROMPTS}


class Finder(Protocol):
    """The search. ``niyam_retrieval.search.Search`` is the real one."""

    @property
    def corpus(self) -> Corpus:
        """The release that it searches."""

    def find(self, question: str, entity: str, day: date) -> Result:
        """Return the evidence, or raise ``SearchError``."""


class Answerer:
    """Answers questions from one release."""

    def __init__(self, search: Finder, service: ChatService, floor: float | None) -> None:
        """``floor`` is the lowest best score that is answered. None if it isn't fixed yet."""
        self._search = search
        self._service = service
        self._writer = Writer(service)
        self._floor = floor

    def answer(
        self,
        question: str,
        entity: Entity,
        day: date,
        *,
        is_confirmed: bool = False,
        on_step: Callable[[Step], None] = lambda _: None,
    ) -> Answered | Stop:
        """Answer one question, or say why not. ``on_step`` hears what is happening."""
        if stop := check_question(question, entity, is_confirmed=is_confirmed):
            return stop
        result = Answered(Outcome.FAILED, self._search.corpus.release, entity, day)
        try:
            self._answer(question, result, on_step)
        except (SearchError, ModelFailedError) as error:
            result.outcome, result.problem = Outcome.FAILED, str(error)
            result.claims, result.conditions, result.paragraphs = (), (), ()
        return result

    def _answer(self, question: str, result: Answered, on_step: Callable[[Step], None]) -> None:
        name = entity_name(result.entity)
        on_step(Step.SEARCHING)
        scope = in_force(self._search.corpus, name, result.day)
        found = self._search.find(question, name, result.day)
        result.evidence, result.best_score = found.evidence, found.best_score
        is_low = self._floor is not None and (found.best_score or 0.0) < self._floor
        if not found.evidence or found.best_score is None or is_low:
            _refuse(result, Reason.NOT_COVERED, scope)
            return
        on_step(Step.WRITING)
        request = Request(
            question, name, result.day, passages_of(self._search.corpus, found.evidence)
        )
        verifier = Verifier(self._search.corpus, name, result.day)
        checked, missing = self._write(request, verifier, result, on_step)
        result.writer_says_missing = missing
        if not checked.claims:
            _refuse(result, reason_of(missing), scope)
            return
        self._keep(checked, verifier, scope, result)
        result.is_partial = result.outcome is Outcome.ANSWERED and bool(missing)

    def _write(
        self,
        request: Request,
        verifier: Verifier,
        result: Answered,
        on_step: Callable[[Step], None],
    ) -> tuple[Checked, str]:
        """Get a draft, check it, and give the writer one more try if anything fails (ANS-10)."""
        written = self._writer.write(request, result.usage)
        on_step(Step.VERIFYING)  # it stays there, also while the writer tries again
        checked = verifier.check(written.draft, request.passages) if written.draft else None
        if checked is None or not checked.is_good:
            problems = _problems(checked) if checked else [{"problem": written.problem}]
            result.dropped += _dropped(checked, 1) if checked else []
            written = self._writer.again(request, written, problems, result.usage)
            checked = verifier.check(written.draft, request.passages) if written.draft else None
            if checked is None:
                raise ModelFailedError(f"{WRITER_MODEL} gave no usable answer twice")
            result.dropped += _dropped(checked, 2)
        return checked, ((written.draft.missing if written.draft else None) or "").strip()

    def _keep(self, checked: Checked, verifier: Verifier, scope: Scope, result: Answered) -> None:
        """Drop what a check refuses. Refuse if something essential is gone."""
        # If the writer called nothing essential, everything is.
        essential = [one for one in checked.claims if one.is_essential] or list(checked.claims)
        if any(one.failures for one in essential):
            _refuse(result, Reason.WEAK_EVIDENCE, scope)
            return
        passed = [one for one in checked.claims if not one.failures]
        verdicts = check_support(
            self._service, _statements(passed, checked.conditions, verifier), result.usage
        )

        def is_supported(name: str, text: str) -> bool:
            if verdicts[name] is Support.SUPPORTED:
                return True
            said = (verdicts[name].value,)
            result.dropped.append(Dropped(text, "support check", said, (SUPPORT,), 2))
            return False

        conditions = [
            one for at, one in enumerate(checked.conditions) if is_supported(f"condition {at}", one)
        ]
        kept = []
        for at, claim in enumerate(passed):
            if not is_supported(f"claim {at}", claim.text):
                continue
            # The condition that named an exception may be gone now.
            if gone := verifier.exceptions(claim.text, claim.citations, conditions):
                result.dropped.append(_by_verifier(claim.text, gone, 2))
                continue
            kept.append(claim)
        if any(one not in kept for one in essential):
            _refuse(result, Reason.WEAK_EVIDENCE, scope)
            return
        result.outcome = Outcome.ANSWERED
        result.claims = tuple(_shown(one, scope) for one in kept)
        result.conditions = tuple(conditions)
        result.paragraphs = _paragraphs(scope, (at.part for one in kept for at in one.citations))


def passages_of(corpus: Corpus, evidence: Sequence[Evidence]) -> tuple[Passage, ...]:
    """Give the writer the evidence, each paragraph with its version and headings."""
    headings = {(part.paragraph_id, part.version): part.headings for part in corpus.parts.values()}
    return tuple(
        Passage(one.paragraph_id, one.version, headings[one.paragraph_id, one.version], one.text)
        for one in evidence
    )


def reason_of(missing: str) -> Reason:
    """Read the code word at the start of "missing" (ADR 0006). Anything else is weak evidence."""
    word = missing.partition(":")[0].strip().casefold()
    return Reason(word) if word in set(Reason) else Reason.WEAK_EVIDENCE


def _refuse(result: Answered, reason: Reason, scope: Scope) -> None:
    result.outcome, result.reason = Outcome.REFUSED, reason
    result.nearest = tuple(one for one in result.evidence if one.why is Why.FOUND)[:NEAREST]
    parts = (scope.parts.get(one.paragraph_id) for one in result.nearest)
    result.paragraphs = _paragraphs(scope, (part for part in parts if part))


def _paragraphs(scope: Scope, parts: Iterable[Part]) -> tuple[ShownParagraph, ...]:
    different = {part.sha256: part for part in parts}
    return tuple(ShownParagraph(part, not_in_force(scope, part)) for part in different.values())


def _problems(checked: Checked) -> list[dict[str, object]]:
    problems: list[dict[str, object]] = [
        {"claim": one.text, "problems": [failure.reason for failure in one.failures]}
        for one in checked.claims
        if one.failures
    ]
    for text, one in checked.wrong_conditions:
        problems.append({"condition": text, "problems": [one.reason]})
    return problems


def _dropped(checked: Checked, draft: int) -> list[Dropped]:
    dropped = [
        _by_verifier(one.text, one.failures, draft) for one in checked.claims if one.failures
    ]
    dropped += [_by_verifier(text, [one], draft) for text, one in checked.wrong_conditions]
    return dropped


def _by_verifier(text: str, failures: Sequence[Failure], draft: int) -> Dropped:
    reasons = tuple(one.reason for one in failures)
    checks = tuple(dict.fromkeys(one.row.value for one in failures))
    return Dropped(text, "verifier", reasons, checks, draft)


def _statements(
    claims: Sequence[CheckedClaim], conditions: Sequence[str], verifier: Verifier
) -> list[Statement]:
    """Prepare what the checker sees. A condition is compared with the whole quoted paragraphs."""

    def introduction(citations: Sequence[Citation]) -> str:
        return "\n".join(dict.fromkeys(filter(None, map(verifier.introduction, citations))))

    found = [
        Statement(
            f"claim {at}",
            one.text,
            tuple(citation.words for citation in one.citations),
            introduction(one.citations),
        )
        for at, one in enumerate(claims)
    ]
    citations = [citation for one in claims for citation in one.citations]
    whole = tuple(dict.fromkeys(text for one in citations for text in verifier.surroundings(one)))
    return found + [
        Statement(f"condition {at}", text, whole, "") for at, text in enumerate(conditions)
    ]


def _shown(claim: CheckedClaim, scope: Scope) -> ShownClaim:
    citations = tuple(
        ShownCitation(
            one.part.paragraph_id,
            one.part.version,
            one.words,
            one.span.start,
            one.span.end,
            one.part.text,
            scope.changes.get(one.part.paragraph_id),
        )
        for one in claim.citations
    )
    return ShownClaim(claim.text, claim.is_essential, citations)
