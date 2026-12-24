"""The support check: a model of another family compares each claim with its quotes (ANS-11)."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from niyam_answers.chat import (
    CHECKER_MODEL,
    ChatService,
    Message,
    ModelFailedError,
    Usage,
    ask,
    chat_body,
)
from niyam_answers.prompts import CHECKER


class Support(StrEnum):
    """What the checker says. Everything except the first is dropped."""

    SUPPORTED = "supported"
    PARTLY = "partly"
    NOT_SUPPORTED = "not_supported"


@dataclass(frozen=True)
class Statement:
    """A claim or a condition, with RBI's words from the database."""

    name: str
    text: str
    quotes: tuple[str, ...]
    introduction: str


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Verdict(_Strict):
    id: str
    verdict: Support


class _Verdicts(_Strict):
    verdicts: Annotated[list[_Verdict], Field(max_length=50)]


VERDICTS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "verdict": {"type": "string", "enum": [one.value for one in Support]},
                },
                "required": ["id", "verdict"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["verdicts"],
    "additionalProperties": False,
}


def check_support(
    service: ChatService, statements: Sequence[Statement], usage: Usage
) -> dict[str, Support]:
    """Return a verdict for every statement. After two unusable replies there is no answer."""
    if not statements:
        return {}
    data = {
        "statements": [
            {
                "id": one.name,
                "statement": one.text,
                "quotes": list(one.quotes),
                "introduction": one.introduction,
            }
            for one in statements
        ]
    }
    messages: list[Message] = [
        {"role": "system", "content": CHECKER.text},
        {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
    ]
    body = chat_body(CHECKER_MODEL, messages, VERDICTS_SCHEMA, "verdicts")
    names = [one.name for one in statements]
    for _ in range(2):
        found = _read(ask(service, CHECKER_MODEL, body, usage))
        if sorted(one.id for one in found) == sorted(names):
            return {one.id: one.verdict for one in found}
    raise ModelFailedError(f"{CHECKER_MODEL} didn't give one verdict for each claim")


def _read(content: object) -> list[_Verdict]:
    if isinstance(content, dict):
        content = json.dumps(content)
    try:
        return _Verdicts.model_validate_json(content if isinstance(content, str) else "").verdicts
    except ValidationError:
        return []
