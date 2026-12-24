"""The answer format of PRD 7.5, and the strict reading of what the writer sent (SEC-07)."""

import json
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

MOST_CLAIMS = 5
MOST_WORDS = 40
MOST_CONDITIONS = 5

_Text = Annotated[str, StringConstraints(min_length=1, max_length=4_000, pattern=r"\S")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Quote(_Strict):
    """Words that the writer says it copied. Nothing here is ever shown as RBI's words."""

    paragraph_id: str = Field(max_length=200)
    text: _Text


class DraftClaim(_Strict):
    """One sentence, before any check."""

    text: _Text
    quote_indexes: Annotated[list[int], Field(max_length=20)]
    essential: bool


class Draft(_Strict):
    """What the writer sent."""

    quotes: Annotated[list[Quote], Field(max_length=20)]
    claims: Annotated[list[DraftClaim], Field(max_length=MOST_CLAIMS)]
    conditions: Annotated[list[_Text], Field(max_length=MOST_CONDITIONS)]
    missing: Annotated[str, Field(max_length=4_000)] | None


class BrokenDraftError(Exception):
    """The output can't be used. The message is for the writer, and is written here."""


def _object(**properties: object) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _list(items: object, **more: object) -> dict[str, object]:
    return {"type": "array", "items": items, **more}


_TEXT = {"type": "string"}
ANSWER_SCHEMA = _object(
    quotes=_list(_object(paragraph_id=_TEXT, text=_TEXT)),
    claims=_list(
        _object(
            text=_TEXT, quote_indexes=_list({"type": "integer"}), essential={"type": "boolean"}
        ),
        maxItems=MOST_CLAIMS,
    ),
    conditions=_list(_TEXT),
    missing={"type": ["string", "null"]},
)
"""What we ask Workers AI to follow. ``Draft`` is what we accept, and it is stricter."""


def read_draft(content: object) -> Draft:
    """Read the writer's output. Nothing is repaired or guessed."""
    if isinstance(content, dict):  # Workers AI can return the object itself
        content = json.dumps(content)
    if not isinstance(content, str):
        raise BrokenDraftError("There was no text.")
    try:
        json.loads(content)
    except ValueError, RecursionError:
        raise BrokenDraftError("It wasn't one valid JSON object and nothing else.") from None
    try:
        return Draft.model_validate_json(content)
    except ValidationError as error:
        places = {".".join(map(str, one["loc"])) or "the object" for one in error.errors()[:5]}
        raise BrokenDraftError(
            f"The JSON didn't follow the format, at: {', '.join(sorted(places))[:300]}."
        ) from None
