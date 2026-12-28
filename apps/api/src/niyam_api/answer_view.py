"""Turns a result into what is stored, and what is stored into what a visitor sees.

What is stored names a paragraph and places in its text. The words come from the release each time
that somebody looks (ANS-12, SEC-08), so the switch for rule text also covers old answers (LAW-05).
"""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date
from itertools import pairwise
from typing import Any

from sqlalchemy import Connection, text

from niyam_answers.answer import CHECKS, Answered, Outcome
from niyam_answers.exact import Span
from niyam_api.answer_store import Record
from niyam_api.schemas import AnswerOut, ClaimOut, Kind, ParagraphOut, PieceOut
from niyam_api.states import State
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_core.entities import Entity
from niyam_corpus.dates import Dates, status
from niyam_corpus.release import basis_from_json
from niyam_retrieval.models import RERANKER

_PARAGRAPH = text(
    "SELECT v.paragraph_id, v.version, v.headings, v.text_exact, v.valid_from, v.from_basis,"
    " v.valid_to, v.to_basis, o.title, o.reference"
    " FROM release_items i JOIN paragraph_versions v USING (paragraph_id, version)"
    " JOIN instruments o ON (o.instrument_id, o.original_sha256)"
    " = (v.instrument_id, v.original_sha256)"
    " WHERE i.release_id = :release AND v.paragraph_id = :name AND v.version = :version"
)


def record_of(result: Answered, neurons: float, ms: int) -> Record:
    """Choose what is kept (ANS-14). No text of a rule, and no reason that repeats a model."""
    dropped = [
        {"by": one.by, "checks": list(one.checks), "draft": one.draft} for one in result.dropped
    ]
    return Record(
        release=result.release,
        shown=_shown(result) if result.outcome is not Outcome.FAILED else None,
        evidence=[f"{one.paragraph_id}@v{one.version}" for one in result.evidence],
        checks={
            "passed": list(CHECKS) if result.outcome is Outcome.ANSWERED else [],
            "dropped": dropped,
            "best_score": result.best_score,
        },
        models={**result.models, "embedding": EMBEDDING_MODEL, "reranker": RERANKER},
        prompts=result.prompts,
        tokens_in=result.usage.tokens_in,
        tokens_out=result.usage.tokens_out,
        neurons=neurons,
        ms=ms,
    )


def _shown(result: Answered) -> dict[str, object]:
    names = [(one.part.paragraph_id, one.part.version) for one in result.paragraphs]
    claims = [
        {
            "text": claim.text,
            "citations": [
                [names.index((one.paragraph_id, one.version)), one.start, one.end]
                for one in claim.citations
            ],
            "changes_on": min(
                (one.changes_on.isoformat() for one in claim.citations if one.changes_on),
                default=None,
            ),
        }
        for claim in result.claims
    ]
    paragraphs = [
        {
            "paragraph_id": one.part.paragraph_id,
            "version": one.part.version,
            "left_out": [list(place) for place in one.left_out],
        }
        for one in result.paragraphs
    ]
    return {
        "claims": claims,
        "conditions": list(result.conditions),
        "is_partial": result.is_partial,
        "paragraphs": paragraphs,
    }


def answer_out(connection: Connection, row: Mapping[str, Any], *, has_rule_text: bool) -> AnswerOut:
    """Write what a visitor sees. Without rule text, the summaries go too: they can repeat it."""
    shown: Mapping[str, Any] = row["shown"] or {}
    claims: Sequence[Mapping[str, Any]] = shown.get("claims", []) if has_rule_text else []
    quotes: dict[int, list[Span]] = {}
    for claim in claims:
        for at, start, end in claim["citations"]:
            quotes.setdefault(at, []).append(Span(start, end))
    return AnswerOut(
        answer_id=row["answer_id"],
        state=State(row["state"]),
        reason=row["reason"],
        release_id=row["release_id"],
        entity_type=Entity(row["entity"]),
        as_of=row["as_of"],
        is_partial=shown.get("is_partial", False),
        claims=tuple(
            ClaimOut(
                text=one["text"],
                paragraphs=tuple(dict.fromkeys(at for at, _, _ in one["citations"])),
                changes_on=date.fromisoformat(one["changes_on"]) if one["changes_on"] else None,
            )
            for one in claims
        ),
        conditions=tuple(shown.get("conditions", ())) if has_rule_text else (),
        checks_passed=tuple(row["checks"]["passed"]) if claims else (),
        paragraphs=tuple(
            _paragraph(connection, row, one, quotes.get(at, []), has_rule_text=has_rule_text)
            for at, one in enumerate(shown.get("paragraphs", ()))
        ),
        has_rule_text=has_rule_text,
    )


def _paragraph(
    connection: Connection,
    row: Mapping[str, Any],
    named: Mapping[str, Any],
    quotes: Sequence[Span],
    *,
    has_rule_text: bool,
) -> ParagraphOut:
    found = connection.execute(
        _PARAGRAPH,
        {
            "release": row["release_id"],
            "name": named["paragraph_id"],
            "version": named["version"],
        },
    ).one()
    dates = Dates(
        found.valid_from,
        basis_from_json(found.from_basis),
        found.valid_to,
        basis_from_json(found.to_basis),
    )
    left_out = [Span(*place) for place in named["left_out"]]
    return ParagraphOut(
        paragraph_id=found.paragraph_id,
        version=found.version,
        number=found.paragraph_id.partition("/")[2],
        direction=found.title,
        reference=found.reference,
        headings=tuple(found.headings) if has_rule_text else (),
        status=status(dates, row["as_of"]),
        starts_on=dates.valid_from,
        ends_on=dates.valid_to,
        pieces=tuple(pieces(found.text_exact, quotes, left_out)) if has_rule_text else None,
    )


def pieces(words: str, quotes: Iterable[Span], left_out: Iterable[Span]) -> Iterator[PieceOut]:
    """Cut a text at its quotes, and leave out what doesn't apply. Nothing else changes."""
    kinds = [(Kind.LEFT_OUT, one) for one in left_out] + [(Kind.QUOTE, one) for one in quotes]
    edges = sorted({0, len(words), *(edge for _, one in kinds for edge in one)})
    before, start = Kind.RULE, 0
    for at, end in pairwise(edges):
        kind = next((kind for kind, one in kinds if one.start <= at and end <= one.end), Kind.RULE)
        if kind is not before:
            if start < at:
                yield _piece(before, words[start:at])
            before, start = kind, at
    if start < len(words):
        yield _piece(before, words[start:])


def _piece(kind: Kind, words: str) -> PieceOut:
    return PieceOut(kind=kind, text="" if kind is Kind.LEFT_OUT else words)
