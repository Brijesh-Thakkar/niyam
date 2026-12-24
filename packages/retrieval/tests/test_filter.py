"""Tests for the one filter (RET-05), with any combination of dates."""

from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from niyam_corpus.dates import Basis, BasisKind, Dates
from niyam_corpus.pieces import Piece
from niyam_retrieval.corpus import Corpus, Part, Scope, SearchError, check_scope, in_force

ENTITIES = ("Reading Rooms", "Archives")
START = date(2026, 1, 1)
DAYS = st.integers(0, 30).map(lambda days: START + timedelta(days=days))


@st.composite
def corpora(draw: st.DrawFn) -> Corpus:
    parts = {}
    for number in range(draw(st.integers(2, 12))):
        entity = ENTITIES[number % 2]
        start = draw(st.none() | DAYS)
        end = draw(st.none() | DAYS)
        dates = Dates(
            start,
            Basis(BasisKind.STATED, ()) if start else None,
            end if start and end and end > start else None,
            Basis(BasisKind.NEW_TEXT, ()) if start and end and end > start else None,
        )
        # Some paragraphs have several versions.
        name = f"{entity[0].lower()}/{number // 4}"
        sha = f"{number:064}"
        parts[sha] = Part(name, number + 1, sha, entity, None, (), f"text {number}", dates)
    pieces = tuple(
        Piece(one.paragraph_id, one.sha256, 1, "h", "", one.text, ()) for one in parts.values()
    )
    return Corpus("2026.01", "model", parts, pieces, ())


@given(corpora(), st.sampled_from(ENTITIES), DAYS)
def test_only_parts_of_this_type_and_day_pass(corpus: Corpus, entity: str, day: date) -> None:
    scope = in_force(corpus, entity, day)

    def applies(part: Part) -> bool:
        start, end = part.dates.valid_from, part.dates.valid_to
        return part.entity == entity and bool(start and start <= day and not (end and end <= day))

    expected = {part.paragraph_id for part in corpus.parts.values() if applies(part)}
    assert set(scope.parts) == expected
    assert all(applies(part) for part in scope.parts.values())
    held = [corpus.pieces[place] for place in scope.places]
    assert all(applies(corpus.parts[piece.version_sha256]) for piece in held)
    assert [scope.holds(piece) for piece in corpus.pieces] == [
        place in scope.places for place in range(len(corpus.pieces))
    ]
    assert all(change > day for change in scope.changes.values())


def corpus_of(*dates: Dates) -> Corpus:
    parts = {
        f"{at:064}": Part("r/1", at + 1, f"{at:064}", ENTITIES[0], None, (), "x", one)
        for at, one in enumerate(dates)
    }
    return Corpus("2026.01", "model", parts, (), ())


def test_a_later_text_gives_only_its_date() -> None:
    later = START + timedelta(days=9)
    stated, ends = Basis(BasisKind.STATED, ()), Basis(BasisKind.NEW_TEXT, ())
    corpus = corpus_of(Dates(START, stated, later, ends), Dates(later, stated, None, None))

    assert in_force(corpus, ENTITIES[0], START).changes == {"r/1": later}
    assert in_force(corpus, ENTITIES[0], START).parts["r/1"].version == 1
    assert in_force(corpus, ENTITIES[0], later).changes == {}
    assert in_force(corpus, ENTITIES[0], later).parts["r/1"].version == 2


def test_nobody_else_can_make_or_change_a_scope() -> None:
    corpus = corpus_of(Dates(START, Basis(BasisKind.STATED, ()), None, None))
    with pytest.raises(TypeError, match="only in_force"):
        Scope(object(), corpus, ENTITIES[0], START, {}, {})

    scope = in_force(corpus, ENTITIES[0], START)
    with pytest.raises(AttributeError, match="never changes"):
        scope.day = START


def test_a_search_needs_the_right_scope() -> None:
    corpus = corpus_of(Dates(START, Basis(BasisKind.STATED, ()), None, None))
    scope = in_force(corpus, ENTITIES[0], START)

    check_scope(scope, corpus)
    with pytest.raises(TypeError, match="in_force"):
        check_scope(None, corpus)  # type: ignore[arg-type]
    with pytest.raises(SearchError, match="another release"):
        check_scope(scope, corpus_of())
    with pytest.raises(SearchError, match="no rules"):
        in_force(corpus, "Circuses", START)
