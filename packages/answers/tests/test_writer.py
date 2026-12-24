"""Tests for plain RAG's writer, which only the evaluation uses."""

from datetime import date

import pytest

from fake_answers import FakeChat, draft
from niyam_answers.chat import Usage
from niyam_answers.verifier import Passage
from niyam_answers.writer import Request, Writer, write_unchecked

REQUEST = Request(
    "How long?", "Libraries", date(2027, 1, 5), (Passage("a/1", 1, ("I",), "1. Five years."),)
)


def test_an_unchecked_draft_can_be_wrong_but_not_broken() -> None:
    wrong = draft(("Nine years.", [("b/2@v7", "Nine years")]))
    found = write_unchecked(Writer(FakeChat(wrong)), REQUEST, Usage())

    assert found is not None
    assert found.model_dump() == wrong


@pytest.mark.parametrize(("second", "is_none"), [("{", True), (draft(missing="x"), False)])
def test_it_gets_the_same_second_try(second: object, is_none: bool) -> None:
    usage = Usage()

    assert (write_unchecked(Writer(FakeChat("{", second)), REQUEST, usage) is None) == is_none
    assert usage.calls == 2


def test_each_paragraph_has_its_name_and_its_headings() -> None:
    chat = FakeChat(draft(missing="x"))
    Writer(chat).write(REQUEST, Usage())

    assert chat.data(0)["paragraphs"] == [
        {"paragraph_id": "a/1@v1", "headings": ["I"], "text": "1. Five years."}
    ]
