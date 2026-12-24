"""Tests for the words around a quote. Every rule is invented."""

import pytest

from niyam_answers.exact import Span, find
from niyam_answers.rule_text import (
    around,
    introductions,
    narrowest,
    own_text,
    sentences,
    without_labels,
)
from niyam_retrieval.corpus import Scope, in_force
from verifier_set import ENTITIES, invented_corpus

DAY = next(iter(invented_corpus().parts.values())).dates.valid_from


@pytest.fixture(scope="module")
def scope() -> Scope:
    assert DAY
    return in_force(invented_corpus(), ENTITIES["town"], DAY)


@pytest.mark.parametrize(
    ("quote", "whole"),
    [
        ("shall lend", "It shall lend no atlas"),
        ("pays Rs. 50", "A member pays Rs. 50 for No. 5."),
        ("a book; and", "keep a book; and close."),
        ("for No. 5. It shall", "A member pays Rs. 50 for No. 5. It shall lend no atlas"),
    ],
)
def test_a_quote_grows_to_whole_sentences(quote: str, whole: str) -> None:
    text = "A member pays Rs. 50 for No. 5. It shall lend no atlas\nkeep a book; and close."
    span = find(quote, text)

    assert span is not None
    assert sentences(text, span) == whole


def test_a_quote_goes_down_to_the_smallest_part(scope: Scope) -> None:
    outer = scope.parts["town-2025/4"]
    span = find("keep a copy of the letter", outer.text)
    assert span is not None
    part, inner = narrowest(scope, outer, span)

    assert part.paragraph_id == "town-2025/4(2)"
    assert inner.of(part.text) == span.of(outer.text)
    both = Span(0, len(outer.text))
    assert narrowest(scope, outer, both) == (outer, both)


def test_the_own_words_of_a_part_leave_out_its_items(scope: Scope) -> None:
    deposit = scope.parts["town-2025/13"]
    lead = find("The deposit for a map", deposit.text)
    item = find("a small map", deposit.text)
    assert lead is not None
    assert item is not None

    assert "small map" not in own_text(scope, deposit, lead)
    assert "a school pays half" in own_text(scope, deposit, lead)
    assert "small map" in own_text(scope, deposit, item)
    assert "large map" not in own_text(scope, deposit, item)


def test_an_item_has_the_words_around_it(scope: Scope) -> None:
    item = scope.parts["town-2025/4(2)"]
    span = Span(4, 10)

    assert list(introductions(scope, item, span)) == ["A library shall:"]
    assert [part.paragraph_id for part, _ in around(scope, item, span)] == [
        "town-2025/4(2)",
        "town-2025/4",
    ]


def test_a_list_without_numbers_of_its_own_has_an_introduction(scope: Scope) -> None:
    whole = scope.parts["town-2025/13"]
    span = find("a large map", whole.text)
    assert span is not None

    assert list(introductions(scope, whole, span)) == [
        "(1) a small map:",
        "The deposit for a map is as follows:",
    ]


def test_labels_are_left_out() -> None:
    assert without_labels("4. Shall: (1) pay 50 (a) or 5.").split() == [
        "Shall:",
        "pay",
        "50",
        "or",
        "5.",
    ]
