"""One release in memory, and the one filter that every search path needs (RET-05)."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import NoReturn

from sqlalchemy import Connection, text

from niyam_corpus.dates import Dates, Status, status
from niyam_corpus.pieces import Link, LinkKind, Piece
from niyam_corpus.release import basis_from_json


class SearchError(Exception):
    """Search can't give its full result, so it gives none. The message holds no rule text."""


@dataclass(frozen=True)
class Part:
    """One version of a numbered part."""

    paragraph_id: str
    version: int
    sha256: str
    entity: str
    parent_id: str | None
    headings: tuple[str, ...]
    text: str
    dates: Dates


@dataclass(frozen=True)
class Corpus:
    """What a release holds. Nothing may search it without a ``Scope``."""

    release: str
    model: str
    parts: Mapping[str, Part]
    """By the hash of the version."""
    pieces: tuple[Piece, ...]
    links: tuple[Link, ...]

    @property
    def entities(self) -> frozenset[str]:
        """The types of institution that it has rules for."""
        return frozenset(part.entity for part in self.parts.values())


_FILTER = object()


class Scope:
    """The parts in force for one type of institution on one day. Only ``in_force`` makes one."""

    __slots__ = ("changes", "corpus", "day", "entity", "parts", "places")

    corpus: Corpus
    entity: str
    day: date
    parts: Mapping[str, Part]
    """The parts in force, by paragraph ID."""
    places: tuple[int, ...]
    """Where their pieces are in the corpus."""
    changes: Mapping[str, date]
    """When a later text starts, or the present one ends. The later text itself isn't here."""

    def __init__(
        self,
        made_by: object,
        corpus: Corpus,
        entity: str,
        day: date,
        parts: Mapping[str, Part],
        changes: Mapping[str, date],
    ) -> None:
        """Refuse any caller but the filter."""
        if made_by is not _FILTER:
            raise TypeError("only in_force() can make a scope")
        allowed = {part.sha256 for part in parts.values()}
        places = tuple(
            place for place, piece in enumerate(corpus.pieces) if piece.version_sha256 in allowed
        )
        for name, value in (
            ("corpus", corpus),
            ("entity", entity),
            ("day", day),
            ("parts", parts),
            ("places", places),
            ("changes", changes),
        ):
            object.__setattr__(self, name, value)

    def __setattr__(self, name: str, value: object) -> NoReturn:
        """Refuse any change."""
        raise AttributeError("a scope never changes")

    def holds(self, piece: Piece) -> bool:
        """Say whether a piece belongs to a part in force."""
        part = self.parts.get(piece.paragraph_id)
        return part is not None and part.sha256 == piece.version_sha256


def in_force(corpus: Corpus, entity: str, day: date) -> Scope:
    """Choose the parts that a search may use. This is the only filter (RET-05).

    Parts that start later, that ended, or whose dates are unknown are left out. Of a later text,
    only its date is kept, for the note that something changes.
    """
    if entity not in corpus.entities:
        raise SearchError("the release has no rules for this type of institution")
    parts: dict[str, Part] = {}
    changes: dict[str, date] = {}

    def note(name: str, change: date | None) -> None:
        if change:
            changes[name] = min(change, changes.get(name, change))

    for part in corpus.parts.values():
        if part.entity != entity:
            continue
        match status(part.dates, day):
            case Status.IN_FORCE:
                parts[part.paragraph_id] = part
                note(part.paragraph_id, part.dates.valid_to)
            case Status.FUTURE:
                note(part.paragraph_id, part.dates.valid_from)
            case _:
                pass
    return Scope(_FILTER, corpus, entity, day, parts, changes)


def check_scope(scope: Scope, corpus: Corpus) -> None:
    """Refuse a search that didn't go through the filter, or that used another release."""
    if not isinstance(scope, Scope):
        raise TypeError("a search needs the result of in_force()")
    if scope.corpus is not corpus:
        raise SearchError("the scope is for another release")


def load_corpus(connection: Connection, release: str) -> Corpus:
    """Read a release. Refuse one without pieces."""
    rows = connection.execute(
        text(
            "SELECT v.paragraph_id, v.version, v.content_sha256, o.entity, p.parent_id,"
            " v.headings, v.text_exact, v.valid_from, v.from_basis, v.valid_to, v.to_basis"
            " FROM release_items i JOIN paragraph_versions v USING (paragraph_id, version)"
            " JOIN paragraphs p USING (paragraph_id) JOIN instruments o"
            " ON (o.instrument_id, o.original_sha256) = (v.instrument_id, v.original_sha256)"
            " WHERE i.release_id = :release AND v.known_to IS NULL"
            " ORDER BY v.paragraph_id, v.version"
        ),
        {"release": release},
    )
    parts = {
        row.content_sha256: Part(
            row.paragraph_id,
            row.version,
            row.content_sha256,
            row.entity,
            row.parent_id,
            tuple(row.headings),
            row.text_exact,
            Dates(
                row.valid_from,
                basis_from_json(row.from_basis),
                row.valid_to,
                basis_from_json(row.to_basis),
            ),
        )
        for row in rows
    }
    found = connection.execute(
        text(
            "SELECT r.model, p.* FROM release_pieces r JOIN pieces p USING (piece_sha256)"
            " WHERE r.release_id = :release ORDER BY p.paragraph_id, p.version, p.position"
        ),
        {"release": release},
    ).all()
    models = {row.model for row in found}
    if len(models) != 1:
        raise SearchError(f"release {release} has no pieces for search")
    pieces = tuple(
        Piece(
            row.paragraph_id,
            row.version_sha256,
            row.position,
            row.header,
            row.table_heading,
            row.text_exact,
            tuple(row.covers),
        )
        for row in found
    )
    links = tuple(
        Link(LinkKind(row.kind), row.paragraph_id, row.version_sha256, row.printed, row.target_id)
        for row in connection.execute(
            text("SELECT * FROM release_links WHERE release_id = :release ORDER BY place"),
            {"release": release},
        )
    )
    return Corpus(release, models.pop(), parts, pieces, links)
