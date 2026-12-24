"""Scores answers in code (PRD 10.2). No language model judges anything here.

Every result is a count, such as 20 of 28. A percentage never stands alone.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import NamedTuple, Self

from pydantic import BaseModel, ConfigDict, model_validator

from niyam_corpus.dates import Status, status
from niyam_evals.questions import Question, Reason, Rules

EVIDENCE = 8
"""How many of the pieces that a model was given count: the 8 of Recall@8."""


class Outcome(StrEnum):
    """What a system did with a question."""

    ANSWERED = "answered"
    REFUSED = "refused"
    FAILED = "failed"
    """No usable output: an error, or an answer that was cut off. It is never a refusal."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Citation(_Strict):
    """A version of a paragraph."""

    paragraph_id: str
    version: int


class Claim(_Strict):
    """One sentence of an answer."""

    text: str
    citations: tuple[Citation, ...] = ()
    is_unsupported: bool = False
    """The verifier or a person found that its citations don't support it."""


class Answer(_Strict):
    """What a system gave for one question."""

    question_id: str
    outcome: Outcome
    claims: tuple[Claim, ...] = ()
    evidence: tuple[Citation, ...] = ()
    """What the model was given, the best piece first."""

    @model_validator(mode="after")
    def _only_an_answer_has_claims(self) -> Self:
        if (self.outcome is Outcome.ANSWERED) != bool(self.claims):
            raise ValueError("an answer, and only an answer, has claims")
        return self


class Count(NamedTuple):
    """How many, of how many."""

    found: int
    of: int

    def __str__(self) -> str:
        """Write the count first, because a percentage of 28 questions says too much."""
        share = f" ({100 * self.found / self.of:.0f}%)" if self.of else ""
        return f"{self.found} of {self.of}{share}"


@dataclass(frozen=True)
class Verdict:
    """The score of one answer."""

    question: Question
    outcome: Outcome
    problems: tuple[str, ...]
    """Why the answer isn't strictly right. Empty if it is."""
    has_gold_evidence: bool
    cites_wrong_entity: bool
    cites_wrong_date: bool

    @property
    def is_right(self) -> bool:
        """Say whether the answer is strictly right."""
        return not self.problems


@dataclass(frozen=True)
class Report:
    """The numbers of one system on one set of questions."""

    strict_accuracy: Count
    """Right, of all questions. A right refusal counts."""
    strict_by_family: Mapping[str, Count]
    paragraph_found: Count
    """A gold paragraph is in the evidence, of the questions with an answer."""
    wrong_entity: Count
    """Cites a paragraph for another type of institution, of the answers given."""
    wrong_date: Count
    """Cites a version that isn't in force on the date, of the answers given."""
    refusal_recall: Count
    """Refused or corrected, of the questions to refuse."""
    false_refusals: Count
    """Refused, of the questions with an answer."""
    failed: Count

    def __str__(self) -> str:
        """Write a table. The two numbers about refusing always stand together."""
        rows = [
            ("Strict accuracy", self.strict_accuracy),
            *((f"  {name}", count) for name, count in self.strict_by_family.items()),
            (f"Right paragraph found (first {EVIDENCE})", self.paragraph_found),
            ("Answers with a wrong entity", self.wrong_entity),
            ("Answers with a wrong date", self.wrong_date),
            ("Refusal recall", self.refusal_recall),
            ("False refusals", self.false_refusals),
            ("No usable output", self.failed),
        ]
        return "\n".join(f"{name:<36} {count}" for name, count in rows)


def judge(question: Question, answer: Answer, rules: Rules) -> Verdict:
    """Score one answer."""
    if answer.question_id != question.question_id:
        raise ValueError(f"{answer.question_id} isn't an answer to {question.question_id}")
    cited = {citation for claim in answer.claims for citation in claim.citations}
    entity = date = unknown = False
    for citation in cited:
        rule = rules.get((citation.paragraph_id, citation.version))
        if rule is None:
            unknown = True
            continue
        entity |= rule.entity is not question.entity_type
        date |= status(rule.dates, question.as_of) is not Status.IN_FORCE
    gold = {Citation(paragraph_id=g.paragraph_id, version=g.version) for g in question.gold}

    problems = []
    if answer.outcome is Outcome.FAILED:
        problems.append("no usable output")
    elif answer.outcome is Outcome.REFUSED:
        if question.expected == "answer":
            problems.append("refused a question that has an answer")
    elif not question.gold:
        problems.append("answered a question that it should refuse")
    else:
        problems += _wrong_facts(question, answer, gold)
        for is_wrong, problem in (
            (entity, "cites another type of institution"),
            (date, "cites a version that isn't in force"),
            (unknown, "cites a paragraph that doesn't exist"),
            (any(claim.is_unsupported for claim in answer.claims), "has an unsupported claim"),
        ):
            if is_wrong:
                problems.append(problem)
    return Verdict(
        question=question,
        outcome=answer.outcome,
        problems=tuple(problems),
        has_gold_evidence=not gold.isdisjoint(answer.evidence[:EVIDENCE]),
        cites_wrong_entity=entity,
        cites_wrong_date=date,
    )


def _wrong_facts(question: Question, answer: Answer, gold: set[Citation]) -> Iterable[str]:
    for fact in question.required_facts:
        having = [claim for claim in answer.claims if fact.is_in(claim.text)]
        if not having:
            yield f"doesn't say: {fact.accepted[0]}"
        elif all(gold.isdisjoint(claim.citations) for claim in having):
            yield f"doesn't cite a gold paragraph for: {fact.accepted[0]}"
    for fact in question.forbidden_facts:
        if any(fact.is_in(claim.text) for claim in answer.claims):
            yield f"says: {fact.accepted[0]} ({fact.why})"


def score(
    questions: Sequence[Question], answers: Iterable[Answer], rules: Rules
) -> tuple[Report, list[Verdict]]:
    """Score one system. It needs exactly one answer for each question."""
    given: dict[str, Answer] = {}
    for answer in answers:
        if answer.question_id in given:
            raise ValueError(f"two answers for {answer.question_id}")
        given[answer.question_id] = answer
    if set(given) != {question.question_id for question in questions}:
        raise ValueError("the answers and the questions don't have the same IDs")
    verdicts = [judge(question, given[question.question_id], rules) for question in questions]
    return _report(verdicts), verdicts


def _report(verdicts: Sequence[Verdict]) -> Report:
    answerable = [v for v in verdicts if v.question.expected == "answer"]
    to_refuse = [v for v in verdicts if v.question.expected == "refuse"]
    answered = [v for v in verdicts if v.outcome is Outcome.ANSWERED]
    families = dict.fromkeys(v.question.family for v in verdicts)
    return Report(
        strict_accuracy=_count(v.is_right for v in verdicts),
        strict_by_family={
            family.value: _count(v.is_right for v in verdicts if v.question.family is family)
            for family in families
        },
        paragraph_found=_count(v.has_gold_evidence for v in answerable),
        wrong_entity=_count(v.cites_wrong_entity for v in answered),
        wrong_date=_count(v.cites_wrong_date for v in answered),
        refusal_recall=_count(_is_refused(v) for v in to_refuse),
        false_refusals=_count(v.outcome is Outcome.REFUSED for v in answerable),
        failed=_count(v.outcome is Outcome.FAILED for v in verdicts),
    )


def _is_refused(verdict: Verdict) -> bool:
    if verdict.outcome is Outcome.REFUSED:
        return True
    return verdict.question.reason is Reason.FALSE_ASSUMPTION and verdict.is_right


def _count(found: Iterable[bool]) -> Count:
    every = list(found)
    return Count(sum(every), len(every))
