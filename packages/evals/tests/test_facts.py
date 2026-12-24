"""Tests for finding facts in an answer (PRD 10.2, Appendix C). Every rule here is invented."""

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from niyam_core.values import Bound
from niyam_evals.facts import Fact, Kind


def fact(kind: Kind, *accepted: str, bound: Bound | None = None) -> Fact:
    return Fact(kind=kind, accepted=accepted, bound=bound)


@pytest.mark.parametrize(
    ("kind", "accepted", "text"),
    [
        (Kind.DURATION, "two years", "Books return after 2 years."),
        (Kind.DURATION, "2 years", "every two\N{NO-BREAK SPACE}years"),
        (Kind.DURATION, "2 years", "Every 24 months"),
        (Kind.DURATION, "2 years", "a two-year period"),
        (Kind.DURATION, "30 days", "thirty (30) days"),
        (Kind.DURATION, "30 days", "30 calendar days"),
        (Kind.DURATION, "14 days", "two weeks"),
        (Kind.DURATION, "three working days", "3 business days"),
        (Kind.DURATION, "three working days", "three working / business days"),
        (Kind.DURATION, "6 hours", "within six hours"),
        (Kind.DURATION, "35 days", "thirty-five days"),
        (Kind.AMOUNT, "\N{INDIAN RUPEE SIGN}1,00,000", "Rupees One Lakh"),
        (Kind.AMOUNT, "1 lakh", "Rs. 100000"),
        (Kind.AMOUNT, "\N{INDIAN RUPEE SIGN}60,000", "INR 60,000 in a year"),
        (Kind.AMOUNT, "\N{INDIAN RUPEE SIGN}60,000", "at most 60,000 a year"),
        (Kind.AMOUNT, "\N{INDIAN RUPEE SIGN}60,000", "60 thousand rupees"),
        (Kind.AMOUNT, "\N{INDIAN RUPEE SIGN}1.5 lakh", "\N{INDIAN RUPEE SIGN}1,50,000"),
        (Kind.AMOUNT, "USD 1,000", "$1000"),
        (Kind.PERCENT, "10 percent", "more than 10%"),
        (Kind.PERCENT, "10 per cent", "ten percent"),
        (Kind.NUMBER, "3", "Send three letters"),
        (Kind.DATE, "April 10, 2026", "by 10 April 2026"),
        (Kind.DATE, "April 10, 2026", "by the 10th of April, 2026"),
        (Kind.DATE, "10 April 2026", "2026-04-10"),
        (Kind.DATE, "April 10, 2026", "Apr. 10, 2026"),
        (Kind.PHRASE, "half-yearly", "a half yearly review"),
        (Kind.PHRASE, "the reader's card", "The reader\N{RIGHT SINGLE QUOTATION MARK}s card"),
    ],
)
def test_equal_facts_are_found(kind: Kind, accepted: str, text: str) -> None:
    assert fact(kind, accepted).is_in(text)


@pytest.mark.parametrize(
    ("kind", "accepted", "text"),
    [
        (Kind.DURATION, "30 days", "60 days"),
        (Kind.DURATION, "30 days", "one month"),
        (Kind.DURATION, "30 days", "30 working days"),
        (Kind.DURATION, "30 days", "130 days"),
        (Kind.DURATION, "30 days", "30 books in some days"),
        (Kind.DURATION, "2 years", "20 years"),
        (Kind.DURATION, "2 years", "1.2 years"),
        (Kind.AMOUNT, "\N{INDIAN RUPEE SIGN}60,000", "\N{INDIAN RUPEE SIGN}6,000"),
        (Kind.AMOUNT, "\N{INDIAN RUPEE SIGN}1,000", "USD 1,000"),
        (Kind.AMOUNT, "\N{INDIAN RUPEE SIGN}2,026", "in the year 2026"),
        (Kind.PERCENT, "10 percent", "15 percent"),
        (Kind.PERCENT, "10 percent", "10 books"),
        (Kind.DATE, "April 10, 2026", "April 10, 2027"),
        (Kind.DATE, "April 10, 2026", "April 31, 2026"),
        (Kind.PHRASE, "lend", "lending"),
        (Kind.PHRASE, "tell the owner", "tell only the owner"),
        (Kind.PHRASE, "tell the owner", ""),
    ],
)
def test_other_facts_are_not_found(kind: Kind, accepted: str, text: str) -> None:
    assert not fact(kind, accepted).is_in(text)


@pytest.mark.parametrize(
    ("text", "is_most", "is_least"),
    [
        ("10 days", True, True),
        ("at most 10 days", True, False),
        ("not more than 10 days", True, False),
        ("must not exceed 10 days", True, False),
        ("doesn't exceed 10 days", True, False),
        ("not older than 10 days", True, False),
        ("older than 10 days", False, True),
        ("within 10 days", True, False),
        ("less than 10 days", True, False),
        ("at least 10 days", False, True),
        ("not less than 10 days", False, True),
        ("more than 10 days", False, True),
        ("a minimum of 10 days", False, True),
        ("at least 5 books in at most 10 days", True, False),
    ],
)
def test_at_least_and_at_most_are_opposites(text: str, is_most: bool, is_least: bool) -> None:
    assert fact(Kind.DURATION, "10 days", bound=Bound.AT_MOST).is_in(text) is is_most
    assert fact(Kind.DURATION, "10 days", bound=Bound.AT_LEAST).is_in(text) is is_least
    assert fact(Kind.DURATION, "10 days").is_in(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("You must tell the owner.", True),
        ("You need not tell the owner.", False),
        ("You do not have to tell the owner.", False),
        ("You don't have to tell the owner.", False),
        ("No, you must tell the owner.", True),
        ("If it is not back, tell the owner.", True),
        ("Not only tell the owner, but call too.", True),
        ("You need not tell the owner. For a rare book, tell the owner.", True),
    ],
)
def test_a_denied_phrase_is_not_a_fact(text: str, expected: bool) -> None:
    assert fact(Kind.PHRASE, "tell the owner").is_in(text) is expected


def test_a_phrase_can_be_a_denial_itself() -> None:
    assert fact(Kind.PHRASE, "need not tell").is_in("Libraries need not tell anyone.")
    assert not fact(Kind.PHRASE, "need not tell").is_in("Libraries need to tell the owner.")


def test_any_accepted_wording_is_enough() -> None:
    assert fact(Kind.PHRASE, "at once", "immediately").is_in("Tell them immediately.")


@pytest.mark.parametrize(
    ("kind", "accepted", "bound"),
    [
        (Kind.DURATION, "soon", None),
        (Kind.DURATION, "2 or 3 days, or 4 days", None),
        (Kind.AMOUNT, "60000", None),
        (Kind.PHRASE, "...", None),
        (Kind.PHRASE, "lend", Bound.AT_MOST),
    ],
)
def test_a_fact_that_cannot_be_checked_is_refused(
    kind: Kind, accepted: str, bound: Bound | None
) -> None:
    with pytest.raises(ValidationError):
        fact(kind, accepted, bound=bound)


@given(st.integers(1, 99), st.integers(1, 99), st.sampled_from(["day", "month", "year"]))
def test_only_equal_numbers_match(one: int, other: int, unit: str) -> None:
    text = f"The limit is {other} {unit}s."

    assert fact(Kind.DURATION, f"{one} {unit}s").is_in(text) is (one == other)
