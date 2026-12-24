"""Tests for the calls to the two language models."""

from collections.abc import Mapping
from dataclasses import dataclass

import pytest

from niyam_answers.chat import (
    CHECKER_MODEL,
    MOST_TOKENS_OUT,
    WRITER_MODEL,
    ModelFailedError,
    Usage,
    ask,
    chat_body,
)

SCHEMA = {"type": "object"}


@dataclass(frozen=True)
class Reply:
    result: object
    problem: str = ""
    tokens_in: int | None = 10
    tokens_out: int | None = 5
    neurons: float = 0.5


@dataclass(frozen=True)
class Service:
    reply: Reply

    def run(self, _: str, body: Mapping[str, object], max_tokens_out: int = 0) -> Reply:
        assert body
        assert max_tokens_out == MOST_TOKENS_OUT
        return self.reply


def test_the_writer_and_the_checker_are_from_two_families() -> None:
    assert WRITER_MODEL.split("/")[1] != CHECKER_MODEL.split("/")[1]


def test_each_model_gets_the_schema_in_its_own_way() -> None:
    writer = chat_body(WRITER_MODEL, [], SCHEMA, "answer")
    checker = chat_body(CHECKER_MODEL, [], SCHEMA, "verdicts")

    assert writer["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "answer", "schema": SCHEMA, "strict": True},
    }
    assert checker["response_format"] == {"type": "json_schema", "json_schema": SCHEMA}
    assert "tools" not in writer | checker
    assert writer["max_completion_tokens"] == checker["max_tokens"] == MOST_TOKENS_OUT


@pytest.mark.parametrize(
    ("result", "content"),
    [
        ({"choices": [{"message": {"content": "x"}, "finish_reason": "stop"}]}, "x"),
        ({"choices": [{"message": {"content": "x"}, "finish_reason": "length"}]}, None),
        ({"response": {"a": 1}}, {"a": 1}),
        ({"other": "x"}, None),
        (None, None),
    ],
)
def test_the_text_is_found_unless_it_was_cut_off(result: object, content: object) -> None:
    usage = Usage()

    assert ask(Service(Reply(result)), "m", {"a": 1}, usage) == content
    assert (usage.calls, usage.tokens_in, usage.tokens_out, usage.neurons) == (1, 10, 5, 0.5)


def test_a_failed_call_is_an_error_and_still_counts() -> None:
    usage = Usage()

    with pytest.raises(ModelFailedError, match="m didn't work: refused"):
        ask(Service(Reply(None, "refused", None, None)), "m", {"a": 1}, usage)
    assert usage.models == {"m": 1}
