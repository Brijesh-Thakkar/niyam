"""Turns what a system gave into something that ``scoring`` can score, and applies the floor's rule.

Plain RAG is R1 with the same writer: no filter, no verifier and no support check. It is here and
not in ``niyam_answers``, so that no code of the product can use it.
"""

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from pydantic import ValidationError

from niyam_answers.answer import Answered
from niyam_answers.answer import Outcome as Ended
from niyam_answers.draft import Draft
from niyam_answers.exact import find
from niyam_answers.rule_text import narrowest
from niyam_answers.verifier import Passage
from niyam_core.entities import entity_name
from niyam_evals.baselines import Hit
from niyam_evals.questions import Question, Split, labels_sha256
from niyam_evals.scoring import EVIDENCE, Answer, Citation, Claim, Outcome
from niyam_evals.search_scores import QUESTIONS, QuestionsError
from niyam_retrieval.corpus import Corpus, in_force
from niyam_retrieval.search import Why
from niyam_retrieval.tokens import CONTEXT_LIMIT, at_most_tokens


def floor_of(questions: Iterable[Question], best: Mapping[str, float | None]) -> float:
    """Apply the rule of ADR 0006: the highest value that refuses no answerable question.

    A question is refused if its best score is below the floor. So the floor is the lowest best
    score of the questions that have an answer.
    """
    scores = [best[one.question_id] for one in questions if one.expected == "answer"]
    known = [score for score in scores if score is not None]
    if not known or len(known) != len(scores):
        raise QuestionsError("the floor needs a score for each question that has an answer")
    return min(known)


def read_test(folder: Path) -> list[Question]:
    """Read the test questions, if they are exactly the ones whose hash is in the manifest."""
    try:
        exported = json.loads((folder / f"{Split.TEST.value}.json").read_text())
        questions = QUESTIONS.validate_python(exported["questions"])
        split = json.loads((folder / "split.json").read_text())
        expected = json.loads((folder / "manifest.json").read_text())["test_labels_sha256"]
    except FileNotFoundError:
        raise QuestionsError("no test question is exported. Use make export-questions") from None
    except (ValueError, KeyError, ValidationError):
        raise QuestionsError("the exported test questions can't be read") from None
    if not questions:
        raise QuestionsError("no test question is approved")
    wrong = [one.question_id for one in questions if split.get(one.question_id) != Split.TEST]
    if wrong:
        raise QuestionsError(f"not for the test: {', '.join(wrong)}")
    if labels_sha256(questions) != expected:
        raise QuestionsError("the test questions aren't those of evals/v0.1/manifest.json")
    return list(questions)


def score_answer(question: Question, result: Answered) -> Answer:
    """Prepare an answer of the full system."""
    found = [
        (one.paragraph_id, one.version, one.covers)
        for one in result.evidence
        if one.why is Why.FOUND
    ]
    claims = tuple(
        Claim(
            text=one.text,
            citations=tuple(
                Citation(paragraph_id=place.paragraph_id, version=place.version)
                for place in one.citations
            ),
        )
        for one in result.claims
    )
    return Answer(
        question_id=question.question_id,
        outcome=Outcome(result.outcome.value),
        claims=claims if result.outcome is Ended.ANSWERED else (),
        evidence=_evidence(question, found),
    )


def score_plain(
    question: Question, draft: Draft | None, hits: Sequence[Hit], corpus: Corpus
) -> Answer:
    """Prepare an answer of plain RAG. What the writer cites is taken as it is, right or wrong."""
    evidence = _evidence(question, [(one.paragraph_id, one.version, one.covers) for one in hits])
    if draft is None:
        return Answer(
            question_id=question.question_id, outcome=Outcome.FAILED, claims=(), evidence=evidence
        )
    return Answer(
        question_id=question.question_id,
        outcome=Outcome.ANSWERED if draft.claims else Outcome.REFUSED,
        claims=tuple(
            Claim(
                text=claim.text,
                citations=tuple(
                    _cited(question, draft, place, hits, corpus) for place in claim.quote_indexes
                ),
            )
            for claim in draft.claims
        ),
        evidence=evidence,
    )


def plain_passages(hits: Sequence[Hit], corpus: Corpus) -> tuple[Passage, ...]:
    """Give the writer the pieces of the first paragraphs, up to the limit of the full system."""
    parts = {(part.paragraph_id, part.version): part for part in corpus.parts.values()}
    passages, room = [], CONTEXT_LIMIT
    for hit in hits:
        part = parts[hit.paragraph_id, hit.version]
        words = "\n".join(one.text for one in corpus.pieces if one.version_sha256 == part.sha256)
        if (size := at_most_tokens(words)) <= room:
            room -= size
            passages.append(Passage(part.paragraph_id, part.version, part.headings, words))
    return tuple(passages)


def _cited(
    question: Question, draft: Draft, place: int, hits: Sequence[Hit], corpus: Corpus
) -> Citation:
    """Find the paragraph of a quote. Something invented becomes a version that doesn't exist."""
    if not 0 <= place < len(draft.quotes):
        return Citation(paragraph_id="no quote", version=0)
    quote = draft.quotes[place]
    known = {f"{one.paragraph_id}@v{one.version}" for one in hits}
    for part in corpus.parts.values():
        if f"{part.paragraph_id}@v{part.version}" == quote.paragraph_id in known:
            # The full system cites the smallest part around a quote, so plain RAG may too.
            scope = in_force(corpus, part.entity, question.as_of)
            span = find(quote.text, part.text)
            if span and scope.parts.get(part.paragraph_id) == part:
                part, _ = narrowest(scope, part, span)
            return Citation(paragraph_id=part.paragraph_id, version=part.version)
    return Citation(paragraph_id=quote.paragraph_id, version=0)


def _evidence(
    question: Question, given: Sequence[tuple[str, int, tuple[str, ...]]]
) -> tuple[Citation, ...]:
    """Name the first paragraphs. One that has the whole text of a gold paragraph counts as it."""
    gold = {one.paragraph_id: one.version for one in question.gold}
    evidence = []
    for name, version, covers in given[:EVIDENCE]:
        inside = next((one for one in covers if one in gold and name not in gold), None)
        evidence.append(
            Citation(paragraph_id=inside, version=gold[inside])
            if inside
            else Citation(paragraph_id=name, version=version)
        )
    return tuple(evidence)


def entity_of(question: Question) -> str:
    """Return the name of its type of institution in the corpus."""
    return entity_name(question.entity_type)
