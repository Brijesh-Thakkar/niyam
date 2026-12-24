"""Tests for the questions and their labels (EVL-01, EVL-05, EVL-07). Every rule is invented."""

from hashlib import sha256
from typing import Any

import pytest
from pydantic import ValidationError

from invented_questions import (
    BANK,
    DAY,
    FREE,
    SPLIT,
    TEXTS,
    TWIN,
    draft,
    refusal,
    rules,
    twins,
    whole_set,
)
from niyam_core.entities import Entity
from niyam_evals.questions import (
    Split,
    different_pairs,
    fingerprint,
    in_force,
    labels_sha256,
    problems_of,
    problems_of_set,
    to_question,
)

SIDES = {name: Split(side) for name, side in SPLIT.items()}


def gold(name: str, quote: str) -> list[dict[str, str]]:
    return [{"paragraph_id": name, "quote": quote}]


@pytest.mark.parametrize(
    "changes",
    [
        {"expected": "refuse"},
        {"reason": "not_held"},
        {"family": "refuse", "expected": "refuse"},
        {"family": "twin"},
        {"pair_id": "p_1"},
        {"gold": []},
        {"required_facts": []},
        {"required_facts": [{"kind": "number", "accepted": ["1"]}] * 5},
        {"forbidden_facts": [{"kind": "number", "accepted": ["5"]}]},
        {"family": "refuse", "expected": "refuse", "reason": "not_held"},
        {"question_id": "42"},
        {"extra": "field"},
    ],
)
def test_a_question_that_does_not_fit_its_family_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        draft(1, **changes)


def test_a_refusal_without_gold_has_no_forbidden_facts() -> None:
    fact = {"kind": "number", "accepted": ["5"], "why": "a guess"}

    with pytest.raises(ValidationError, match="no forbidden facts"):
        draft(
            1,
            family="refuse",
            expected="refuse",
            reason="not_held",
            gold=[],
            required_facts=[],
            forbidden_facts=[fact],
        )


def test_the_invented_questions_have_no_problem() -> None:
    assert [problem for one in whole_set() for problem in problems_of(one, rules())] == []
    assert problems_of_set(whole_set(), SIDES) == []


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"gold": gold(BANK, "not more than 12  books")}, "isn't an exact part"),
        ({"gold": gold(BANK, "Not more than 12 books")}, "isn't an exact part"),
        ({"gold": gold("cb-kyc-2025/99", "12")}, "no cb-kyc-2025/99"),
        ({"gold": gold("cb-kyc-2025/6", "open on Sunday")}, "isn't in force on 2026-12-24"),
        ({"gold": gold("cb-kyc-2025/5", "close at ten")}, "isn't an exact part"),
        ({"gold": gold(TWIN, "not more than 5 books")}, "another type of institution"),
        ({"gold": gold(BANK, "two years")}, "no quote has the fact 12"),
        (
            {"required_facts": [{"kind": "number", "accepted": ["12"], "bound": "at least"}]},
            "no quote has the fact 12",
        ),
        (
            {"forbidden_facts": [{"kind": "number", "accepted": ["12"], "why": "a mistake"}]},
            "a quote has the forbidden fact 12",
        ),
    ],
)
def test_code_finds_a_wrong_label(changes: dict[str, Any], problem: str) -> None:
    assert problem in "; ".join(problems_of(draft(1, **changes), rules()))


def test_a_label_uses_the_version_of_its_date() -> None:
    assert in_force(rules(), "cb-kyc-2025/5", DAY) == 2
    assert in_force(rules(), "cb-kyc-2025/5", DAY.replace(year=2025, month=2)) == 1
    assert in_force(rules(), "cb-kyc-2025/6", DAY) is None


def test_the_set_is_checked_as_a_whole() -> None:
    whole = whole_set()
    apart = SIDES | {"q_02": Split.TEST}
    first, second = twins(2, "p_1")

    assert "q_01 is there 2 times" in problems_of_set([*whole, draft(1)], SIDES)
    assert "the same IDs" in problems_of_set(whole[1:], SIDES)[0]
    assert "the split separates the twins of p_1" in problems_of_set(whole, apart)
    assert "no refuse question for test" in problems_of_set(
        whole, SIDES | {"q_08": Split.DEVELOPMENT}
    )
    for wrong, problem in (
        (first.model_copy(update={"question_id": "q_03"}), "isn't a pair"),
        (second.model_copy(update={"question": "Another question?"}), "don't ask the same"),
    ):
        changed = [whole[0], first, wrong, *whole[3:]]
        assert problem in "; ".join(problems_of_set(changed, SIDES))


def test_pairs_with_different_answers_are_counted() -> None:
    first, second = twins(2, "p_1")
    same = second.model_copy(update={"required_facts": first.required_facts})

    assert different_pairs([first, second]) == ["p_1"]
    assert different_pairs([first, same, draft(1)]) == []


def test_an_approval_is_about_everything_that_the_person_saw() -> None:
    before = fingerprint(draft(1), Split.TEST, rules())

    assert fingerprint(draft(1), Split.TEST, rules()) == before
    others = {
        fingerprint(draft(1, question="How many may they borrow?"), Split.TEST, rules()),
        fingerprint(draft(1), Split.DEVELOPMENT, rules()),
        fingerprint(draft(1), Split.TEST, rules({BANK: TEXTS[BANK] + " Or more."})),
    }
    assert len(others - {before}) == 3


def test_an_exported_question_has_hashes_and_no_rule_text() -> None:
    question = to_question(refusal(1, "false_assumption"), rules(), "a person")
    text = question.model_dump_json()

    assert "shall not charge" not in text
    assert question.gold[0].version == 1
    assert question.gold[0].text_sha256 == sha256(TEXTS[FREE].encode()).hexdigest()
    assert question.gold[0].quote_sha256 == sha256(b"shall not charge a member").hexdigest()
    assert (question.checked_by, question.entity_type) == ("a person", Entity.COMMERCIAL_BANK)


def test_a_question_with_a_problem_is_never_exported() -> None:
    with pytest.raises(ValueError, match="no cb-kyc-2025/99"):
        to_question(draft(1, gold=gold("cb-kyc-2025/99", "12")), rules(), "a person")


def test_the_hash_of_the_labels_ignores_the_order_and_nothing_else() -> None:
    one, two = (to_question(draft(number), rules(), "a person") for number in (1, 2))
    changed = two.model_copy(update={"forbidden_facts": one.required_facts})

    assert labels_sha256([one, two]) == labels_sha256([two, one])
    assert labels_sha256([one, two]) != labels_sha256([one, changed])
