"""Calls a language model on Workers AI, and finds its text in the reply.

Request formats: the model pages of https://developers.cloudflare.com/workers-ai/models/, read on
23 December 2026, and what `make try-workers-ai` found (results/phase-0/workers-ai.json).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

WRITER_MODEL = "@cf/google/gemma-4-26b-a4b-it"
CHECKER_MODEL = "@cf/openai/gpt-oss-20b"
"""Another family than the writer (ANS-11)."""
MOST_TOKENS_OUT = 1_500

type Message = dict[str, str]


class ModelFailedError(Exception):
    """A call failed, so there is no answer. The message holds no text of a model."""


class ChatReply(Protocol):
    """What one call gave."""

    @property
    def problem(self) -> str:
        """Empty if the call worked."""

    @property
    def result(self) -> object:
        """The model's output."""

    @property
    def tokens_in(self) -> int | None:
        """The tokens of the request, if they were reported."""

    @property
    def tokens_out(self) -> int | None:
        """The tokens of the answer, if they were reported."""

    @property
    def neurons(self) -> float:
        """An estimate of what the call cost."""


class ChatService(Protocol):
    """Something that calls Workers AI."""

    def run(self, model: str, body: Mapping[str, object], max_tokens_out: int = ...) -> ChatReply:
        """Call a model once."""


@dataclass
class Usage:
    """What the calls for one answer used."""

    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    neurons: float = 0.0
    models: dict[str, int] = field(default_factory=dict)
    """How many calls each model got."""


def chat_body(
    model: str, messages: Sequence[Message], schema: Mapping[str, object], name: str
) -> dict[str, object]:
    """Write the request. The two models take the schema and the token limit differently."""
    body: dict[str, object] = {"messages": list(messages), "temperature": 0}
    if model == WRITER_MODEL:
        wrapped = {"name": name, "schema": schema, "strict": True}
        return body | {
            "max_completion_tokens": MOST_TOKENS_OUT,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_schema", "json_schema": wrapped},
        }
    return body | {
        "max_tokens": MOST_TOKENS_OUT,
        "response_format": {"type": "json_schema", "json_schema": schema},
    }


def ask(service: ChatService, model: str, body: Mapping[str, object], usage: Usage) -> object:
    """Call the model once and return its text, or None if there is none or it was cut off."""
    reply = service.run(model, body, MOST_TOKENS_OUT)
    usage.calls += 1
    usage.models[model] = usage.models.get(model, 0) + 1
    usage.tokens_in += reply.tokens_in or 0
    usage.tokens_out += reply.tokens_out or 0
    usage.neurons += reply.neurons
    if reply.problem:
        raise ModelFailedError(f"{model} didn't work: {reply.problem}")
    match reply.result:
        case {"choices": [{"finish_reason": "length"}, *_]}:
            return None
        case {"choices": [{"message": {"content": content}}, *_]}:
            return content
        case {"response": content}:
            return content
    return None
