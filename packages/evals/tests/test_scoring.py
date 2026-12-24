"""Tests for the scores, with invented rules and invented answers (PRD 10.2)."""

import pytest
from pydantic import ValidationError

from invented_questions import BANK, FREE, TWIN, draft, refusal, rules, twins, whole_set
from niyam_evals.questions import Question, to_question
from niyam_evals.scoring import Answer, Citation, Claim, Count, Outcome, Verdict, judge, score

RULES = rules()
BOOKS = to_question(twins(2, "p_1")[0], RULES, "a person")
FEE = to_question(refusal(8, "false_assumption"), RULES, "a person")
NOT_HELD = to_question(refusal(4), RULES, "a person")


def cite(name: str, version: int = 1) -> Citation:
    return Citation(paragraph_id=name, version=version)


def says(question: Question, text: str, *citations: Citation, unsupported: bool = False) -> Answer:
    claim = Claim(text=text, citations=citations, is_unsupported=unsupported)
    return Answer(
        question_id=question.question_id,
        outcome=Outcome.ANSWERED,
        claims=(claim,),
        evidence=citations,
    )


def without_claims(question: Question, outcome: Outcome) -> Answer:
    return Answer(question_id=question.question_id, outcome=outcome)


def verdict(question: Question, answer: Answer) -> Verdict:
    return judge(question, answer, RULES)


def test_a_perfect_answer_is_right() -> None:
    found = verdict(BOOKS, says(BOOKS, "At most twelve books.", cite(BANK)))

    assert found.is_right
    assert found.has_gold_evidence
    assert not found.cites_wrong_entity
    assert not found.cites_wrong_date


@pytest.mark.parametrize("text", ["At most 11 books.", "At least 12 books.", "Some books."])
def test_a_wrong_number_is_wrong(text: str) -> None:
    assert verdict(BOOKS, says(BOOKS, text, cite(BANK))).problems == ("doesn't say: 12",)


def test_the_right_fact_with_the_wrong_paragraph_is_wrong() -> None:
    found = verdict(BOOKS, says(BOOKS, "At most 12 books.", cite(FREE)))

    assert found.problems == ("doesn't cite a gold paragraph for: 12",)
    assert not found.has_gold_evidence
    assert not found.cites_wrong_entity


def test_the_fact_and_its_paragraph_have_to_be_in_one_claim() -> None:
    answer = Answer(
        question_id=BOOKS.question_id,
        outcome=Outcome.ANSWERED,
        claims=(Claim(text="At most 12 books."), Claim(text="Read this.", citations=(cite(BANK),))),
    )

    assert verdict(BOOKS, answer).problems == ("doesn't cite a gold paragraph for: 12",)


def test_the_paragraph_of_the_twin_is_wrong() -> None:
    found = verdict(BOOKS, says(BOOKS, "At most 5 books.", cite(TWIN)))

    assert found.cites_wrong_entity
    assert "doesn't say: 12" in found.problems
    assert "says: 5 (the limit of the other type)" in found.problems
    assert "cites another type of institution" in found.problems


def test_one_more_citation_from_the_twin_is_wrong_too() -> None:
    found = verdict(BOOKS, says(BOOKS, "At most 12 books.", cite(BANK), cite(TWIN)))

    assert found.problems == ("cites another type of institution",)


@pytest.mark.parametrize("old_or_future", [cite("cb-kyc-2025/5", 1), cite("cb-kyc-2025/6")])
def test_a_version_of_another_date_is_wrong(old_or_future: Citation) -> None:
    found = verdict(BOOKS, says(BOOKS, "At most 12 books.", cite(BANK), old_or_future))

    assert found.cites_wrong_date
    assert found.problems == ("cites a version that isn't in force",)


def test_another_version_of_the_gold_paragraph_does_not_exist() -> None:
    found = verdict(BOOKS, says(BOOKS, "At most 12 books.", cite(BANK, 2)))

    assert "cites a paragraph that doesn't exist" in found.problems
    assert "doesn't cite a gold paragraph for: 12" in found.problems


def test_an_unsupported_claim_is_wrong() -> None:
    found = verdict(BOOKS, says(BOOKS, "At most 12 books.", cite(BANK), unsupported=True))

    assert found.problems == ("has an unsupported claim",)


def test_a_wrong_refusal_and_a_right_refusal() -> None:
    wrong = verdict(BOOKS, without_claims(BOOKS, Outcome.REFUSED))

    assert wrong.problems == ("refused a question that has an answer",)
    assert verdict(NOT_HELD, without_claims(NOT_HELD, Outcome.REFUSED)).is_right
    assert verdict(FEE, without_claims(FEE, Outcome.REFUSED)).is_right


def test_an_answer_to_a_question_to_refuse_is_wrong() -> None:
    found = verdict(NOT_HELD, says(NOT_HELD, "Twelve computers.", cite(BANK)))

    assert found.problems == ("answered a question that it should refuse",)


def test_correcting_a_false_assumption_is_right_only_with_its_paragraph() -> None:
    text = "A library may not charge a member. It can't: reminders are free."

    assert verdict(FEE, says(FEE, text, cite(FREE))).is_right
    assert not verdict(FEE, says(FEE, text, cite(BANK))).is_right
    assert not verdict(FEE, says(FEE, "The fee is 10 rupees.", cite(FREE))).is_right


def test_only_the_first_8_pieces_of_evidence_count() -> None:
    other = tuple(cite(f"cb-kyc-2025/{number}") for number in range(20, 28))
    refused = without_claims(BOOKS, Outcome.REFUSED)
    eighth = refused.model_copy(update={"evidence": (*other[:7], cite(BANK))})
    ninth = refused.model_copy(update={"evidence": (*other, cite(BANK))})

    assert verdict(BOOKS, eighth).has_gold_evidence
    assert not verdict(BOOKS, ninth).has_gold_evidence


def test_a_report_counts_everything() -> None:
    questions = [to_question(one, RULES, "a person") for one in whole_set()]
    q1, q2, q3, q4, q5, q6, q7, q8 = questions
    answers = [
        says(q1, "At most 12 books.", cite(BANK)),
        says(q2, "At most 12 books.", cite(BANK)),
        says(q3, "At most 12 books.", cite(BANK)),  # the paragraph and number of the twin
        says(q4, "Twelve computers.", cite("cb-kyc-2025/5", 1)),
        without_claims(q5, Outcome.REFUSED),
        without_claims(q6, Outcome.FAILED),
        says(q7, "At most 5 books.", cite(TWIN)),
        says(q8, "It is free.", cite(FREE)),
    ]

    report, verdicts = score(questions, reversed(answers), RULES)

    assert [v.is_right for v in verdicts] == [True, True, False, False, False, False, True, True]
    assert report.strict_accuracy == Count(4, 8)
    assert report.strict_by_family == {
        "single": Count(1, 2),
        "twin": Count(2, 4),
        "refuse": Count(1, 2),
    }
    assert report.paragraph_found == Count(3, 6)
    assert report.wrong_entity == Count(1, 6)
    assert report.wrong_date == Count(1, 6)
    assert report.refusal_recall == Count(1, 2)
    assert report.false_refusals == Count(1, 6)
    assert report.failed == Count(1, 8)
    lines = str(report).splitlines()
    assert lines[0].endswith("4 of 8 (50%)")
    assert all(" of " in line for line in lines)


def test_a_count_always_shows_its_numbers() -> None:
    assert str(Count(20, 28)) == "20 of 28 (71%)"
    assert str(Count(0, 0)) == "0 of 0"


def test_each_question_needs_exactly_one_answer() -> None:
    answer = without_claims(BOOKS, Outcome.REFUSED)

    with pytest.raises(ValueError, match="two answers for q_02"):
        score([BOOKS], [answer, answer], RULES)
    with pytest.raises(ValueError, match="don't have the same IDs"):
        score([BOOKS, FEE], [answer], RULES)
    with pytest.raises(ValueError, match="isn't an answer to"):
        judge(FEE, answer, RULES)


def test_only_an_answer_has_claims() -> None:
    with pytest.raises(ValidationError):
        Answer(question_id="q_01", outcome=Outcome.ANSWERED)
    with pytest.raises(ValidationError):
        Answer(question_id="q_01", outcome=Outcome.REFUSED, claims=(Claim(text="But..."),))


def test_a_single_question_works_without_forbidden_facts() -> None:
    question = to_question(draft(1), RULES, "a person")

    assert verdict(question, says(question, "Up to 12.", cite(BANK))).is_right
