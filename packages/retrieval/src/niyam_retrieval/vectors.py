"""Keeps vectors by model and by the hash of their text, so that only new text is embedded (COR-32).

They are in data/vectors/, which git ignores. Each is one small file, written in one step, so a run
that stops loses nothing.
"""

from collections.abc import Iterable
from pathlib import Path

from niyam_corpus.pieces import DIMENSIONS, text_sha256


class VectorStore:
    """A folder with one folder for each model."""

    def __init__(self, folder: Path) -> None:
        """Nothing is created yet."""
        self._folder = folder

    def missing(self, model: str, texts: Iterable[str]) -> list[str]:
        """Return the texts that have no vector yet, each once."""
        return [one for one in dict.fromkeys(texts) if self.read(model, text_sha256(one)) is None]

    def read(self, model: str, sha: str) -> bytes | None:
        """Return a vector. A file of the wrong size counts as missing."""
        try:
            vector = self._file(model, sha).read_bytes()
        except FileNotFoundError:
            return None
        return vector if len(vector) == 2 * DIMENSIONS else None

    def write(self, model: str, text: str, vector: bytes) -> None:
        """Keep the vector of a text."""
        file = self._file(model, text_sha256(text))
        file.parent.mkdir(parents=True, exist_ok=True)
        new = file.with_suffix(".new")
        new.write_bytes(vector)
        new.replace(file)

    def all_of(self, model: str, texts: Iterable[str]) -> dict[str, bytes]:
        """Return the vectors that exist, by the hash of their text."""
        hashes = dict.fromkeys(map(text_sha256, texts))
        found = {sha: self.read(model, sha) for sha in hashes}
        return {sha: vector for sha, vector in found.items() if vector is not None}

    def _file(self, model: str, sha: str) -> Path:
        return self._folder / model.rpartition("/")[2] / sha[:2] / sha
