"""Tests for the values in a text. packages/evals/tests/test_facts.py has many more."""

import pytest

from niyam_core.values import Bound, Found, amounts, bound_before, durations, plain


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
