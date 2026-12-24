"""Tests for the floor's rule, the test questions' hash, and the two systems' answers."""

import json
from dataclasses import replace
from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest

from fake_answers import FakeChat, FakeFinder, draft, library_corpus
from niyam_answers.answer import Answered, Answerer
from niyam_answers.draft import read_draft
from niyam_core.entities import Entity
from niyam_corpus.pieces import Piece
from niyam_evals.answer_scores import (
    floor_of,
    plain_passages,
    read_test,
    score_answer,
    score_plain,
)
from niyam_evals.baselines import Hit
from niyam_evals.facts import Fact, Kind
from niyam_evals.questions import Family, Gold, Question, Reason, labels_sha256
from niyam_evals.scoring import Citation, Outcome
from niyam_evals.search_scores import QuestionsError

DAY = date(2027, 1, 5)
RULE = "A library shall keep the record of each loan for at least five years"
KEEP = "A library must keep the record of each loan for at least five years."


def question(name: str, gold: str | None = "town-2025/3") -> Question:
    kept = Gold(
        paragraph_id=gold or "x",
        version=1,
        text_sha256=sha256(b"x").hexdigest(),
        quote_sha256="0" * 64,
    )
    return Question(
        question_id=name,
        family=Family.SINGLE if gold else Family.REFUSE,
        reason=None if gold else Reason.LEGAL_ADVICE,
        entity_type=Entity.COMMERCIAL_BANK,
        as_of=DAY,
        question="How long is the record kept?",
        expected="answer" if gold else "refuse",
        gold=(kept,) if gold else (),
        required_facts=(Fact(kind=Kind.PHRASE, accepted=("five years",)),) if gold else (),
        written_by="test",
        checked_by="test",
    )


# The floor (ADR 0006)


def test_the_floor_is_the_highest_value_that_refuses_no_answerable_question() -> None:
    questions = [question("q_01"), question("q_02"), question("q_03", None)]
    floor = floor_of(questions, {"q_01": 0.7, "q_02": 0.4, "q_03": 0.1})

    assert floor == 0.4  # q_02 is exactly at it, and is still answered
    assert floor_of(questions, {"q_01": -2.0, "q_02": 3.0, "q_03": None}) == -2.0


@pytest.mark.parametrize("best", [{"q_01": None}, {"q_01": 0.4, "q_02": None}])
def test_there_is_no_floor_without_every_score(best: dict[str, float | None]) -> None:
    with pytest.raises(QuestionsError, match="the floor needs a score"):
        floor_of([question(name) for name in best], best)
    with pytest.raises(QuestionsError, match="the floor needs a score"):
        floor_of([question("q_03", None)], {"q_03": 0.4})


# The test questions


def export(folder: Path, questions: list[Question], split: str = "test", sha: str = "") -> None:
    body = {"questions": [one.model_dump(mode="json") for one in questions]}
    (folder / "test.json").write_text(json.dumps(body))
    (folder / "split.json").write_text(json.dumps({one.question_id: split for one in questions}))
    manifest = {"test_labels_sha256": sha or labels_sha256(questions)}
    (folder / "manifest.json").write_text(json.dumps(manifest))


def test_the_test_questions_are_read_if_their_hash_is_right(tmp_path: Path) -> None:
    export(tmp_path, [question("q_01")])

    assert read_test(tmp_path) == [question("q_01")]


def test_other_test_questions_are_refused(tmp_path: Path) -> None:
    with pytest.raises(QuestionsError, match="no test question is exported"):
        read_test(tmp_path)
    export(tmp_path, [])
    with pytest.raises(QuestionsError, match="no test question is approved"):
        read_test(tmp_path)
    export(tmp_path, [question("q_01")], split="development")
    with pytest.raises(QuestionsError, match="not for the test: q_01"):
        read_test(tmp_path)
    export(tmp_path, [question("q_01")], sha="0" * 64)
    with pytest.raises(QuestionsError, match=r"aren't those of evals/v0.1/manifest.json"):
        read_test(tmp_path)
    (tmp_path / "test.json").write_text("{")
    with pytest.raises(QuestionsError, match="can't be read"):
        read_test(tmp_path)


# The full system


def full(chat: FakeChat, *names: str) -> Answered:
    finder = FakeFinder(*names)
    result = Answerer(finder, chat, None).answer("How long?", Entity.COMMERCIAL_BANK, DAY)
    assert isinstance(result, Answered)
    return result


def test_an_answer_of_the_full_system() -> None:
    one = draft((KEEP, [("town-2025/3@v1", RULE)]))
    answer = score_answer(question("q_01"), full(FakeChat(one), "town-2025/2", "town-2025/3"))

    assert answer.outcome is Outcome.ANSWERED
    assert answer.claims[0].text == KEEP
    assert answer.claims[0].citations == (Citation(paragraph_id="town-2025/3", version=1),)
    assert [place.paragraph_id for place in answer.evidence] == ["town-2025/2", "town-2025/3"]


@pytest.mark.parametrize(
    ("reply", "outcome"), [(draft(missing="x"), Outcome.REFUSED), ("{", Outcome.FAILED)]
)
def test_a_refusal_and_a_failure_have_no_claims(reply: object, outcome: Outcome) -> None:
    answer = score_answer(question("q_01"), full(FakeChat(reply, reply), "town-2025/3"))

    assert (answer.outcome, answer.claims) == (outcome, ())


def test_a_whole_paragraph_counts_as_the_gold_part_inside_it() -> None:
    result = full(FakeChat(draft(missing="x")), "town-2025/4")
    whole = replace(result.evidence[0], covers=("town-2025/4", "town-2025/4(3)"))
    result.evidence = (whole,)

    part = score_answer(question("q_01", "town-2025/4(3)"), result)
    itself = score_answer(question("q_01", "town-2025/4"), result)
    assert part.evidence == (Citation(paragraph_id="town-2025/4(3)", version=1),)
    assert itself.evidence == (Citation(paragraph_id="town-2025/4", version=1),)


# Plain RAG


HITS = [
    Hit("town-2025/3", 1, ("town-2025/3",), "a"),
    Hit("school-2025/3", 1, ("school-2025/3",), "b"),
    Hit("town-2025/4", 1, ("town-2025/4",), "a"),
]


@pytest.mark.parametrize(
    ("cited", "quote", "expected"),
    [
        ("town-2025/3@v1", RULE, ("town-2025/3", 1)),
        ("town-2025/3@v1", "not its words", ("town-2025/3", 1)),
        ("school-2025/3@v1", "keep the record", ("school-2025/3", 1)),  # wrong, and it counts
        ("town-2025/99@v1", RULE, ("town-2025/99@v1", 0)),
        ("town-2025/5@v1", "x", ("town-2025/5@v1", 0)),  # it wasn't given
        ("town-2025/4@v1", "repair a damaged book", ("town-2025/4(3)", 1)),
    ],
)
def test_plain_rag_is_scored_as_it_is(cited: str, quote: str, expected: tuple[str, int]) -> None:
    made = read_draft(json.dumps(draft((KEEP, [(cited, quote)]))))
    answer = score_plain(question("q_01"), made, HITS, library_corpus())

    assert answer.outcome is Outcome.ANSWERED
    (citation,) = answer.claims[0].citations
    assert (citation.paragraph_id, citation.version) == expected
    assert len(answer.evidence) == 3


def test_a_claim_of_plain_rag_without_a_quote() -> None:
    made = read_draft(json.dumps(draft((KEEP, [("town-2025/3@v1", RULE)]))))
    broken = made.model_copy(
        update={"claims": [made.claims[0].model_copy(update={"quote_indexes": [7]})]}
    )
    answer = score_plain(question("q_01"), broken, HITS, library_corpus())

    assert answer.claims[0].citations == (Citation(paragraph_id="no quote", version=0),)


def test_plain_rag_can_refuse_and_fail_too() -> None:
    corpus = library_corpus()
    nothing = read_draft(json.dumps(draft(missing="not_covered")))

    assert score_plain(question("q_01"), nothing, HITS, corpus).outcome is Outcome.REFUSED
    assert score_plain(question("q_01"), None, HITS, corpus).outcome is Outcome.FAILED


def test_plain_rag_gets_the_pieces_up_to_the_same_limit() -> None:
    corpus = library_corpus()
    parts = {part.paragraph_id: part for part in corpus.parts.values()}

    def piece(name: str, text: str) -> Piece:
        return Piece(name, parts[name].sha256, 1, "a header", "", text, (name,))

    pieces = (
        piece("town-2025/3", "First."),
        piece("town-2025/3", "Second."),
        piece("school-2025/3", "word " * 20_000),
        piece("town-2025/4", "Third."),
    )
    given = plain_passages(HITS, replace(corpus, pieces=pieces))

    assert [(one.paragraph_id, one.text) for one in given] == [
        ("town-2025/3", "First.\nSecond."),
        ("town-2025/4", "Third."),
    ]
