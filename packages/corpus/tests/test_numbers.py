"""Tests for reading printed numbers."""

import pytest

from niyam_corpus.numbers import (
    Number,
    Style,
    comes_after,
    item_number,
    paragraph_number,
    split_paragraph_label,
)


@pytest.mark.parametrize(
    ("text", "label"),
    [("1. Books", "1"), ("[62A. Books", "62A"), ("117. [***]", "117"), ("45.", "45")],
)
def test_a_paragraph_number_is_read(text: str, label: str) -> None:
    found = paragraph_number(text)

    assert found
    assert found.label == label


@pytest.mark.parametrize(
    "text",
    ["2.5 per cent", "2025", "(1) Books", "A. Books", "a. Books", "1500. Books", "", "1 Books"],
)
def test_other_text_has_no_paragraph_number(text: str) -> None:
    assert paragraph_number(text) is None


@pytest.mark.parametrize(
    ("text", "label", "readings"),
    [
        ("(1) x", "(1)", [Number(Style.DIGIT, 1)]),
        ("(1A) x", "(1A)", [Number(Style.DIGIT, 1, "A")]),
        ("(iv) x", "(iv)", [Number(Style.ROMAN, 4)]),
        ("(xix) x", "(xix)", [Number(Style.ROMAN, 19)]),
        ("(xlii) x", "(xlii)", [Number(Style.ROMAN, 42)]),
        ("(via) x", "(via)", [Number(Style.ROMAN, 6, "a")]),
        ("(viib) x", "(viib)", [Number(Style.ROMAN, 7, "b")]),
        ("(ii) x", "(ii)", [Number(Style.ROMAN, 2)]),
        ("(i) x", "(i)", [Number(Style.ROMAN, 1), Number(Style.LETTER, 9)]),
        ("(b) x", "(b)", [Number(Style.LETTER, 2)]),
        ("(bb) x", "(bb)", [Number(Style.LETTER, 28)]),
        ("[(a)x", "(a)", [Number(Style.LETTER, 1)]),
        ("a. x", "(a)", [Number(Style.LETTER_DOT, 1)]),
        ("ii. x", "(ii)", [Number(Style.ROMAN_DOT, 2)]),
    ],
)
def test_an_item_number_is_read(text: str, label: str, readings: list[Number]) -> None:
    found = item_number(text)

    assert found
    assert (found.label, list(found.readings)) == (label, readings)


@pytest.mark.parametrize(
    "text", ["(books) x", "(A Reader) x", "(2025) x", "viz. x", "x", "a.b", ""]
)
def test_other_text_has_no_item_number(text: str) -> None:
    assert item_number(text) is None


@pytest.mark.parametrize(
    ("last", "this", "expected"),
    [
        ("62", "63", True),
        ("62", "62A", True),
        ("62A", "62B", True),
        ("62B", "63", True),
        ("62", "64", False),
        ("62", "62B", False),
        ("62", "62", False),
        ("62", "63A", False),
        ("63", "62", False),
    ],
)
def test_what_comes_after(last: str, this: str, expected: bool) -> None:
    assert comes_after(split_paragraph_label(this), split_paragraph_label(last)) is expected


def test_only_numbers_of_one_list_follow_each_other() -> None:
    assert Number(Style.LETTER, 2).follows(Number(Style.LETTER, 1))
    assert not Number(Style.LETTER_DOT, 2).follows(Number(Style.LETTER, 1))
    assert Number(Style.ROMAN, 1).is_first
    assert not Number(Style.ROMAN, 1, "a").is_first
