"""Counts what each search system finds, and chooses the embedding model (RET-03, PRD 10.3).

Only development questions may be used. A test question stops the whole run (non-negotiable 8).
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from niyam_core.embedding import BGE_M3
from niyam_core.entities import entity_name
from niyam_evals.baselines import Baselines, Hit, System
from niyam_evals.questions import Question, Split
from niyam_evals.scoring import Count
from niyam_retrieval.corpus import Corpus, Scope, in_force
from niyam_retrieval.search import KEPT, Search, Why

type Run = Callable[[Question, Scope], list[Hit]]
"""Ask one question, and get paragraphs from the best to the worst."""

_QUESTIONS = TypeAdapter(tuple[Question, ...])


class QuestionsError(Exception):
    """The questions can't be used. The message holds no rule text."""


@dataclass(frozen=True)
class Tally:
    """What one system found."""

    found: tuple[str, ...]
    """The questions whose right paragraph is among the first 8."""
    missed: tuple[str, ...]
    wrong_entity: Count
    """Paragraphs for another type of institution, of all that were given."""

    @property
    def right(self) -> Count:
        """How many questions, of those that have a right paragraph."""
        return Count(len(self.found), len(self.found) + len(self.missed))


def read_development(folder: Path) -> list[Question]:
    """Read the approved development questions. Never open the test questions."""
    try:
        exported = json.loads((folder / f"{Split.DEVELOPMENT.value}.json").read_text())
        questions = _QUESTIONS.validate_python(exported["questions"])
        split = json.loads((folder / "split.json").read_text())
    except FileNotFoundError:
        raise QuestionsError(
            "no development question is exported. Use make review-questions, then"
            " make export-questions"
        ) from None
    except (ValueError, KeyError, ValidationError):
        raise QuestionsError("the exported development questions can't be read") from None
    refuse_test_questions(questions, split)
    if not any(question.gold for question in questions):
        raise QuestionsError("no approved development question has a right paragraph yet")
    return list(questions)


def refuse_test_questions(questions: Sequence[Question], split: Mapping[str, str]) -> None:
    """Stop if a question isn't one for development."""
    wrong = [q.question_id for q in questions if split.get(q.question_id) != Split.DEVELOPMENT]
    if wrong:
        raise QuestionsError(f"not for development: {', '.join(wrong)}. Nothing was measured")


def check_gold(questions: Sequence[Question], corpus: Corpus) -> None:
    """Stop if a gold paragraph isn't in force in this corpus: then the label is old (EVL-05)."""
    for question in questions:
        scope = in_force(corpus, entity_name(question.entity_type), question.as_of)
        for gold in question.gold:
            part = scope.parts.get(gold.paragraph_id)
            if part is None or sha256(part.text.encode()).hexdigest() != gold.text_sha256:
                raise QuestionsError(
                    f"a gold paragraph of {question.question_id} changed. Review it again"
                )


def baseline(baselines: Baselines, system: System) -> Run:
    """Run one of R0 to R3."""
    return lambda question, scope: baselines.run(system, question.question, scope)


def full_search(search: Search) -> Run:
    """Run R4. What it adds after the first 8 is counted for wrong types, never as found."""

    def run(question: Question, scope: Scope) -> list[Hit]:
        result = search.find(question.question, scope.entity, scope.day)
        entities = {
            (part.paragraph_id, part.version): part.entity for part in search.corpus.parts.values()
        }
        found = [one for one in result.evidence if one.why is Why.FOUND]
        added = [one for one in result.evidence if one.why is not Why.FOUND]
        # Empty places keep what was added out of the first 8.
        gap = [Hit("", 0, (), scope.entity)] * (KEPT - len(found)) if added else []
        return [
            *(_hit(one.paragraph_id, one.version, one.covers, entities) for one in found),
            *gap,
            *(_hit(one.paragraph_id, one.version, one.covers, entities) for one in added),
        ]

    return run


def _hit(
    name: str, version: int, covers: tuple[str, ...], entities: Mapping[tuple[str, int], str]
) -> Hit:
    return Hit(name, version, covers, entities[name, version])


def tally(questions: Sequence[Question], corpus: Corpus, run: Run) -> Tally:
    """Ask every question, and count."""
    found: list[str] = []
    missed: list[str] = []
    wrong = given = 0
    for question in questions:
        entity = entity_name(question.entity_type)
        hits = run(question, in_force(corpus, entity, question.as_of))
        real = [hit for hit in hits if hit.paragraph_id]
        given += len(real)
        wrong += sum(hit.entity != entity for hit in real)
        if question.gold:
            is_right = any(hit.has(g.paragraph_id) for hit in hits[:KEPT] for g in question.gold)
            (found if is_right else missed).append(question.question_id)
    return Tally(tuple(found), tuple(missed), Count(wrong, given))


def choose(tallies: Mapping[str, Mapping[System, Tally]]) -> str:
    """Apply the rule of ADR 0006: the most right paragraphs in R4, and bge-m3 if equal."""
    return max(tallies, key=lambda model: (tallies[model][System.R4].right.found, model == BGE_M3))
