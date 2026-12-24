"""Tests for finding a quote letter for letter (PRD 7.6, Appendix C). Every rule is invented."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from niyam_answers.exact import find

RULE = (
    "7. The library\N{RIGHT SINGLE QUOTATION MARK}s fee is ₹50 \N{EN DASH} or ₹1,500.  It\n"
    "may not change."
)


@pytest.mark.parametrize(
    ("quote", "words"),
    [
        ("The library's fee is ₹50", "The library\N{RIGHT SINGLE QUOTATION MARK}s fee is ₹50"),
        ("fee is ₹ 50 - or ₹1,500.", "fee is ₹50 \N{EN DASH} or ₹1,500."),
        ("It may  not\nchange", "It\nmay not change"),
        ("  may not  ", "may not"),
        ("may\u200b not", "may not"),
    ],
)
def test_the_stored_words_come_back_and_not_the_given_ones(quote: str, words: str) -> None:
    span = find(quote, RULE)

    assert span is not None
    assert span.of(RULE) == words


@pytest.mark.parametrize(
    "quote",
    [
        "the library's fee",  # another case
        "The librarys fee",
        "may change",
        "maynot change",
        "ay not change",  # half a word
        "It may no",
        "fee is ₹5",
        "₹1,50 0",
        "or ₹1",
        "500. It",  # half a number
        "change",  # one word
        "",
        " - ",
    ],
)
def test_anything_else_is_not_found(quote: str) -> None:
    assert find(quote, RULE) is None


def test_a_raised_digit_is_no_digit() -> None:
    assert find("in 10² rooms", "in 102 rooms") is None
    assert find("part 1.5 here", "part 1. 5 here") is None


@given(st.text(alphabet="ab 1.,-\u2019\n", max_size=30), st.data())
def test_every_whole_part_of_a_text_is_found(text: str, data: st.DataObject) -> None:
    words = text.split()
    if len(words) < 2:
        return
    start = data.draw(st.integers(0, len(words) - 2))
    quote = " ".join(words[start : data.draw(st.integers(start + 2, len(words)))])
    span = find(quote, text)

    # Without letters or digits there is nothing to find.
    if any(one.isalnum() for one in quote):
        assert span is not None
        assert find(span.of(text), text) == span or len(span.of(text).split()) < 2
