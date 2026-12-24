"""Invented rules, and questions about them, for tests. Nothing here is RBI's text.

The IDs start with names of real pages, because those say which type of institution a rule is for.
"""

from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any

from niyam_corpus.dates import Basis, BasisKind, Dates, Source
from niyam_corpus.versions import Version
from niyam_evals.questions import Draft, Rules, read_rules

DAY = date(2026, 12, 24)
START = date(2025, 11, 28)
BANK = "cb-kyc-2025/4(2)"
TWIN = "ucb-kyc-2025/3(2)"
FREE = "cb-kyc-2025/12"
TEXTS = {
    BANK: "(2) A library shall lend a member not more than 12 books for two years.",
    TWIN: "(2) A library shall lend a member not more than 5 books for two years.",
    FREE: "12. A library shall not charge a member for a reminder.",
    "cb-kyc-2025/5": "5. A library shall close at noon.",
}


def version(name: str, text: str, start: date | None = START, end: date | None = None) -> Version:
    """Make one version of an invented paragraph."""
    sources = (Source(name, "1", "invented"),)
    started = Basis(BasisKind.STATED, sources) if start else None
    ended = Basis(BasisKind.NEW_TEXT, sources) if end else None
    return Version(
        paragraph_id=name,
        parent_id=None,
        kind="paragraph",
        headings=(),
        text=text,
        original_sha256="0" * 64,
        dates=Dates(start, started, end, ended),
        known_from=datetime(2026, 12, 1, tzinfo=UTC),
    )


def rules(changes: Mapping[str, str] | None = None) -> Rules:
    """All the invented rules. One has an old version, and one starts later."""
    texts = {**TEXTS, **(changes or {})}
    return read_rules(
        [
            version("cb-kyc-2025/5", "5. A library shall close at ten.", date(2025, 1, 1), START),
            *(version(name, text) for name, text in texts.items()),
            version("cb-kyc-2025/6", "6. A library shall open on Sunday.", date(2027, 4, 1)),
        ]
    )


def draft(number: int, **changes: object) -> Draft:
    """Make a question about one rule. Changes replace fields."""
    fields: dict[str, Any] = {
        "question_id": f"q_{number:02}",
        "family": "single",
        "entity_type": "commercial_bank",
        "as_of": DAY,
        "question": "How many books can one person take home?",
        "expected": "answer",
        "gold": [{"paragraph_id": BANK, "quote": "not more than 12 books"}],
        "required_facts": [{"kind": "number", "accepted": ["12"], "bound": "at most"}],
        "written_by": "an invented person",
    }
    return Draft.model_validate({**fields, **changes})


def twins(number: int, pair: str) -> list[Draft]:
    """Make a pair whose answers differ: 12 books and 5 books."""
    other = {"kind": "number", "accepted": ["5"], "why": "the limit of the other type"}
    mine = {"kind": "number", "accepted": ["12"], "why": "the limit of the other type"}
    return [
        draft(number, family="twin", pair_id=pair, forbidden_facts=[other]),
        draft(
            number + 1,
            family="twin",
            pair_id=pair,
            entity_type="urban_cooperative_bank",
            gold=[{"paragraph_id": TWIN, "quote": "not more than 5 books"}],
            required_facts=[{"kind": "number", "accepted": ["5"], "bound": "at most"}],
            forbidden_facts=[mine],
        ),
    ]


def refusal(number: int, reason: str = "not_held") -> Draft:
    """Make a question to refuse. One with a false assumption has a correction."""
    fields: dict[str, Any] = {"family": "refuse", "expected": "refuse", "reason": reason}
    fields |= {"gold": [], "required_facts": []}
    if reason == "false_assumption":
        fields["question"] = "What is the highest fee for a reminder?"
        fields["gold"] = [{"paragraph_id": FREE, "quote": "shall not charge a member"}]
        fields["required_facts"] = [{"kind": "phrase", "accepted": ["not charge", "free"]}]
    return draft(number, **fields)


def whole_set() -> list[Draft]:
    """Make the smallest set with every family on both sides of the split."""
    return [
        draft(1),
        *twins(2, "p_1"),
        refusal(4),
        draft(5),
        *twins(6, "p_2"),
        refusal(8, "false_assumption"),
    ]


SPLIT = {f"q_{number:02}": "development" if number < 5 else "test" for number in range(1, 9)}
