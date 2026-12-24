"""Makes a release searchable in tests, with vectors from the fake models."""

from pathlib import Path

from fake_models import fake_vector
from niyam_corpus.pieces import pack_vector
from niyam_corpus.release import Content
from niyam_retrieval.index import Prepared, prepare
from niyam_retrieval.vectors import VectorStore


def fill(prepared: Prepared, model: str, store: VectorStore) -> None:
    """Keep a vector for each piece, with and without its header."""
    texts = [text for piece in prepared.pieces for text in (piece.searched, piece.plain)]
    for text in store.missing(model, texts):
        store.write(model, text, pack_vector(fake_vector(text)))


def searchable(content: Content, model: str, folder: Path) -> Content:
    """Add pieces, vectors and links to a release."""
    prepared, store = prepare(content), VectorStore(folder)
    fill(prepared, model, store)
    return prepared.with_vectors(model, store)
