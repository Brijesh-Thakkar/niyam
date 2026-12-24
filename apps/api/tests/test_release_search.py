"""Tests for the pieces, vectors and links in a release (COR-30). Every page is invented."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from fake_index import searchable
from invented_page import direction, p
from local_postgres import DatabaseUrls
from niyam_core.clock import FixedClock
from niyam_core.embedding import BGE_M3, QWEN3
from niyam_corpus.originals import Originals
from niyam_corpus.pages import PAGES
from niyam_corpus.pieces import pack_vector
from niyam_corpus.release import Content, ReleaseError, State, assemble
from niyam_corpus.releases import Releases
from niyam_retrieval.index import prepare
from niyam_retrieval.vectors import VectorStore

NOW = datetime(2027, 1, 5, tzinfo=UTC)
NAME = "cb-kyc-2025"
TEXTS = (
    "1. These Directions shall come into force with immediate effect.",
    "2. A fee is due under paragraph 1 and paragraph 9.",
)


@pytest.fixture
def content(tmp_path: Path) -> Content:
    store = Originals(tmp_path / "originals")
    kept = PAGES[NAME]
    store.add_by_hand(kept, direction(kept.entity, kept.topic, "2025", p(*TEXTS)), NOW)
    return searchable(assemble(store, [NAME]), BGE_M3, tmp_path / "vectors")


@pytest.fixture
def engine(database: DatabaseUrls) -> Iterator[Engine]:
    engine = create_engine(database.owner, poolclass=NullPool)
    yield engine
    engine.dispose()


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0)  # noqa: S608


def test_the_manifest_holds_the_model_and_every_hash(content: Content) -> None:
    search = content.manifest["search"]

    assert search["model"] == BGE_M3
    assert len(search["pieces"]) == 2
    assert content.review["search"]["unresolved"] == [
        {"where": f"{NAME}/2", "printed": "paragraph 1 and paragraph 9"}
    ]
    assert content.review["search"]["words_outside"][NAME] > 0


def test_two_equal_releases_share_their_pieces(engine: Engine, content: Content) -> None:
    releases = Releases(engine, FixedClock(NOW))
    releases.build(lambda: content)
    releases.build(lambda: content)

    assert (count(engine, "pieces"), count(engine, "vectors")) == (2, 2)
    assert (count(engine, "release_pieces"), count(engine, "release_links")) == (4, 4)


def test_a_piece_without_a_vector_stops_the_build(content: Content, tmp_path: Path) -> None:
    assert content.index
    with pytest.raises(ReleaseError, match="2 pieces have no vector"):
        content.with_index(replace(content.index, vectors={}))
    with pytest.raises(ReleaseError, match="Use make embed"):
        prepare(content).with_vectors(QWEN3, VectorStore(tmp_path / "vectors"))


@pytest.mark.parametrize("wrong", ["vectors", "links"])
def test_other_search_data_than_the_manifest_is_refused(
    engine: Engine, content: Content, wrong: str
) -> None:
    index = content.index
    assert index
    if wrong == "vectors":
        other = replace(index, vectors={sha: pack_vector([1.0] * 1024) for sha in index.vectors})
    else:
        other = replace(index, links=index.links[:1])
    releases = Releases(engine, FixedClock(NOW))

    name = releases.build(lambda: replace(content, index=other))
    with pytest.raises(ReleaseError, match=r"search data of .* doesn't match"):
        releases.approve(name, name)


def test_the_same_search_data_is_accepted(engine: Engine, content: Content) -> None:
    releases = Releases(engine, FixedClock(NOW))
    name = releases.build(lambda: content)

    releases.approve(name, name)
    assert releases.get(name).state is State.APPROVED


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE pieces SET header = 'Y'",
        "DELETE FROM pieces",
        "TRUNCATE pieces CASCADE",
        "DELETE FROM vectors",
        "UPDATE release_pieces SET model = 'Y'",
        "INSERT INTO release_pieces SELECT * FROM release_pieces LIMIT 1",
        "INSERT INTO release_links SELECT * FROM release_links LIMIT 1",
        "DELETE FROM release_links",
    ],
)
def test_not_even_the_owner_can_change_it(engine: Engine, content: Content, statement: str) -> None:
    Releases(engine, FixedClock(NOW)).build(lambda: content)

    with (
        engine.begin() as connection,
        pytest.raises(IntegrityError, match=r"never changes|is not being built"),
    ):
        connection.execute(text(statement))
