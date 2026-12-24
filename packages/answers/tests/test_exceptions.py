"""Tests for the exceptions of a rule (PRD 7.6). Every rule is invented."""

import pytest

from niyam_answers.exceptions import missing_exceptions

RULE = "A library shall repair a book, unless its owner asks for it back. It may lend it."


@pytest.mark.parametrize(
    "answer",
    [
        "A library must repair a book, unless the owner wants it back.",
        "A library must repair a book.\nNot if the owner asks for it.",
    ],
)
def test_a_mentioned_exception_is_enough(answer: str) -> None:
    assert missing_exceptions(RULE, answer) == []


def test_a_missing_exception_is_named() -> None:
    assert missing_exceptions(RULE, "A library must repair a book.") == [
        "unless its owner asks for it back."
    ]


@pytest.mark.parametrize(
    "rule",
    [
        "A member pays, unless the context otherwise requires.",
        "The information provided by a member is kept.",
        "A library lends books.",
    ],
)
def test_some_words_only_look_like_an_exception(rule: str) -> None:
    assert missing_exceptions(rule, "Something else.") == []


@pytest.mark.parametrize(
    "rule",
    [
        "A member pays. Provided that a child pays nothing.",
        "A member pays. This shall not apply to a child.",
        "A member pays. A child is exempt.",
        "A member pays, except a child.",
    ],
)
def test_every_way_to_make_an_exception(rule: str) -> None:
    assert missing_exceptions(rule, "A member pays.")
    assert missing_exceptions(rule, "A member pays. A child pays nothing.") == []
