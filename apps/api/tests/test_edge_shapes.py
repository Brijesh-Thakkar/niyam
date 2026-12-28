"""Tests that the words in the Worker's strict checks are the ones that the API uses."""

import re
from collections.abc import Iterable

import pytest

from local_postgres import REPOSITORY
from niyam_answers.answer import CHECKS, Reason
from niyam_answers.question import MOST_CHARACTERS, Problem
from niyam_api.answer_store import Failure, Limit
from niyam_api.schemas import Kind
from niyam_api.states import State
from niyam_core.entities import Entity
from niyam_corpus.dates import Status

SOURCE = REPOSITORY / "apps" / "edge" / "src"
QUESTION = (SOURCE / "question.ts").read_text()
META = (SOURCE / "meta.ts").read_text()


def words(text: str) -> list[str]:
    return re.findall(r'"([a-z_]+)"', text)


@pytest.mark.parametrize(
    ("name", "source", "expected"),
    [
        ("STATES", QUESTION, State),
        ("REASONS", QUESTION, [*Reason, *Limit, *Failure]),
        ("STATUSES", QUESTION, Status),
        ("CHECKS", QUESTION, CHECKS),
        ("ENTITY_TYPES", META, Entity),
    ],
)
def test_the_worker_knows_every_word(name: str, source: str, expected: Iterable[str]) -> None:
    found = re.search(rf"const {name} = \[(.*?)\] as const", source, re.DOTALL)

    assert found
    assert sorted(words(found[1])) == sorted(str(one) for one in expected)


@pytest.mark.parametrize(("field", "expected"), [("problem", Problem), ("kind", Kind)])
def test_the_worker_knows_every_kind(field: str, expected: Iterable[str]) -> None:
    found = re.search(rf"{field}: oneOf\((.*?)\)", QUESTION)

    assert found
    assert sorted(words(found[1])) == sorted(str(one) for one in expected)


def test_a_question_has_the_same_length_everywhere() -> None:
    assert f"MOST_CHARACTERS = {MOST_CHARACTERS};" in QUESTION
