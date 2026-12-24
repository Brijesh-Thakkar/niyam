"""What a release holds for search: pieces, vectors and links (COR-15, COR-16, COR-30).

``niyam_retrieval`` makes them. This module stores them, and checks them against the manifest.
A piece belongs to one version of one paragraph, so its dates are the dates of that version.
"""

import json
import struct
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from typing import Any

from sqlalchemy import Connection, text

from niyam_core.canonical import sha256_of

DIMENSIONS = 1024
"""Both embedding models give this many numbers."""
_VECTOR = struct.Struct(f"<{DIMENSIONS}e")


class PieceError(Exception):
    """The pieces and the vectors don't fit together."""


@dataclass(frozen=True)
class Piece:
    """A part of a paragraph that is small enough to search."""

    paragraph_id: str
    version_sha256: str
    """The version that it belongs to, by the hash of its content."""
    position: int
    """Its place among the pieces of that version, from 1."""
    header: str
    """Made by code (RET-01). It is never shown as RBI's words."""
    table_heading: str
    """The heading rows of a table, repeated because the piece starts inside the table."""
    text: str
    """An exact part of the version's text."""
    covers: tuple[str, ...]
    """The numbered parts whose whole text is in the piece."""

    @property
    def plain(self) -> str:
        """What is searched without the header: only for the baselines R0 to R3."""
        return "\n".join(filter(None, (self.table_heading, self.text)))

    @property
    def searched(self) -> str:
        """What is embedded, indexed and reranked."""
        return f"{self.header}\n{self.plain}"

    @property
    def sha256(self) -> str:
        """The hash of everything in the piece."""
        return sha256_of(
            [
                self.paragraph_id,
                self.version_sha256,
                self.position,
                self.header,
                self.table_heading,
                self.text,
                list(self.covers),
            ]
        )


class LinkKind(StrEnum):
    """Why one paragraph leads to another."""

    REFERENCE = "reference"
    DEFINITION = "definition"


@dataclass(frozen=True)
class Link:
    """A reference that a version prints, or a term that it defines."""

    kind: LinkKind
    paragraph_id: str
    version_sha256: str
    printed: str
    """The words of the reference, or the term."""
    target_id: str | None
    """The paragraph that it leads to. Nothing if we can't be sure (COR-15)."""


@dataclass(frozen=True)
class SearchIndex:
    """Everything that search needs, for one embedding model."""

    model: str
    pieces: tuple[Piece, ...]
    vectors: Mapping[str, bytes]
    """For the hash of each searched text: its vector, as ``pack_vector`` writes it."""
    links: tuple[Link, ...]

    def manifest(self) -> dict[str, Any]:
        """Return the model and the hashes. Fail if a piece has no vector."""
        if missing := sum(text_sha256(piece.searched) not in self.vectors for piece in self.pieces):
            raise PieceError(f"{missing:,} pieces have no vector for {self.model}")
        return {
            "model": self.model,
            "pieces": sorted(
                [piece.sha256, sha256(self.vectors[text_sha256(piece.searched)]).hexdigest()]
                for piece in self.pieces
            ),
            "links_sha256": _links_sha256(self.links),
        }


def text_sha256(searched: str) -> str:
    """Return the hash under which a vector is kept (COR-32)."""
    return sha256(searched.encode()).hexdigest()


def pack_vector(numbers: Sequence[float]) -> bytes:
    """Round to 16 bits, as Postgres keeps a halfvec, so that hashes stay equal."""
    if len(numbers) != DIMENSIONS:
        raise PieceError(f"a vector has {len(numbers)} numbers, not {DIMENSIONS}")
    try:
        return _VECTOR.pack(*numbers)
    except (OverflowError, struct.error) as error:
        raise PieceError("a vector has a number that doesn't fit") from error


def unpack_vector(vector: bytes) -> tuple[float, ...]:
    """Read what ``pack_vector`` wrote."""
    return _VECTOR.unpack(vector)


def vector_text(vector: bytes) -> str:
    """Write a vector as Postgres reads it."""
    return json.dumps(unpack_vector(vector), separators=(",", ":"))


def store_index(
    connection: Connection, release: str, index: SearchIndex, numbers: Mapping[tuple[str, str], int]
) -> None:
    """Add the pieces, vectors and links. ``numbers`` gives the number of each version."""
    if not index.pieces:
        return
    hashes = {piece.sha256: text_sha256(piece.searched) for piece in index.pieces}
    connection.execute(
        text(
            "INSERT INTO vectors VALUES (:model, :sha, CAST(:vector AS halfvec))"
            " ON CONFLICT DO NOTHING"
        ),
        [
            {"model": index.model, "sha": sha, "vector": vector_text(index.vectors[sha])}
            for sha in dict.fromkeys(hashes.values())
        ],
    )
    connection.execute(
        text(
            "INSERT INTO pieces VALUES (:sha, :paragraph, :version, :version_sha, :position,"
            " :header, :heading, :text, CAST(:covers AS jsonb)) ON CONFLICT DO NOTHING"
        ),
        [
            {
                "sha": piece.sha256,
                "paragraph": piece.paragraph_id,
                "version": numbers[piece.paragraph_id, piece.version_sha256],
                "version_sha": piece.version_sha256,
                "position": piece.position,
                "header": piece.header,
                "heading": piece.table_heading,
                "text": piece.text,
                "covers": json.dumps(piece.covers),
            }
            for piece in index.pieces
        ],
    )
    connection.execute(
        text("INSERT INTO release_pieces VALUES (:release, :sha, :model, :text_sha)"),
        [
            {"release": release, "sha": sha, "model": index.model, "text_sha": text_sha}
            for sha, text_sha in hashes.items()
        ],
    )
    if index.links:
        connection.execute(
            text(
                "INSERT INTO release_links VALUES (:release, :place, :kind, :paragraph, :version,"
                " :version_sha, :printed, :target)"
            ),
            [
                {
                    "release": release,
                    "place": place,
                    "kind": link.kind.value,
                    "paragraph": link.paragraph_id,
                    "version": numbers[link.paragraph_id, link.version_sha256],
                    "version_sha": link.version_sha256,
                    "printed": link.printed,
                    "target": link.target_id,
                }
                for place, link in enumerate(index.links, 1)
            ],
        )


def stored_manifest(connection: Connection, release: str) -> dict[str, Any] | None:
    """Work out the manifest again from the stored rows. Nothing if there are none."""
    rows = connection.execute(
        text(
            "SELECT r.model, p.*, CAST(v.embedding AS text) AS embedding FROM release_pieces r"
            " JOIN pieces p USING (piece_sha256) JOIN vectors v USING (model, text_sha256)"
            " WHERE r.release_id = :release"
        ),
        {"release": release},
    ).all()
    if not rows:
        return None
    pieces = [
        Piece(
            row.paragraph_id,
            row.version_sha256,
            row.position,
            row.header,
            row.table_heading,
            row.text_exact,
            tuple(row.covers),
        )
        for row in rows
    ]
    vectors = {
        text_sha256(piece.searched): pack_vector(json.loads(row.embedding))
        for piece, row in zip(pieces, rows, strict=True)
    }
    links = connection.execute(
        text("SELECT * FROM release_links WHERE release_id = :release ORDER BY place"),
        {"release": release},
    )
    found = tuple(
        Link(
            LinkKind(row.kind),
            row.paragraph_id,
            row.version_sha256,
            row.printed,
            row.target_id,
        )
        for row in links
    )
    return SearchIndex(rows[0].model, tuple(pieces), vectors, found).manifest()


def _links_sha256(links: Iterable[Link]) -> str:
    return sha256_of(
        [
            [link.kind.value, link.paragraph_id, link.version_sha256, link.printed, link.target_id]
            for link in links
        ]
    )
