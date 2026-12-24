"""Makes everything that a release needs for search, from what the parser gave (COR-30)."""

from dataclasses import dataclass, replace

from niyam_corpus.pieces import Link, Piece, SearchIndex
from niyam_corpus.release import Content, ReleaseError
from niyam_retrieval.cut import CutError, cut, numbered
from niyam_retrieval.links import find_links
from niyam_retrieval.vectors import VectorStore


@dataclass(frozen=True)
class Prepared:
    """The pieces and links of a release, before it has vectors."""

    content: Content
    pieces: tuple[Piece, ...]
    links: tuple[Link, ...]

    def with_vectors(self, model: str, store: VectorStore) -> Content:
        """Add the vectors of one model. Refuse if one is missing."""
        texts = [piece.searched for piece in self.pieces]
        if missing := len(store.missing(model, texts)):
            raise ReleaseError(f"{missing:,} pieces have no vector for {model}. Use make embed")
        index = SearchIndex(model, self.pieces, store.all_of(model, texts), self.links)
        content = self.content.with_index(index)
        found = {**content.review["search"], "words_outside": self.words_outside()}
        return replace(content, review={**content.review, "search": found})

    def words_outside(self) -> dict[str, int]:
        """Count the words of each Direction that are in no numbered part, so never searched."""
        return {
            page.name: len(snapshot.direction.tree.full_text().split())
            - sum(len(node.full_text().split()) for node in numbered(snapshot.direction.tree))
            for page, snapshot, _ in self.content.snapshots
        }


def prepare(content: Content) -> Prepared:
    """Cut the paragraphs, and find their references and definitions."""
    snapshots = [(page, snapshot) for page, snapshot, _ in content.snapshots]
    try:
        pieces = cut(snapshots, content.versions)
    except CutError as error:
        raise ReleaseError(str(error)) from None
    links = find_links([snapshot for _, snapshot in snapshots], content.versions)
    return Prepared(content, pieces, links)
