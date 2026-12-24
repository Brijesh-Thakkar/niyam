"""Tests for the kept vectors (COR-32)."""

from pathlib import Path

import pytest

from fake_models import fake_vector
from niyam_core.embedding import BGE_M3, QWEN3
from niyam_corpus.pieces import PieceError, pack_vector, text_sha256, unpack_vector
from niyam_retrieval.vectors import VectorStore


def test_only_new_text_is_missing(tmp_path: Path) -> None:
    store = VectorStore(tmp_path)
    vector = pack_vector(fake_vector("one"))
    store.write(BGE_M3, "one", vector)

    assert store.missing(BGE_M3, ["one", "two", "two"]) == ["two"]
    assert store.missing(QWEN3, ["one"]) == ["one"]
    assert store.all_of(BGE_M3, ["one", "two"]) == {text_sha256("one"): vector}


def test_half_a_file_counts_as_missing(tmp_path: Path) -> None:
    store = VectorStore(tmp_path)
    store.write(BGE_M3, "one", b"half")

    assert store.missing(BGE_M3, ["one"]) == ["one"]


def test_a_vector_survives_packing() -> None:
    vector = pack_vector(fake_vector("one two three"))

    assert pack_vector(unpack_vector(vector)) == vector
    with pytest.raises(PieceError, match="3 numbers"):
        pack_vector([1, 2, 3])
