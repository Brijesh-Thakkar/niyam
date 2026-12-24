"""Finds the evidence for a question (PRD 7.3).

Every path takes a ``Scope``, which only the filter can make (RET-05). If Workers AI fails, there is
no result at all, because a worse one would look the same.
"""

from collections.abc import Iterator, Sequence
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import Self

from sqlalchemy import Engine, text

from niyam_corpus.pieces import LinkKind, Piece, vector_text
from niyam_retrieval.corpus import (
    Corpus,
    Part,
    Scope,
    SearchError,
    check_scope,
    in_force,
    load_corpus,
)
from niyam_retrieval.links import term_pattern
from niyam_retrieval.models import Service, embed, rerank
from niyam_retrieval.ranking import Bm25, fuse
from niyam_retrieval.tokens import CONTEXT_LIMIT, QUESTION_LIMIT, at_most_tokens

EACH = 50
"""How many pieces each of the two searches gives."""
RERANKED = 40
KEPT = 8

_NEAREST = """
SELECT r.piece_sha256 FROM release_pieces r JOIN vectors v USING (model, text_sha256)
WHERE r.release_id = :release AND r.piece_sha256 = ANY(:allowed)
ORDER BY v.embedding <=> CAST(:question AS halfvec), r.piece_sha256
LIMIT :count
"""


class Why(StrEnum):
    """How a paragraph became evidence."""

    FOUND = "found"
    PARENT = "parent"
    DEFINITION = "definition"
    REFERENCE = "reference"


@dataclass(frozen=True)
class Evidence:
    """The words of one version of a paragraph."""

    paragraph_id: str
    version: int
    text: str
    covers: tuple[str, ...]
    """The numbered parts whose whole text is here. If it has parts that aren't, itself isn't."""
    why: Why


@dataclass(frozen=True)
class Change:
    """The note "this changes on ...". It never says what the later text is."""

    paragraph_id: str
    on: date


@dataclass(frozen=True)
class Result:
    """Everything that search found."""

    evidence: tuple[Evidence, ...]
    changes: tuple[Change, ...]
    left_out: tuple[str, ...]
    """Paragraphs that didn't fit into the limit."""
    unresolved: tuple[str, ...]
    """References in the evidence that lead to no paragraph that we are sure of."""
    best_score: float | None = None
    """The reranker's highest score. None if no piece was found at all."""


@dataclass
class _Context:
    """Evidence that is being collected, up to the limit."""

    room: int
    evidence: list[Evidence] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)

    def add(self, *choices: Evidence) -> None:
        """Take the first choice that fits."""
        name = choices[0].paragraph_id
        if any(name == one.paragraph_id or name in one.covers for one in self.evidence):
            return
        for choice in choices:
            size = at_most_tokens(choice.text)
            if size <= self.room:
                self.room -= size
                self.evidence.append(choice)
                return
        if name not in self.left_out:
            self.left_out.append(name)


class Search:
    """Search over one release. It reads the release once, and builds BM25 in memory."""

    def __init__(self, engine: Engine, release: str, model: str, service: Service) -> None:
        """Refuse a release that was made with another embedding model (RET-04)."""
        with engine.connect() as connection:
            self.corpus: Corpus = load_corpus(connection, release)
        if self.corpus.model != model:
            raise SearchError(f"release {release} was made with {self.corpus.model}, not {model}")
        self._engine = engine
        self._service = service
        self._bm25 = Bm25(self.corpus)
        self._places = {piece.sha256: place for place, piece in enumerate(self.corpus.pieces)}
        self._pieces: dict[str, list[Piece]] = {}
        for piece in self.corpus.pieces:
            self._pieces.setdefault(piece.version_sha256, []).append(piece)
        self._references: dict[str, list[tuple[str, str | None]]] = {}
        self._terms = []
        for link in self.corpus.links:
            if link.kind is LinkKind.REFERENCE:
                found = self._references.setdefault(link.version_sha256, [])
                found.append((link.printed, link.target_id))
            else:
                self._terms.append((link, term_pattern(link.printed)))
        self._terms.sort(key=lambda term: -len(term[0].printed))  # the most exact term first

    def with_service(self, service: Service) -> Self:
        """Return the same search with its own way to Workers AI, so one question can be counted."""
        other = copy(self)  # the release and the index are shared, and nothing changes them
        other._service = service
        return other

    def find(self, question: str, entity: str, day: date) -> Result:
        """Return the evidence for a question from one type of institution on one day."""
        if not question.strip() or at_most_tokens(question) > QUESTION_LIMIT:
            raise SearchError("the question is empty or too long")
        scope = in_force(self.corpus, entity, day)
        places = fuse(
            [
                self.by_vector(scope, self.embed(question)),
                self.by_words(scope, question),
            ],
            RERANKED,
        )
        found, score = self.scored(scope, question, places)
        return replace(self.with_context(scope, found), best_score=score)

    def embed(self, question: str) -> bytes:
        """Return the vector of a question."""
        (vector,) = embed(self._service, self.corpus.model, [question], is_question=True)
        return vector

    def by_vector(self, scope: Scope, question: bytes, count: int = EACH) -> list[int]:
        """Compare the question with every piece in scope, and return the nearest."""
        check_scope(scope, self.corpus)
        allowed = [self.corpus.pieces[place].sha256 for place in scope.places]
        with self._engine.connect() as connection:
            rows = connection.execute(
                text(_NEAREST),
                {
                    "release": self.corpus.release,
                    "allowed": allowed,
                    "question": vector_text(question),
                    "count": count,
                },
            )
            return [self._places[row.piece_sha256] for row in rows]

    def by_words(self, scope: Scope, question: str, count: int = EACH) -> list[int]:
        """Return the best pieces in scope by BM25."""
        return self._bm25.search(scope, question, count)

    def best(self, scope: Scope, question: str, places: Sequence[int]) -> list[Part]:
        """Rerank pieces, and return the paragraphs of the best ones (RET-02)."""
        return self.scored(scope, question, places)[0]

    def scored(
        self, scope: Scope, question: str, places: Sequence[int]
    ) -> tuple[list[Part], float | None]:
        """Do the same, and return the highest score too."""
        check_scope(scope, self.corpus)
        pieces = [self.corpus.pieces[place] for place in places]
        if not all(map(scope.holds, pieces)):
            raise SearchError("a piece is out of scope")
        scores = rerank(self._service, question, [piece.searched for piece in pieces])
        order = sorted(range(len(pieces)), key=lambda at: (-scores[at], at))
        found = dict.fromkeys(pieces[at].paragraph_id for at in order)
        return [scope.parts[name] for name in found][:KEPT], max(scores, default=None)

    def with_context(self, scope: Scope, found: Sequence[Part]) -> Result:
        """Add parents, definitions and direct references, while there is room."""
        check_scope(scope, self.corpus)
        if any(scope.parts.get(part.paragraph_id) != part for part in found):
            raise SearchError("a paragraph is out of scope")
        context = _Context(CONTEXT_LIMIT)
        for part in found:
            context.add(self._own(scope, part, Why.FOUND))
        first = tuple(context.evidence)
        for one in first:
            for parent in self.parents(scope, one.paragraph_id):
                context.add(self._own(scope, parent, Why.PARENT))
        for one in first:
            for part in self.definitions(scope, one):
                context.add(
                    self._whole(scope, part, Why.DEFINITION), self._own(scope, part, Why.DEFINITION)
                )
        unresolved: list[str] = []
        outside: list[str] = []
        for one in first:
            targets, without, not_in_force = self.references(scope, one)
            unresolved += without
            outside += not_in_force
            for part in targets:
                context.add(
                    self._whole(scope, part, Why.REFERENCE), self._own(scope, part, Why.REFERENCE)
                )
        return Result(
            tuple(context.evidence),
            tuple(_changes(scope, context.evidence, outside)),
            tuple(context.left_out),
            tuple(dict.fromkeys(unresolved)),
        )

    def parents(self, scope: Scope, paragraph_id: str) -> Iterator[Part]:
        """Return the parts around this one, the nearest first."""
        check_scope(scope, self.corpus)
        part = scope.parts.get(paragraph_id)
        while part and part.parent_id:
            part = scope.parts.get(part.parent_id)
            if part:
                yield part

    def definitions(self, scope: Scope, evidence: Evidence) -> Iterator[Part]:
        """Return the definitions of the terms that a text uses (COR-16)."""
        check_scope(scope, self.corpus)
        page = evidence.paragraph_id.partition("/")[0]
        using = scope.parts.get(evidence.paragraph_id)
        for link, pattern in self._terms:
            part = scope.parts.get(link.paragraph_id)
            if (
                part
                and using
                and part.sha256 == link.version_sha256
                and part.paragraph_id.startswith(f"{page}/")
                and self._applies(scope, part, using)
                and pattern.search(evidence.text)
            ):
                yield part

    def references(
        self, scope: Scope, evidence: Evidence
    ) -> tuple[list[Part], list[str], list[str]]:
        """Follow the references of a text (COR-15).

        Return the paragraphs in force, the words of references without a target, and the IDs of
        targets that aren't in force. Those give a note at most.
        """
        check_scope(scope, self.corpus)
        targets: list[Part] = []
        without: list[str] = []
        outside: list[str] = []
        for name in dict.fromkeys((evidence.paragraph_id, *evidence.covers)):
            part = scope.parts.get(name)
            for printed, target in self._references.get(part.sha256, ()) if part else ():
                if target is None:
                    without.append(printed)
                elif found := scope.parts.get(target):
                    targets.append(found)
                else:
                    outside.append(target)
        return targets, without, outside

    def _applies(self, scope: Scope, defining: Part, using: Part) -> bool:
        """Some definitions say that they are for their own chapter only."""
        around = [defining, *self.parents(scope, defining.paragraph_id)]
        if any("in this chapter" in part.text[:80].casefold() for part in around):
            return defining.headings[:1] == using.headings[:1]
        return True

    def _own(self, scope: Scope, part: Part, why: Why) -> Evidence:
        """The pieces of a part. If it was split, its inner parts aren't in them."""
        pieces = self._pieces.get(part.sha256)
        if not pieces:  # it is inside the piece of a larger part
            return self._whole(scope, part, why)
        covers = tuple(name for piece in pieces for name in piece.covers)
        words, end = "", 0
        for piece in pieces:
            start = part.text.index(piece.text, end)
            between = part.text[end:start]
            words += between if between.isspace() else "\n" * bool(words)
            words += piece.text
            end = start + len(piece.text)
        return Evidence(part.paragraph_id, part.version, words, covers, why)

    def _either(self, scope: Scope, part: Part, why: Why) -> tuple[Evidence, ...]:
        """The whole part, or only its own words if the whole is too long.

        The text of a part repeats the parts inside it. If one of those isn't in force, or has
        another text now, only the part's own words can be shown.
        """
        own = self._own(scope, part, why)
        inside = f"{part.paragraph_id}("
        for other in self.corpus.parts.values():
            if other.paragraph_id.startswith(inside):
                now = scope.parts.get(other.paragraph_id)
                if now is None or now.text not in part.text:
                    return (own,)
        return self._whole(scope, part, why), own

    def _whole(self, scope: Scope, part: Part, why: Why) -> Evidence:
        inside = f"{part.paragraph_id}("
        covers = (name for name in scope.parts if name.startswith(inside))
        return Evidence(
            part.paragraph_id, part.version, part.text, (part.paragraph_id, *covers), why
        )


def _changes(
    scope: Scope, evidence: Sequence[Evidence], outside: Sequence[str]
) -> Iterator[Change]:
    names = dict.fromkeys(name for one in evidence for name in (one.paragraph_id, *one.covers))
    for name in names | dict.fromkeys(outside):
        if name in scope.changes:
            yield Change(name, scope.changes[name])
