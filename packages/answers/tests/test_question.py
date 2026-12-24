"""Tests for the checks before any model call (ANS-01, ANS-02). Every number is invented."""

import pytest

from niyam_answers.question import MOST_CHARACTERS, Problem, check_question, personal_data
from niyam_core.entities import Entity

BANK, TOWN, NBFC = Entity.COMMERCIAL_BANK, Entity.URBAN_COOPERATIVE_BANK, Entity.NBFC


def problem_of(question: str, entity: Entity = BANK, *, is_confirmed: bool = False) -> str | None:
    stop = check_question(question, entity, is_confirmed=is_confirmed)
    return stop.problem if stop else None


@pytest.mark.parametrize(
    "question",
    [
        "How long do we keep the records of a customer?",
        "What changed for us on 01-04-2027 or 2027-04-01?",
        "Is a deposit of Rs 1000000000 reported within 15 days?",
        "Is a deposit of 5000000000 rupees reported?",
        "Do the limits of ₹1,00,00,00,000 and 10% apply in 2026 to 2027?",
        "Can we accept a PAN instead of Form 60, and a card for the account?",
        "What has changed since 2025 a bank may ask?",
        "Which rule applies between 1 April 2026 and 31 March 2027?",
    ],
)
def test_a_normal_question_passes(question: str) -> None:
    assert check_question(question, BANK) is None


@pytest.mark.parametrize("question", ["", "  \n "])
def test_an_empty_question_stops(question: str) -> None:
    assert problem_of(question) == Problem.EMPTY


def test_a_long_question_stops() -> None:
    assert problem_of("a " * (MOST_CHARACTERS // 2 + 1)) == Problem.TOO_LONG
    assert problem_of("word " * 60) is None
    # Under 500 characters, but more than the reranker could read.
    assert problem_of("KYC AML CFT " * 40) == Problem.TOO_MANY_WORDS


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("the PAN ABCDE1234F", "a PAN"),
        ("the pan abcde 1234 f", "a PAN"),
        ("abcde1234f", "a PAN"),
        ("Aadhaar 2345 6789 0123", "account"),
        ("Aadhaar 234567890123", "account"),
        ("Aadhaar \u0968\u0969\u096a\u096b\u096c\u096d\u096e\u096f\u0966\u0967\u0968\u0969", "acc"),
        ("card 4111-1111-1111-1111", "account"),
        ("card 4111 1111 1111 1111", "account"),
        ("a/c 123456789", "account"),
        ("account number: 12345678", "account"),
        ("account no. XX12345", "account"),
        ("call 9876543210", "a phone number"),
        ("call +91 98765 43210", "a phone number"),
        ("call 098765-43210", "a phone number"),
        ("call 98765\u200b43210", "a phone number"),
        ("call \uff19\uff18\uff17\uff16\uff15\uff14\uff13\uff12\uff11\uff10", "a phone number"),
        ("call 022-2345 6789", "account"),
        ("write to a.reader+x@example.co.in", "an email address"),
        ("write to reader @ example.org", "an email address"),
        ("write to reader@localhost", "an email address"),
    ],
)
def test_personal_data_stops_a_question(text: str, kind: str) -> None:
    question = f"What do we do with {text}?"
    stop = check_question(question, BANK)

    assert stop is not None
    assert stop.problem is Problem.PERSONAL_DATA
    assert kind in stop.message
    assert any(kind in one for one in personal_data(text))


def test_what_stops_a_question_never_holds_its_words() -> None:
    stop = check_question("Is ABCDE1234F, who has 9876543210, a customer?", BANK)

    assert stop is not None
    assert "ABCDE" not in repr(stop)
    assert "9876" not in repr(stop)


def test_personal_data_stops_a_question_also_after_the_choice() -> None:
    assert problem_of("Is 9876543210 an NBFC?", is_confirmed=True) == Problem.PERSONAL_DATA


@pytest.mark.parametrize(
    ("question", "chosen", "named"),
    [
        ("What must an NBFC keep?", BANK, (NBFC,)),
        ("What must a Non-Banking Financial Company keep?", BANK, (NBFC,)),
        ("What must a co-operative bank keep?", BANK, (TOWN,)),
        ("What must urban cooperative banks keep?", NBFC, (TOWN,)),
        ("What must a small finance bank keep?", BANK, (Entity.SMALL_FINANCE_BANK,)),
        ("What must a commercial bank keep?", TOWN, (BANK,)),
        ("Can a commercial bank outsource this to an NBFC?", BANK, (NBFC,)),
        ("What must a payments bank keep?", BANK, ()),
        ("What must a state co-operative bank keep?", TOWN, ()),
        ("What must an RRB keep?", BANK, ()),
    ],
)
def test_another_type_of_institution_is_asked_about(
    question: str, chosen: Entity, named: tuple[Entity, ...]
) -> None:
    stop = check_question(question, chosen)

    assert stop is not None
    assert stop.problem is Problem.OTHER_ENTITY
    assert stop.named == named
    assert check_question(question, chosen, is_confirmed=True) is None


@pytest.mark.parametrize(
    ("question", "chosen"),
    [
        ("What must a bank keep?", BANK),
        ("What must a commercial bank keep?", BANK),
        ("What must our UCB keep?", TOWN),
        ("What must an NBFC keep?", NBFC),
    ],
)
def test_the_chosen_type_is_not_asked_about(question: str, chosen: Entity) -> None:
    assert check_question(question, chosen) is None
