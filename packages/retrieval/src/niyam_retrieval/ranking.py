"""BM25 in memory, and the merging of rankings. Nothing here reads the database."""

import re
from collections.abc import Sequence

import bm25s
import numpy as np

from niyam_corpus.parse import normalise
from niyam_retrieval.corpus import Corpus, Scope, check_scope

_RRF = 60
"""The usual constant of reciprocal rank fusion. It isn't tuned."""
_WORD = re.compile(r"\d[\d,]*\d|\w+")


def words(text: str) -> list[str]:
    """Cut a text into words for BM25. "50,000" is one word, equal to "50000"."""
    return [word.replace(",", "") for word in _WORD.findall(normalise(text))]


class Bm25:
    """An index over the pieces of a release, built when it is made."""

    def __init__(self, corpus: Corpus) -> None:
        """Index what is searched: the header and the text of each piece."""
        self._corpus = corpus
        self._index = bm25s.BM25()
        self._index.index([words(piece.searched) for piece in corpus.pieces], show_progress=False)

    def search(self, scope: Scope, question: str, count: int) -> list[int]:
        """Return the places of the best pieces in scope. No other piece gets a score."""
        check_scope(scope, self._corpus)
        mask = np.zeros(len(self._corpus.pieces), dtype="float32")
        mask[list(scope.places)] = 1
        known = [word for word in words(question) if word in self._index.vocab_dict]
        if not known:
            return []
        scores = self._index.get_scores(known, weight_mask=mask)
        found = sorted(scope.places, key=lambda place: (-scores[place], place))
        return [place for place in found[:count] if scores[place] > 0]


def fuse(rankings: Sequence[Sequence[int]], count: int) -> list[int]:
    """Merge rankings by reciprocal rank fusion."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, place in enumerate(ranking, 1):
            scores[place] = scores.get(place, 0.0) + 1 / (_RRF + rank)
    return sorted(scores, key=lambda place: (-scores[place], place))[:count]
