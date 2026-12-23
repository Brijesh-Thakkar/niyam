"""Tests for the check of an answer (PRD 7.5). The rule is invented."""

import json
from typing import Any

import pytest

from niyam_training.answer_format import ANSWER_SCHEMA, Verdict, check, matches_schema

PARAGRAPHS = {
    "elm/1@v1": "A member may keep a book for 14 days. The desk stamps the date.",
    "oak/2@v1": "A member may keep a book for 30 days.",
}
QUOTE = {"paragraph_id": "elm/1@v1", "text": "A member may keep a book for 14 days."}
CLAIM = {"text": "The limit is 14 days.", "quote_indexes": [0], "essential": True}
GOOD: dict[str, Any] = {"quotes": [QUOTE], "claims": [CLAIM], "conditions": [], "missing": None}
REFUSAL: dict[str, Any] = {
    "quotes": [],
    "claims": [],
    "conditions": [],
    "missing": "The limit isn't in the paragraphs.",
}


def verdict(answer: object, *, must_refuse: bool = False) -> Verdict:
    text = answer if isinstance(answer, str) else json.dumps(answer)
    return check(text, PARAGRAPHS, must_refuse=must_refuse)


def test_a_good_answer_is_good() -> None:
    found = verdict(GOOD)

    assert found.good
    assert found.quotes == 1
    assert found.as_dict()["good"] is True


def test_a_good_refusal_is_good() -> None:
    found = verdict(REFUSAL, must_refuse=True)

    assert found.good
    assert found.refused
    assert not found.quotes_exact


def test_an_answer_where_a_refusal_was_due() -> None:
    found = verdict(GOOD, must_refuse=True)

    assert found.schema_valid
    assert not found.refused
    assert not found.refusal_right
    assert not found.good


def test_a_refusal_where_an_answer_was_due() -> None:
    found = verdict(REFUSAL)

    assert found.schema_valid
    assert found.refused
    assert not found.refusal_right
    assert not found.good


@pytest.mark.parametrize(
    "quote",
    [
        {**QUOTE, "text": "A member may keep a book for 15 days."},
        {**QUOTE, "text": "a member may keep a book for 14 days."},
        {**QUOTE, "paragraph_id": "oak/2@v1"},
        {**QUOTE, "paragraph_id": "elm/9@v1"},
        {**QUOTE, "text": ""},
        {**QUOTE, "text": " "},
    ],
)
def test_a_quote_that_is_not_exact(quote: dict[str, str]) -> None:
    for quotes in ([quote], [QUOTE, quote]):
        found = verdict(GOOD | {"quotes": quotes})
        assert found.schema_valid
        assert not found.quotes_exact
        assert not found.good


@pytest.mark.parametrize("indexes", [[], [1], [-1], [0, 1]])
def test_a_claim_without_its_quote(indexes: list[int]) -> None:
    found = verdict(GOOD | {"claims": [CLAIM | {"quote_indexes": indexes}]})

    assert found.schema_valid
    assert not found.claims_supported
    assert not found.good


def without(name: str) -> dict[str, Any]:
    return {key: value for key, value in GOOD.items() if key != name}


@pytest.mark.parametrize(
    "answer",
    [
        *(without(name) for name in GOOD),
        GOOD | {"extra": 1},
        GOOD | {"quotes": [{**QUOTE, "extra": 1}]},
        GOOD | {"quotes": [{"text": "x"}]},
        GOOD | {"claims": [CLAIM | {"quote_indexes": ["0"]}]},
        GOOD | {"claims": [CLAIM | {"quote_indexes": [True]}]},
        GOOD | {"claims": [CLAIM | {"essential": 1}]},
        GOOD | {"claims": [CLAIM] * 6},
        GOOD | {"conditions": None},
        GOOD | {"missing": 4},
        [],
        None,
        "[1]",
    ],
)
def test_json_that_does_not_match_the_schema(answer: object) -> None:
    assert verdict("null" if answer is None else answer) == Verdict(json_valid=True)


@pytest.mark.parametrize("text", ["", "{", "Sure!", f"```json\n{json.dumps(GOOD)}\n```"])
def test_text_that_is_not_json(text: str) -> None:
    assert verdict(text) == Verdict()


def test_neither_an_answer_nor_a_refusal() -> None:
    empty = REFUSAL | {"missing": None}

    assert not verdict(empty, must_refuse=True).good
    assert not verdict(empty).good


def test_the_schema_is_strict_at_every_level() -> None:
    def objects(schema: dict[str, Any]) -> list[dict[str, Any]]:
        found = [schema] if schema.get("type") == "object" else []
        parts = [*schema.get("properties", {}).values()]
        if "items" in schema:
            parts.append(schema["items"])
        return found + [inner for part in parts for inner in objects(part)]

    levels = objects(ANSWER_SCHEMA)
    assert len(levels) == 3
    for level in levels:
        assert level["additionalProperties"] is False
        assert level["required"] == list(level["properties"])


def test_an_unknown_type_is_an_error() -> None:
    with pytest.raises(ValueError, match="number"):
        matches_schema(1, {"type": "number"})
