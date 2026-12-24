"""Tests for the values of a claim and its quotes (PRD 7.6, Appendix C). All rules are invented.

The verifier's test set has many more: packages/answers/devtools/verifier_cases.yaml.
"""

import pytest

from niyam_answers.stated_values import read_values, values_not_in


@pytest.mark.parametrize(
    ("claim", "quote"),
    [
        ("within two years", "within 24 months"),
        ("within 2 years", "not later than two years"),
        ("quarterly", "once in three months"),
        ("half-yearly", "every six months"),
        ("within a fortnight", "within 14 days"),
        ("₹1 lakh", "Rs. 1,00,000"),
        ("INR 100000", "₹1,00,000"),
        ("a child under 14", "a child under 14 years"),
        ("in April 2027", "on April 1, 2027"),
        ("on 1 April", "on April 1, 2027"),
        ("one of the members", "a member"),
        ("three members at once", "three members"),
        ("₹500 or more", "not less than ₹500"),
        ("after 30 days", "at least 30 days later"),
        ("2 to 3 years", "two to three years"),
        ("at least 8 years", "a minimum period of eight years"),
        ("within 15 days", "within a period of fifteen days"),
        ("at least ₹10 lakh", "₹10 lakh and above"),
        ("twice a year", "two times every year"),
        ("no longer than 5 days", "at most five days"),
    ],
)
def test_equal_values_are_found(claim: str, quote: str) -> None:
    assert values_not_in(claim, [(quote, "")]) == []


@pytest.mark.parametrize(
    ("claim", "quote", "words"),
    [
        ("within 30 days", "within one month", "30 days"),
        ("within 30 days", "within 30 working days", "30 days"),
        ("not less than 5", "not more than 5", "5"),
        ("₹500 or less", "₹500 or more", "₹500"),
        ("$500", "₹500", "$500"),
        ("at most 8 years", "a minimum period of eight years", "8 years"),
        ("up to ₹10 lakh", "₹10 lakh and above", "₹10 lakh"),
        ("in May 2027", "on April 1, 2027", "may 2027"),
        ("on 2 April", "on April 1, 2027", "2 april"),
        ("at least one member", "at least two members", "1"),
        ("immediately", "promptly", "immediately"),
        ("paragraph 4", "4. A member pays.", "4"),
        ("by April 1, 2027", "after April 2, 2027", "april 1, 2027"),
        ("10%", "10", "10%"),
    ],
)
def test_other_values_are_named(claim: str, quote: str, words: str) -> None:
    assert values_not_in(claim, [(quote, "")]) == [words]


def test_the_words_before_a_quote_can_turn_a_limit() -> None:
    assert values_not_in("more than 5 books", [("more than 5 books", "not ")]) == ["5"]
    assert values_not_in("more than 5 books", [("more than 5 books", "")]) == []


def test_a_value_is_read_once() -> None:
    kinds = [one.kind for one in read_values("₹5 lakh and 10% within 3 days of May 3, 2027, or 7")]

    assert kinds == ["date", "time limit", "percentage", "amount", "number"]


def test_the_month_of_may_is_not_a_permission() -> None:
    assert [one.kind for one in read_values("A member may 3 days later")] == ["time limit"]
