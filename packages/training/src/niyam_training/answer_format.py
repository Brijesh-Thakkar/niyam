"""The answer format of PRD 7.5, and a check of one answer. Code decides, never a model."""

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass

MAX_CLAIMS = 5


def _object(properties: dict[str, object]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_TEXT = {"type": "string"}
ANSWER_SCHEMA = _object(
    {
        "quotes": {"type": "array", "items": _object({"paragraph_id": _TEXT, "text": _TEXT})},
        "claims": {
            "type": "array",
            "maxItems": MAX_CLAIMS,
            "items": _object(
                {
                    "text": _TEXT,
                    "quote_indexes": {"type": "array", "items": {"type": "integer"}},
                    "essential": {"type": "boolean"},
                }
            ),
        },
        "conditions": {"type": "array", "items": _TEXT},
        "missing": {"type": ["string", "null"]},
    }
)


@dataclass(frozen=True)
class Verdict:
    """What is right about one answer."""

    json_valid: bool = False
    schema_valid: bool = False
    quotes: int = 0
    quotes_exact: bool = False
    """There is at least one quote, and each is an exact part of its paragraph."""
    claims_supported: bool = False
    """There is at least one claim, and each points to quotes that exist."""
    refused: bool = False
    refusal_right: bool = False
    """It refused when it should, and only then."""

    @property
    def good(self) -> bool:
        """Say whether everything that matters for this question is right."""
        grounded = self.refused or (self.quotes_exact and self.claims_supported)
        return self.schema_valid and self.refusal_right and grounded

    def as_dict(self) -> dict[str, object]:
        """Return every field, for a results file."""
        return asdict(self) | {"good": self.good}


def matches_schema(value: object, schema: Mapping[str, object] = ANSWER_SCHEMA) -> bool:
    """Check a value against the few parts of JSON Schema that ``ANSWER_SCHEMA`` uses."""
    kinds = schema["type"]
    if isinstance(kinds, list):
        return any(matches_schema(value, {**schema, "type": kind}) for kind in kinds)
    match kinds:
        case "object":
            properties = schema["properties"]
            assert isinstance(properties, dict)  # noqa: S101 - for the type checker
            return (
                isinstance(value, dict)
                and value.keys() == properties.keys()
                and all(matches_schema(value[name], part) for name, part in properties.items())
            )
        case "array":
            items, most = schema["items"], schema.get("maxItems")
            assert isinstance(items, dict)  # noqa: S101 - for the type checker
            return (
                isinstance(value, list)
                and (not isinstance(most, int) or len(value) <= most)
                and all(matches_schema(item, items) for item in value)
            )
        case "string":
            return isinstance(value, str)
        case "integer":
            return type(value) is int  # True is an int in Python, but not in JSON
        case "boolean":
            return isinstance(value, bool)
        case "null":
            return value is None
    raise ValueError(f"ANSWER_SCHEMA has a type that this check doesn't know: {kinds}")


def check(text: str, paragraphs: Mapping[str, str], *, must_refuse: bool) -> Verdict:
    """Check an answer against the paragraphs that the model was given."""
    try:
        answer = json.loads(text)
    except ValueError:
        return Verdict()
    if not matches_schema(answer):
        return Verdict(json_valid=True)

    quotes, claims = answer["quotes"], answer["claims"]
    exact = [
        bool(quote["text"].strip()) and quote["text"] in paragraphs.get(quote["paragraph_id"], "")
        for quote in quotes
    ]
    supported = [
        bool(claim["quote_indexes"])
        and all(0 <= index < len(quotes) for index in claim["quote_indexes"])
        for claim in claims
    ]
    refused = not claims and bool((answer["missing"] or "").strip())
    return Verdict(
        json_valid=True,
        schema_valid=True,
        quotes=len(quotes),
        quotes_exact=bool(exact) and all(exact),
        claims_supported=bool(supported) and all(supported),
        refused=refused,
        refusal_right=refused == must_refuse,
    )
