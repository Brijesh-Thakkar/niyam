"""The search baselines R0 to R3 (PRD 10.3). R4 is the real search, in ``niyam_retrieval``.

R0 to R2 search everything, whatever the type of institution or the date. That is wrong on purpose:
they show what the filter is worth. So they are here and nowhere else, and the API can't import
them.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

import bm25s
import numpy as np

from niyam_corpus.pieces import text_sha256, unpack_vector
from niyam_retrieval.corpus import Corpus, Scope
from niyam_retrieval.models import Service, embed, rerank
from niyam_retrieval.ranking import fuse, words
from niyam_retrieval.search import EACH, KEPT, RERANKED


class System(StrEnum):
    """The five systems."""

    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"
    R4 = "R4"


MEANING = {
    System.R0: "BM25 over everything",
    System.R1: "vectors over everything (plain RAG)",
    System.R2: "R0 and R1 merged, reranked",
    System.R3: "R2 with the filter",
    System.R4: "R3 with headers, definitions and references",
}


@dataclass(frozen=True)
class Hit:
    """A paragraph that a system gives, from its best to its worst."""

    paragraph_id: str
    version: int
    covers: tuple[str, ...]
    entity: str

    def has(self, paragraph_id: str) -> bool:
        """Say whether the words of a paragraph are here."""
        return paragraph_id == self.paragraph_id or paragraph_id in self.covers


class Baselines:
    """The same pieces as the real search, without their headers."""

    def __init__(self, corpus: Corpus, vectors: Mapping[str, bytes], service: Service) -> None:
        """``vectors`` holds the vector of each piece without its header, by text hash."""
        self._corpus = corpus
        self._service = service
        self._texts = [piece.plain for piece in corpus.pieces]
        numbers = [unpack_vector(vectors[text_sha256(one)]) for one in self._texts]
        self._vectors = _normal(np.array(numbers, dtype="float32"))
        self._bm25 = bm25s.BM25()
        self._bm25.index([words(one) for one in self._texts], show_progress=False)

    def run(self, system: System, question: str, scope: Scope) -> list[Hit]:
        """Return the first paragraphs of one baseline. Only R3 looks at the scope."""
        everything = range(len(self._texts))
        match system:
            case System.R0:
                return self._hits(self._by_words(question, everything))
            case System.R1:
                return self._hits(self._by_vector(question, everything))
            case System.R2:
                return self._hits(self._reranked(question, everything))
            case System.R3:
                return self._hits(self._reranked(question, scope.places))
            case System.R4:
                raise ValueError("R4 is the real search")

    def _by_words(self, question: str, places: Sequence[int]) -> list[int]:
        known = [word for word in words(question) if word in self._bm25.vocab_dict]
        if not known:
            return []
        scores = self._bm25.get_scores(known)
        best = sorted(places, key=lambda place: (-scores[place], place))[:EACH]
        return [place for place in best if scores[place] > 0]

    def _by_vector(self, question: str, places: Sequence[int]) -> list[int]:
        (vector,) = embed(self._service, self._corpus.model, [question], is_question=True)
        near = self._vectors @ _normal(np.array([unpack_vector(vector)], dtype="float32"))[0]
        return sorted(places, key=lambda place: (-near[place], place))[:EACH]

    def _reranked(self, question: str, places: Sequence[int]) -> list[int]:
        found = fuse(
            [self._by_words(question, places), self._by_vector(question, places)], RERANKED
        )
        scores = rerank(self._service, question, [self._texts[place] for place in found])
        order = sorted(range(len(found)), key=lambda at: (-scores[at], at))
        return [found[at] for at in order]

    def _hits(self, places: Sequence[int]) -> list[Hit]:
        """Group the pieces by paragraph, as the real search does."""
        owners = dict.fromkeys(self._corpus.pieces[place].version_sha256 for place in places)
        hits = []
        for sha in list(owners)[:KEPT]:
            part = self._corpus.parts[sha]
            covers = (
                name
                for piece in self._corpus.pieces
                if piece.version_sha256 == sha
                for name in piece.covers
            )
            hits.append(Hit(part.paragraph_id, part.version, tuple(covers), part.entity))
        return hits


def _normal(vectors: np.ndarray) -> np.ndarray:
    lengths: np.ndarray = np.linalg.norm(vectors, axis=1, keepdims=True)
    normal: np.ndarray = vectors / np.where(lengths == 0, 1, lengths)
    return normal
