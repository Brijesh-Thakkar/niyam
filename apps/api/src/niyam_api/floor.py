"""The floor: the lowest best score of the reranker that is answered (ADR 0006).

`make eval-answers SPLIT=development` measures it, and writes the file that this reads.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from niyam_core.canonical import sha256_of
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_corpus.pieces import Piece
from niyam_retrieval.models import RERANKER


class FloorError(Exception):
    """The file can't be used. The message was written here."""


@dataclass(frozen=True)
class Floor:
    """The floor, and what it was measured with. It means nothing for anything else."""

    value: float
    embedding_model: str
    reranker: str
    pieces_sha256: str


def read_floor(file: Path) -> Floor | None:
    """Return the fixed floor, or None if it wasn't measured yet."""
    if not file.exists():
        return None
    try:
        kept = json.loads(file.read_text())
        floor = Floor(
            float(kept["floor"]),
            str(kept["embedding_model"]),
            str(kept["reranker"]),
            str(kept["pieces_sha256"]),
        )
    except (ValueError, KeyError, TypeError):
        raise FloorError(f"{file.name} can't be read.") from None
    if (floor.embedding_model, floor.reranker) != (EMBEDDING_MODEL, RERANKER):
        raise FloorError(f"The floor in {file.name} is for other models. Measure it again.")
    return floor


def pieces_sha256(pieces: Iterable[Piece]) -> str:
    """Name the exact pieces of a release. A floor for other pieces means nothing."""
    return sha256_of(sorted(piece.sha256 for piece in pieces))
