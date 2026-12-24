"""Tests for the proof that nothing is lost (COR-13). Every page here is invented."""

import ast
from pathlib import Path

import pytest

from invented_page import marker, note, p, page, table
from niyam_corpus import proof
from niyam_corpus.parse import parse
from niyam_corpus.proof import LEAST_COVERAGE, Leftover, page_words, prove

BODY = (
    p("1. Books", f"(1) The {marker(1)}<b>re</b>d book<br>and", "Provided that no")
    + table(["Kind", "Days"], ["Old", f"7{marker(1)}"])
    + "<ul><li><p>One</p></li><li>Two</li></ul>loose words"
    + p("2. 5 of 20 are&nbsp;old")
)


def test_the_limit_is_the_one_in_the_prd() -> None:
    assert LEAST_COVERAGE == 0.995


def test_it_does_not_use_the_parser() -> None:
    tree = ast.parse(Path(proof.__file__).read_text())
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {name.name for n in ast.walk(tree) if isinstance(n, ast.Import) for name in n.names}

    assert imported == {"collections.abc", "dataclasses", "difflib", "html.parser"}


def test_the_parser_keeps_every_word_in_order() -> None:
    body = page(BODY, notes=note(1, "Inserted on a day"))
    found = prove(page_words(body).inside, parse("lib", body).words())

    assert found.words > 40
    assert (found.coverage, found.leftovers, found.extra) == (1, (), 0)
    assert found.is_enough


def test_what_is_outside_the_direction_is_listed_and_the_rest_is_not() -> None:
    words = page_words(page(BODY))

    assert " ".join(words.before) == "Library Home The title row"
    assert " ".join(words.after) == "Archives 2024"
    assert words.inside[:2] == ("LIB/1", "REC.No.1")
    assert words.inside[-3:] == ("Chief", "General", "Manager")


def test_a_marker_is_a_word_of_its_own_and_a_tag_does_not_cut_a_word() -> None:
    words = page_words(page(BODY)).inside
    at = words.index("(1)")

    assert words[at : at + 6] == ("(1)", "The", "1", "red", "book", "and")


@pytest.mark.parametrize(
    ("parsed", "kept", "leftovers", "extra"),
    [
        ("a b c d", 4, [], 0),
        ("a b d", 3, [Leftover(2, ("c",))], 0),
        ("a b x d", 3, [Leftover(2, ("c",))], 1),
        ("a b c c d", 4, [], 1),
        ("", 0, [Leftover(0, ("a", "b", "c", "d"))], 0),
    ],
)
def test_lost_and_extra_words_are_found(
    parsed: str, kept: int, leftovers: list[Leftover], extra: int
) -> None:
    found = prove(["a", "b", "c", "d"], parsed.split())

    assert (found.kept, list(found.leftovers), found.extra) == (kept, leftovers, extra)


def test_words_in_another_order_do_not_count() -> None:
    found = prove(["a", "b", "c", "d", "e", "f"], ["d", "e", "f", "a", "b", "c"])

    assert found.kept == 3
    assert not found.is_enough


def test_the_limit_is_exact() -> None:
    page = [str(number) for number in range(1000)]

    assert prove(page, page[:995]).is_enough
    assert not prove(page, page[:994]).is_enough
    assert not prove([], []).is_enough


def test_a_page_without_one_direction_is_refused() -> None:
    with pytest.raises(ValueError, match="exactly once"):
        page_words(b"<p>1. Books</p>")
