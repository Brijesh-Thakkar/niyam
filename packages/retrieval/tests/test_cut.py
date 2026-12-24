"""Tests for the pieces (RET-01, RET-02). Every page here is invented."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from invented_page import marker, note, p, page, table
from niyam_corpus.direction_dates import read_dates
from niyam_corpus.pages import PAGES
from niyam_corpus.parse import parse
from niyam_corpus.pieces import Piece
from niyam_corpus.release import content_sha256
from niyam_corpus.versions import Snapshot, Version, history
from niyam_retrieval.cut import CutError, cut
from niyam_retrieval.tokens import PIECE_LIMIT, at_most_tokens

NAME = "cb-kyc-2025"
NOW = datetime(2026, 1, 5, tzinfo=UTC)
STARTS = "1. These Directions shall come into force with immediate effect."
LONG = "Every borrowed book shall be returned in time. "
CHANGE = note(1, "Inserted with effect from July 1, 2026")


def snapshot(body: str, notes: str = "") -> Snapshot:
    direction = parse(NAME, page(p(STARTS) + body, notes=notes))
    return Snapshot("a" * 64, NOW, direction, read_dates(direction))


def pieces_of(body: str, notes: str = "") -> tuple[tuple[Piece, ...], list[Version]]:
    one = snapshot(body, notes)
    versions, _ = history([one])
    return cut([(PAGES[NAME], one)], versions), versions


def test_a_paragraph_that_fits_is_one_piece_with_a_header() -> None:
    pieces, versions = pieces_of(p("2. Books", "(1) One", "(2) Two"))

    assert len(pieces) == 2
    assert pieces[1].paragraph_id == f"{NAME}/2"
    assert pieces[1].text == versions[1].text == "2. Books\n(1) One\n(2) Two"
    assert pieces[1].covers == (f"{NAME}/2", f"{NAME}/2(1)", f"{NAME}/2(2)")
    assert pieces[1].header == (
        "Commercial Banks | Know Your Customer | Chapter I \N{EN DASH} Books | A. Lending"
    )
    assert pieces[1].searched == f"{pieces[1].header}\n{pieces[1].text}"


def test_a_long_paragraph_is_split_at_its_sub_paragraphs() -> None:
    pieces, _ = pieces_of(p("2. Returning books", f"(1) {LONG * 15}", f"(2) {LONG * 15}"))

    assert [piece.paragraph_id.partition("/")[2] for piece in pieces] == ["1", "2", "2(1)", "2(2)"]
    assert pieces[1].text == "2. Returning books"
    assert pieces[1].covers == ()
    # A part alone doesn't say what it is about, so its header does.
    assert pieces[2].header.endswith(" | A. Lending | 2. Returning books")


def test_a_long_sentence_list_is_cut_at_the_end_of_a_sentence() -> None:
    pieces, _ = pieces_of(p(f"2. {LONG * 80}"))
    own = pieces[1:]

    assert len(own) > 2
    assert [piece.position for piece in own] == list(range(1, len(own) + 1))
    assert all(piece.text.endswith(".") for piece in own)
    assert all(at_most_tokens(piece.searched) < PIECE_LIMIT for piece in own)
    # The later ones say where they come from.
    assert "2. Every borrowed book" in own[1].header


def test_a_long_table_repeats_its_headings() -> None:
    rows = [(f"Shelf {number}", LONG * 2) for number in range(30)]
    pieces, versions = pieces_of(p("2. Limits:") + table(("Place", "Rule"), *rows))
    own = pieces[1:]

    assert len(own) > 2
    assert own[0].table_heading == ""
    assert "Place\tRule" in own[0].text
    for piece in own[1:]:
        assert piece.table_heading == "Place\tRule"
        assert piece.text.startswith("Shelf ")
        assert piece.plain.startswith("Place\tRule\nShelf ")
    assert "\n".join(piece.text for piece in own) == versions[-1].text


def test_a_part_with_other_dates_has_its_own_piece() -> None:
    body = p("2. Books", "(1) One", f"(2) {marker(1)}Two")
    pieces, versions = pieces_of(body, CHANGE)

    # The change makes the paragraph around it start later too, but not the other part.
    assert len({version.dates.valid_from for version in versions}) == 2
    assert [piece.text for piece in pieces[1:]] == ["2. Books", "(1) One", "(2) Two"]


def test_two_versions_have_their_own_pieces() -> None:
    old = snapshot(p("2. Five books"))
    changed = snapshot(p(f"2. {marker(1)}Seven books"), CHANGE)
    new = replace(changed, sha256="b" * 64, known_from=datetime(2026, 8, 1, tzinfo=UTC))
    versions, _ = history([old, new])
    pieces = cut([(PAGES[NAME], old), (PAGES[NAME], new)], versions)
    second = [piece for piece in pieces if piece.paragraph_id == f"{NAME}/2"]

    assert {piece.text for piece in second} == {"2. Five books", "2. Seven books"}
    assert len({piece.version_sha256 for piece in second}) == 2


def test_a_version_that_no_page_has_is_refused() -> None:
    one = snapshot(p("2. Books"))
    versions, _ = history([one])

    with pytest.raises(CutError, match=f"{NAME}/1 has no piece"):
        cut([], versions)


def test_a_table_whose_headings_fill_a_piece_is_refused() -> None:
    wide = [LONG * 40, "Rule"]

    with pytest.raises(CutError, match="no room"):
        pieces_of(p("2. Limits:") + table(wide, ("One", "Two"), ("Three", "Four")))


TEXT = st.lists(st.sampled_from(["book", "KYC", "50,000", "\u20b9", "(x)", "end."]), max_size=300)


@settings(max_examples=60, deadline=None)
@example([("(1) ", []), ("(2) ", []), ("", ["book"] * 300)])
@given(st.lists(st.tuples(st.sampled_from(["", "(1) ", "(2) ", "(a) ", "(i) "]), TEXT), max_size=8))
def test_no_word_is_lost_and_no_piece_is_too_long(parts: list[tuple[str, list[str]]]) -> None:
    texts = [f"{label}start {' '.join(words)}" for label, words in parts]
    pieces, versions = pieces_of(p("2. Books", *texts))
    whole = next(one.text for one in versions if one.paragraph_id == f"{NAME}/2")
    made = [piece.text for piece in pieces if piece.paragraph_id != f"{NAME}/1"]

    # A paragraph's own pieces come before those of its parts, also the words after the last part.
    # So the order is checked inside each version, and the words over all of them.
    assert Counter(" ".join(made).split()) == Counter(whole.split())
    ends: Counter[str] = Counter()
    exact = {content_sha256(one): one.text for one in versions}
    for piece in pieces:
        text, sha = exact[piece.version_sha256], piece.version_sha256
        ends[sha] = text.index(piece.text, ends[sha]) + len(piece.text)
    assert all(at_most_tokens(piece.searched) < PIECE_LIMIT for piece in pieces)
