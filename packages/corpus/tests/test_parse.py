"""Tests for the parser (COR-10 to COR-12). Every page here is invented."""

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invented_page import END, head, marker, note, p, page, table
from niyam_corpus.parse import Direction, Kind, Node, ParseError, normalise, parse


def direction(body: str, *, notes: str = "", end: str = END) -> Direction:
    return parse("lib", page(body, notes=notes, end=end))


def ids(found: Direction) -> list[str]:
    return [node.id.removeprefix("lib/") for node in found.tree.walk() if node.id]


def node(found: Direction, name: str) -> Node:
    (one,) = [node for node in found.tree.walk() if node.id == f"lib/{name}"]
    return one


def problems(found: Direction) -> list[tuple[str, str]]:
    return [(problem.what, problem.where) for problem in found.problems]


def children(node: Node) -> list[tuple[Kind, str]]:
    return [(child.kind, child.text.exact) for child in node.children]


class TestTheTree:
    def test_chapters_sections_paragraphs_and_items_are_nested(self) -> None:
        found = direction(
            p("1. Books:", "(1) One", "(i) Two", "(a) Three", "a. Four", "b. Five", "(2) Six")
            + head("A.1 Late books")
            + p("2. Fines")
            + "<p class='head' align='center'>Chapter-II - Rooms</p>"
            + head("Rooms in general")
            + p("3. Rooms")
        )

        assert problems(found) == []
        assert ids(found) == [
            "1",
            "1(1)",
            "1(1)(i)",
            "1(1)(i)(a)",
            "1(1)(i)(a)(a)",
            "1(1)(i)(a)(b)",
            "1(2)",
            "2",
            "3",
        ]
        preface, first, second, signature = found.tree.children
        assert [part.kind for part in (preface, first, second, signature)] == [
            Kind.PREFACE,
            Kind.CHAPTER,
            Kind.CHAPTER,
            Kind.SIGNATURE,
        ]
        assert (first.label, second.label) == ("I", "II")
        (lending,) = first.children
        assert (lending.kind, lending.label) == (Kind.SECTION, "A")
        assert [child.kind for child in lending.children] == [Kind.PARAGRAPH, Kind.SECTION]
        assert lending.children[1].label == "A.1"
        assert second.children[0].label == ""
        assert node(found, "1(1)").kind is Kind.SUB_PARAGRAPH
        assert node(found, "1(1)(i)").kind is Kind.ITEM

    def test_the_text_before_paragraph_1_is_kept(self) -> None:
        preface = direction(p("1. Books")).tree.children[0]

        assert [child.kind for child in preface.children] == [
            Kind.TEXT,
            Kind.TEXT,
            Kind.TABLE,
            Kind.HEADING,
            Kind.TEXT,
        ]
        assert preface.children[0].text.exact == "LIB/1\nREC.No.1"

    def test_a_bold_paragraph_with_a_number_is_not_a_heading(self) -> None:
        found = direction(head("1. Books") + p("(1) One"))

        assert ids(found) == ["1", "1(1)"]

    def test_text_in_no_block_is_kept(self) -> None:
        found = direction(p("1. Books") + "loose <b>words</b>" + p("2. Rooms"))

        assert children(node(found, "1")) == [(Kind.TEXT, "loose words")]

    def test_a_page_with_another_structure_is_refused(self) -> None:
        with pytest.raises(ParseError, match="exactly once"):
            parse("lib", b"<p>1. Books</p>")
        with pytest.raises(ParseError, match="no chapter"):
            parse("lib", page(p("Books"), start=""))
        with pytest.raises(ParseError, match="a block inside <h3>"):
            direction("<h3>1. Books<div>x</div></h3>")
        with pytest.raises(ParseError, match="a table inside a table"):
            direction(p("1. Books") + table(["a", table(["b"])]))


class TestNumbers:
    def test_i_after_h_is_a_letter_if_j_follows(self) -> None:
        letters = [f"({letter}) x" for letter in "abcdefghij"]

        assert ids(direction(p("1. Books", *letters)))[-2:] == ["1(i)", "1(j)"]

    def test_i_after_h_is_roman_if_ii_follows(self) -> None:
        letters = [f"({letter}) x" for letter in "abcdefgh"]
        found = direction(p("1. Books", *letters, "(i) x", "(ii) x"))

        assert ids(found)[-3:] == ["1(h)", "1(h)(i)", "1(h)(ii)"]
        assert problems(found) == []

    def test_i_after_h_at_the_end_is_reported(self) -> None:
        letters = [f"({letter}) x" for letter in "abcdefgh"]
        found = direction(p("1. Books", *letters, "(i) x"))

        assert problems(found) == [("a number with two meanings", "lib/1(h) (i)")]

    def test_inserted_numbers_are_in_order(self) -> None:
        found = direction(
            p("1. Books", "(1) x", "(1A) x", "(2) x", "(vi) x")
            + p("1A. Rooms", "[2A. x".replace("2A", "1B"), "2. Fines", "(i) x", "(ii) x")
            + p("(iia) x", "(iib) x", "(iii) x")
        )

        assert "1(1A)" in ids(found)
        assert ids(found)[-8:] == ["1A", "1B", "2", "2(i)", "2(ii)", "2(iia)", "2(iib)", "2(iii)"]
        assert problems(found) == [("a gap in the numbers before", "lib/1(2) (vi)")]

    def test_a_number_in_the_first_line_starts_an_item(self) -> None:
        found = direction(p("1. (1) One", "(2) Two"))

        assert ids(found) == ["1", "1(1)", "1(2)"]
        assert node(found, "1").text.exact == "1."
        assert node(found, "1(1)").text.exact == "(1) One"

    def test_a_number_after_a_short_title_counts_if_the_list_goes_on(self) -> None:
        found = direction(p("1. Books", "(1) Case: (i) One", "(a) x", "(b) x", "(ii) Two", "(2) x"))

        assert problems(found) == []
        assert ids(found) == [
            "1",
            "1(1)",
            "1(1)(i)",
            "1(1)(i)(a)",
            "1(1)(i)(b)",
            "1(1)(ii)",
            "1(2)",
        ]
        assert node(found, "1(1)").text.exact == "(1) Case:"

    @pytest.mark.parametrize(
        "texts",
        [
            ("(1) Case: (i) one and (ii) two", "(2) x"),
            ("(1) Case: (i) one", "(2) x", "(i) x", "(ii) x"),
        ],
    )
    def test_a_list_inside_a_sentence_stays_there(self, texts: tuple[str, ...]) -> None:
        assert "1(1)(i)" not in ids(direction(p("1. Books", *texts)))

    def test_a_missing_paragraph_or_item_is_reported_and_not_repaired(self) -> None:
        found = direction(p("1. Books", "(1) x", "(3) x", "3. Rooms", "(b) x"))

        assert ids(found) == ["1", "1(1)", "1(3)", "3", "3(b)"]
        assert sorted(problems(found)) == [
            ("a gap in the numbers before", "lib/1(1) (3)"),
            ("a gap in the numbers before", "lib/3"),
            ("a gap in the numbers before", "lib/3 (b)"),
        ]

    def test_equal_numbers_get_no_id_and_are_reported(self) -> None:
        found = direction(
            p("1. Books", "(1) x", "(i) One", "(a) Deep", "(i) Two", "(ii) Three", "2. x", "2. y")
        )

        # A citation stops at 1(1): nothing says which of the two "(i)" is meant.
        assert ids(found) == ["1", "1(1)", "1(1)(ii)"]
        assert ("the same ID more than once", "lib/1(1)(i)") in problems(found)
        assert ("the same ID more than once", "lib/2") in problems(found)
        assert node(found, "1(1)").full_text() == "(1) x\n(i) One\n(a) Deep\n(i) Two\n(ii) Three"

    def test_a_footnote_on_an_equal_number_names_the_part_above(self) -> None:
        found = direction(
            p("1. Books", "(i) One", f"(i) {marker(1)}Two"), notes=note(1, "Only a remark")
        )

        assert found.footnotes[0].nodes == ("lib/1",)

    def test_an_item_before_any_paragraph_has_no_id(self) -> None:
        found = direction(p("(1) x", "1. Books"))

        assert ids(found) == ["1"]
        assert problems(found) == [("a number outside a paragraph", "(1)")]

    def test_numbers_can_repeat_in_an_annex(self) -> None:
        found = direction(
            p("1. Books", "(1) x"),
            end=END
            + head("Annex \N{EN DASH} I")
            + head("Forms")
            + p("1. Form", "(1) x")
            + head("Annex II")
            + p("1. Form"),
        )

        assert problems(found) == []
        assert ids(found) == [
            "1",
            "1(1)",
            "annex-I",
            "annex-I/1",
            "annex-I/1(1)",
            "annex-II",
            "annex-II/1",
        ]


class TestTextWithoutANumber:
    def test_a_proviso_stays_with_the_item_if_the_list_goes_on(self) -> None:
        found = direction(p("1. Books", "(1) One", "(i) x", "Provided that no", "(2) Two"))

        assert children(node(found, "1(1)"))[1] == (Kind.PROVISO, "Provided that no")
        assert problems(found) == []

    def test_a_proviso_after_the_last_item_goes_to_the_paragraph(self) -> None:
        found = direction(
            p("1. Books", "(1) One", "Provided that", "(i) x", "(ii) x", "Explanation: y")
        )

        assert ids(found) == ["1", "1(1)", "1(i)", "1(ii)"]
        assert [kind for kind, _ in children(node(found, "1"))] == [
            Kind.SUB_PARAGRAPH,
            Kind.PROVISO,
            Kind.SUB_PARAGRAPH,
            Kind.SUB_PARAGRAPH,
            Kind.EXPLANATION,
        ]
        assert node(found, "1(i)").after is Kind.PROVISO
        assert node(found, "1(ii)").after is None

    def test_a_list_after_a_proviso_is_not_taken_for_the_next_number(self) -> None:
        texts = ("(ii) x", "Provided that", "(a) x", "(b) x", "(iii) x", "(2) y")
        found = direction(p("1. Books", "(1) One", "(i) x", *texts))

        assert ids(found)[3:] == ["1(1)(ii)", "1(1)(ii)(a)", "1(1)(ii)(b)", "1(1)(iii)", "1(2)"]

    def test_lists_without_printed_numbers_get_no_id(self) -> None:
        items = "<li><p>One</p></li><li>Two</li>"
        found = direction(
            p("1. Books", "(1) x") + f"<ol type='i'>{items}</ol><ul>{items}</ul>" + p("(2) x")
        )

        assert ids(found) == ["1", "1(1)", "1(2)"]
        assert [(c.kind, c.text.exact, c.list_style) for c in node(found, "1(1)").children] == [
            (Kind.LIST_ITEM, "One", "i"),
            (Kind.LIST_ITEM, "Two", "i"),
            (Kind.LIST_ITEM, "One", "bullet"),
            (Kind.LIST_ITEM, "Two", "bullet"),
        ]


class TestText:
    def test_the_exact_text_has_the_spaces_of_a_browser(self) -> None:
        found = direction(p("1. Two\r\n  <b>big</b> books,&nbsp;\N{RUPEE SIGN}5<br> or\tmore "))

        assert node(found, "1").text.exact == "1. Two big books,\xa0\N{RUPEE SIGN}5\nor more"

    def test_the_search_text_is_separate(self) -> None:
        text = node(
            direction(p("1. \N{LEFT SINGLE QUOTATION MARK}A\xa0Book\N{EN DASH}x")), "1"
        ).text

        assert text.exact == "1. \N{LEFT SINGLE QUOTATION MARK}A\xa0Book\N{EN DASH}x"
        assert text.search == "1. 'a book-x"
        assert normalise("CO\N{NON-BREAKING HYPHEN}OP") == "co-op"

    def test_the_full_text_has_everything_in_the_order_of_the_page(self) -> None:
        body = p("1. Books", "(1) One") + table(["a", "b"], ["c", "d"]) + p("(2) Two")

        assert node(direction(body), "1").full_text() == "1. Books\n(1) One\na\tb\nc\td\n(2) Two"

    def test_a_wrong_character_stops_the_parser(self) -> None:
        with pytest.raises(UnicodeDecodeError):
            parse("lib", page(p("1. Books")).replace(b"Books", b"B\xff"))

    def test_nothing_is_loaded_from_a_file(self, tmp_path: Path) -> None:
        secret = tmp_path / "secret"
        secret.write_text("zebra")
        entity = f'<!DOCTYPE html [<!ENTITY e SYSTEM "{secret.as_uri()}">]>'
        found = parse("lib", entity.encode() + page(p("1. Books &e; end")))

        assert "zebra" not in found.tree.full_text()


class TestFootnotes:
    def test_a_marker_is_removed_and_real_numbers_stay(self) -> None:
        found = direction(
            p(
                f"1. Rules {marker(1)}approved by 3 of 20{marker(2)} readers",
                f"(1) {marker(1)}Two",
                f"[{marker(2)}Explanation: x]",
            ),
            notes=note(1, "First.") + note(2, "Second."),
        )
        paragraph = node(found, "1")

        assert paragraph.text.exact == "1. Rules approved by 3 of 20 readers"
        assert [(m.offset, m.printed) for m in paragraph.text.markers] == [(9, "1"), (28, "2")]
        assert node(found, "1(1)").text.exact == "(1) Two"
        assert children(paragraph)[1] == (Kind.EXPLANATION, "[Explanation: x]")
        assert [f.nodes for f in found.footnotes] == [("lib/1", "lib/1(1)"), ("lib/1",)]
        assert problems(found) == []

    def test_an_amendment_gives_its_change_date_and_link(self) -> None:
        link = "<a href='https://www.rbi.org.in/x?Id=1' class='links'>The Lending Amendment</a>"
        found = direction(
            p(f"1. Books{marker(1)}{marker(2)}"),
            notes=note(1, f"Inserted with effect from June 5, 2026, vide {link} dated May 1, 2026.")
            + note(2, "Substituted w.e.f. July 1, 2026"),
        )
        first, second = found.footnotes

        assert (first.number, first.change, first.effective) == ("1", "Inserted", "June 5, 2026")
        assert first.amendment == ("The Lending Amendment", "https://www.rbi.org.in/x?Id=1")
        assert (second.effective, second.amendment) == ("July 1, 2026", None)
        assert problems(found) == [("a change without a date or a link", "footnote 2")]

    def test_the_other_way_of_writing_a_footnote_is_read(self) -> None:
        notes = "<p class='footnote'><sup><a id='F1'></a>1 </sup>Only a remark.</p>"
        (one,) = direction(p(f"1. Books{marker(1)}"), notes=notes).footnotes

        assert (one.number, one.text.exact, one.change) == ("1", "Only a remark.", None)

    def test_a_marker_or_footnote_alone_is_reported(self) -> None:
        found = direction(p(f"1. Books{marker(1)}"), notes=note(2, "x"))

        assert problems(found) == [
            ("a marker without a footnote", "F1"),
            ("a footnote without a marker", "2"),
        ]

    def test_markers_in_a_heading_or_table_have_a_place(self) -> None:
        body = p("1. Books") + table(["a", f"b{marker(1)}"], ["c", "d"])
        found = direction(body + head(f"{marker(1)}[B. Rooms"), notes=note(1, "x"))

        assert found.footnotes[0].nodes == ("lib/1", "section B")

    def test_pictures_and_other_raised_text_are_reported(self) -> None:
        found = direction(p("1. 10<sup>2</sup> books <img src='x.jpg'>"))

        assert node(found, "1").text.exact == "1. 102 books"
        assert sorted(problems(found)) == [
            ("a raised or lowered text that isn't a marker", "lib"),
            ("an image, whose words we can't read", "lib"),
        ]


class TestTables:
    def test_a_table_stays_a_table_with_its_headings(self) -> None:
        found = direction(
            p("1. Books") + table(["Kind", "Days"], ["Old<br>ones", "7"], ["<p>New</p>", "3"])
        )
        (node_of_table,) = node(found, "1").children
        printed = node_of_table.table

        assert printed
        assert printed.heading_rows == 1
        assert [[cell.text.exact for cell in row] for row in printed.rows] == [
            ["Kind", "Days"],
            ["Old\nones", "7"],
            ["New", "3"],
        ]

    def test_two_rows_of_headings_and_wide_cells_are_kept(self) -> None:
        rows = (
            "<tr><td></td><td align='center' colspan='2'><span class='head'>Days</span></td></tr>"
            "<tr><td align='center'>Kind</td><td align='center'>May</td>"
            "<td align='center'>June</td></tr>"
            "<tr><td rowspan='2'>Old</td><td>7</td><td>8</td></tr><tr><td>1</td><td>2</td></tr>"
        )
        printed = node(direction(p("1. x") + f"<table>{rows}</table>"), "1").children[0].table

        assert printed
        assert printed.heading_rows == 2
        assert printed.rows[0][1].colspan == 2
        assert printed.rows[2][0].rowspan == 2

    def test_a_table_without_headings_says_so(self) -> None:
        body = p("1. x") + table(["Fine", "5"], ["Days", "2"], centred=False)
        printed = node(direction(body), "1").children[0].table

        assert printed
        assert printed.heading_rows == 0


paragraphs = st.lists(st.integers(min_value=0, max_value=12), min_size=1, max_size=8)


def body_of(sizes: list[int], inserted: int | None = None) -> str:
    parts = []
    for number, size in enumerate(sizes, 1):
        parts.append(p(f"{number}. Books", *(f"({chr(96 + n)}) x" for n in range(1, size + 1))))
        if inserted == number:
            parts.append(p(f"{number}A. New", "(1) x", "Provided that y"))
    return "".join(parts)


@given(paragraphs)
def test_the_same_page_always_gives_the_same_ids(sizes: list[int]) -> None:
    first, second = direction(body_of(sizes)), direction(body_of(sizes))

    assert first == second
    assert len(ids(first)) == len(set(ids(first))) == len(sizes) + sum(sizes)


@given(paragraphs, st.data())
def test_a_new_paragraph_does_not_change_the_other_ids(
    sizes: list[int], data: st.DataObject
) -> None:
    at = data.draw(st.integers(min_value=1, max_value=len(sizes)))
    before, after = ids(direction(body_of(sizes))), ids(direction(body_of(sizes, at)))

    new = {f"{at}A", f"{at}A(1)"}
    assert [name for name in after if name not in new] == before
    assert new <= set(after)
