"""Tests for the strength of a duty (PRD 7.6, Appendix C). Every rule is invented."""

import pytest

from niyam_answers.duty import Strength, read_duties, wrong_duties


@pytest.mark.parametrize(
    ("text", "strength"),
    [
        ("A library shall lend", Strength.MUST),
        ("A library is required to lend", Strength.MUST),
        ("A library may lend", Strength.MAY),
        ("A library may not lend", Strength.MUST_NOT),
        ("No library shall lend", Strength.MUST_NOT),
        ("A library can't lend", Strength.MUST_NOT),
        ("A library is not allowed to lend", Strength.MUST_NOT),
        ("A library should lend", Strength.SHOULD),
        ("A library should not lend", Strength.SHOULD_NOT),
        ("A library need not lend", Strength.NEED_NOT),
        ("A library doesn\N{RIGHT SINGLE QUOTATION MARK}t have to lend", Strength.NEED_NOT),
        ("No library is required to lend", Strength.NEED_NOT),
        ("The fee shall not exceed ₹5", Strength.LIMIT),
        ("A library shall not lend more than 5 books", Strength.LIMIT),
    ],
)
def test_each_way_to_say_it(text: str, strength: Strength) -> None:
    assert [one.strength for one in read_duties(text)] == [strength]


def test_words_that_state_no_strength() -> None:
    assert read_duties("The fee is ₹5, as the case may be, or as may be told.") == []


def test_the_claim_is_compared_with_the_sentence_about_the_same_thing() -> None:
    rule = ["A member must show a card. A visitor should sign the register."]

    assert wrong_duties("A visitor should sign the register.", rule, []) == []
    assert wrong_duties("A visitor must sign the register.", rule, []) == [("must", "should")]


def test_the_words_above_a_list_count_only_if_the_item_has_none() -> None:
    lead = ["A library shall:"]

    assert wrong_duties("A library must keep it.", ["(1) keep it;"], lead) == []
    assert wrong_duties("A library must keep it.", ["(1) it may keep it;"], lead) == [
        ("must", "may")
    ]
    assert wrong_duties("A library must keep it.", ["(1) keep it;"], []) == [
        ("must", "no word for a duty")
    ]


def test_a_ceiling_can_be_said_in_two_ways_but_a_time_limit_cannot() -> None:
    assert wrong_duties("The fee can be at most ₹5.", ["The fee shall not exceed ₹5."], []) == []
    assert wrong_duties("A library may write within 5 days.", ["It shall write in 5 days."], [])
