"""Tests for the values in a text. packages/evals/tests/test_facts.py has many more."""

import pytest

from niyam_core.values import Bound, Found, amounts, bound_before, durations, numbers, plain


def test_a_value_knows_its_place() -> None:
    text = plain("Pay within 30 days, or two years later.")

    assert [text[one.start : one.end] for one in durations(text)] == ["30 days", "2 years"]


def test_an_amount_has_its_currency() -> None:
    assert list(amounts("rs. 1 lakh")) == [Found(("INR", 100_000), 0, 10)]


@pytest.mark.parametrize(
    ("before", "bound"),
    [("not less than ", Bound.AT_LEAST), ("not more than ", Bound.AT_MOST), ("after ", None)],
)
def test_the_side_of_a_limit(before: str, bound: Bound | None) -> None:
    assert bound_before(before) is bound


@pytest.mark.parametrize(
    ("words", "digits"),
    [
        ("one hundred and eighty days", "180 days"),
        ("two hundred rupees", "200 rupees"),
        ("One Hundred Twenty-Five", "125"),
        ("a hundred books", "a hundred books"),
        ("one and two", "1 and 2"),
        ("one hundred thousand rupees", "100 thousand rupees"),
    ],
)
def test_hundreds_in_words(words: str, digits: str) -> None:
    assert plain(words) == digits


def test_a_comma_after_a_number_is_no_part_of_it() -> None:
    assert list(amounts("under 5, 6 and 7")) == []
    assert [one.value for one in numbers("5, 6 and 1,00,000,")] == [(5.0,), (6.0,), (100_000.0,)]
