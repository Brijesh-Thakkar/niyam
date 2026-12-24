"""Tests for the answer format (PRD 7.5, SEC-07)."""

import json
from typing import Any

import pytest

from niyam_answers.draft import ANSWER_SCHEMA, BrokenDraftError, read_draft
from niyam_training.answer_format import ANSWER_SCHEMA as TRAINING_SCHEMA

GOOD: dict[str, Any] = {
    "quotes": [{"paragraph_id": "town-2025/4@v1", "text": "twelve books"}],
    "claims": [{"text": "Twelve books.", "quote_indexes": [0], "essential": True}],
    "conditions": [],
    "missing": None,
}


def test_a_good_answer_is_read_from_text_or_an_object() -> None:
    assert read_draft(json.dumps(GOOD)) == read_draft(GOOD)
    assert read_draft(GOOD).claims[0].quote_indexes == [0]


def test_the_small_model_learns_the_same_format() -> None:
    assert ANSWER_SCHEMA == TRAINING_SCHEMA


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "I can't answer.",
        f"Here you are: {json.dumps(GOOD)}",
        f"```json\n{json.dumps(GOOD)}\n```",
        json.dumps(GOOD)[:-5],
        "[" * 100_000,
        "[]",
        {**GOOD, "html": "<b>"},
        {name: value for name, value in GOOD.items() if name != "missing"},
        {**GOOD, "claims": GOOD["claims"] * 6},
        {**GOOD, "claims": [{**GOOD["claims"][0], "essential": "yes"}]},
        {**GOOD, "claims": [{**GOOD["claims"][0], "text": " "}]},
        {**GOOD, "claims": [{**GOOD["claims"][0], "quote_indexes": ["0"]}]},
        {**GOOD, "quotes": [{"paragraph_id": "x", "text": "y" * 5_000}]},
    ],
)
def test_anything_else_is_broken_and_never_repaired(content: object) -> None:
    with pytest.raises(BrokenDraftError) as caught:
        read_draft(content)
    assert "<b>" not in str(caught.value)
