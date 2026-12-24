"""Tests for the references and the definitions (COR-15, COR-16). Every rule here is invented."""

import pytest

from niyam_retrieval.links import defined_terms, references, term_pattern

IDS = [
    f"lib/{name}"
    for name in (
        "1", "2", "3", "4", "4(1)", "4(1)(a)", "4(1)(b)", "4(2)", "4(3)", "5", "5(i)", "5(ii)",
        "5(iii)", "5(iv)", "6", "12A",
    )
]  # fmt: skip


@pytest.mark.parametrize(
    ("text", "targets"),
    [
        ("as in paragraph 2 of these Directions", ["2"]),
        ("see paragraph 4(1)(a) above", ["4(1)(a)"]),
        ("see paragraph 12A", ["12A"]),
        ("under paragraphs 2 and 3", ["2", "3"]),
        ("under paragraphs 2, 3 and 4(2)", ["2", "3", "4(2)"]),
        ("paragraph 2 or paragraph 3", ["2", "3"]),
        ("paragraph 2 to paragraph 5", ["2", "3", "4", "5"]),
        ("clause (2) of paragraph 4", ["4(2)"]),
        ("sub-clause (b) of clause (1) of paragraph 4", ["4(1)(b)"]),
        ("clauses (1), (2) and (3) of paragraph 4", ["4(1)", "4(2)", "4(3)"]),
        ("sub-paragraphs (i) to (iv) of paragraph 5", ["5(i)", "5(ii)", "5(iii)", "5(iv)"]),
        ("paragraph 3 of Chapter II", ["3"]),
        ("a paragraph about 3 books", []),
        # Recorded, and never guessed:
        ("paragraph 99", [None]),
        ("clause (9) of paragraph 4", [None]),
        ("paragraph 2 of the Libraries Act", [None]),
        ("paragraph 2 of the aforementioned Order", [None]),
        ("clause (i) above", [None]),
        ("Annex I of these Directions", [None]),
    ],
)
def test_a_reference_leads_to_a_paragraph_that_exists(text: str, targets: list[str | None]) -> None:
    found = [target for _, target in references(text, "lib/6", IDS)]

    assert found == [target and f"lib/{target}" for target in targets]


def test_a_reference_never_leaves_its_direction() -> None:
    assert list(references("paragraph 2", "other/1", IDS)) == [("paragraph 2", None)]


@pytest.mark.parametrize(
    ("text", "terms"),
    [
        (
            "(i) \N{LEFT DOUBLE QUOTATION MARK}Reader\N{RIGHT DOUBLE QUOTATION MARK} means",
            ["Reader"],
        ),
        ('(1) "Library Card (LC)" means a card', ["Library Card", "LC"]),
        ("(1) 'Library Card' (LC) means a card", ["Library Card", "LC"]),
        ("2. A 'Late Book' is one", ["Late Book"]),
        ("(a) 'Act' and 'Rules' mean the Act", ["Act", "Rules"]),
        ("(a) In this Chapter, unless the context otherwise requires, 'Shelf' means", ["Shelf"]),
        ("(x) Digital Reader: Digital Reader refers to", ["Digital Reader"]),
        ("(x) Main Reader (MR)", ["Main Reader", "MR"]),
        ("(x) all other words have their usual meaning.", []),
    ],
)
def test_the_defined_terms(text: str, terms: list[str]) -> None:
    assert defined_terms(text) == terms


@pytest.mark.parametrize(
    ("term", "text", "is_there"),
    [
        ("Reader", "two readers came", True),
        ("Readers", "the reader came", True),
        ("Reader", "a proofreader came", False),
        ("RE", "are we there", False),
        ("REs", "the RE shall", True),
    ],
)
def test_a_term_is_found_as_a_whole_word(term: str, text: str, *, is_there: bool) -> None:
    assert bool(term_pattern(term).search(text)) is is_there
