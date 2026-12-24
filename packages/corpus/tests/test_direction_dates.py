"""Tests for reading dates from a Direction (COR-20, COR-21). Every page here is invented."""

from datetime import date

import pytest

from invented_page import START, marker, note, p, page, table
from niyam_corpus.dates import BasisKind, Dates, Status, status
from niyam_corpus.direction_dates import TOP_OF_THE_PAGE, DatedDirection, read_dates
from niyam_corpus.parse import parse

ISSUED = date(2025, 6, 1)
COMMENCEMENT = "1. These Directions shall come into force with immediate effect."
VIDE = "vide the Library Amendment Directions, 2026 dated May 2, 2026."


def dated(
    *body: str, notes: str = "", start: str = START, first: str = COMMENCEMENT
) -> DatedDirection:
    return read_dates(parse("lib", page(p(first) + "".join(body), notes=notes, start=start)))


def problems(found: DatedDirection) -> list[tuple[str, str]]:
    return [
        (problem.what, problem.where)
        for problem in found.problems
        if not problem.what.startswith("to approve")
    ]


def starts(found: DatedDirection) -> dict[str, date | None]:
    return {name.removeprefix("lib/"): dates.valid_from for name, dates in found.parts.items()}


class TestTheStart:
    @pytest.mark.parametrize(
        ("words", "kind"),
        [
            ("with immediate effect", BasisKind.IMMEDIATE),
            ("from the date of issue", BasisKind.ISSUE),
            (
                "on the day they are placed on the official website of the RBI",
                BasisKind.PUBLICATION,
            ),
            ("on the day the RBI places them on its official website", BasisKind.PUBLICATION),
        ],
    )
    def test_the_date_at_the_top_counts_and_a_person_has_to_approve_it(
        self, words: str, kind: BasisKind
    ) -> None:
        text = f"1. These directions shall come into effect {words}."
        found = dated(first=text)

        assert found.start.valid_from == ISSUED
        assert found.start.from_basis
        assert found.start.from_basis.kind is kind
        commencement, top = found.start.from_basis.sources
        assert (commencement.document, commencement.place) == ("lib", "lib/1")
        assert commencement.words == text
        assert (top.place, top.words) == (TOP_OF_THE_PAGE, "June 1, 2025")
        assert [(x.what, x.where) for x in found.problems] == [
            (f"to approve: {kind.value}", "lib/1")
        ]

    def test_a_stated_date_needs_no_other_source(self) -> None:
        found = dated(
            first="1. (1) These Directions shall come into force with effect from April 1, 2027."
        )

        assert found.start.valid_from == date(2027, 4, 1)
        assert found.start.from_basis
        assert found.start.from_basis.kind is BasisKind.STATED
        assert found.start.from_basis.sources[0].place == "lib/1(1)"
        assert found.problems == ()

    @pytest.mark.parametrize(
        "words",
        [
            "1. These Directions shall come into force from a date to be communicated separately.",
            "1. The effective date of these Directions will be communicated separately.",
        ],
    )
    def test_a_start_that_is_not_announced(self, words: str) -> None:
        found = dated(p("2. Books"), first=words)

        assert status(found.parts["lib/2"], date.max) is Status.FUTURE_UNDATED
        assert problems(found) == [("a start that isn't announced yet", "lib/1")]

    @pytest.mark.parametrize(
        "words",
        [
            "when the Bank says so",
            "with effect from June 31, 2027",
            "from the date of issue or later",
        ],
    )
    def test_words_that_we_cannot_read_give_no_date(self, words: str) -> None:
        found = dated(first=f"1. These Directions shall come into force {words}.")

        assert found.start == Dates()
        assert problems(found) == [("a commencement that we can't read", "lib/1")]

    def test_no_commencement_gives_no_date(self) -> None:
        found = dated(first="1. Books are lent.")

        assert found.parts == {"lib/1": Dates()}
        assert problems(found) == [("no commencement paragraph that we can read", "lib")]

    def test_two_commencements_that_disagree_give_no_date(self) -> None:
        other = "2. These Directions shall come into force from April 1, 2027."

        assert dated(p(other)).start == Dates()
        assert problems(dated(p(other))) == [("commencement paragraphs that disagree", "lib")]
        assert dated(p(COMMENCEMENT.replace("1.", "2."))).start.valid_from == ISSUED

    @pytest.mark.parametrize("dates", ["", "<p>June 1, 2025</p><p>June 2, 2025</p>"])
    def test_without_one_date_at_the_top_an_immediate_start_is_unknown(self, dates: str) -> None:
        start = START.replace("<p align='right'>June 1, 2025</p>", dates)
        found = dated(start=start)

        assert (found.issued_on, found.start) == (None, Dates())
        assert problems(found) == [("no single date at the top of the page", "lib")]

    def test_updated_as_on_is_only_information(self) -> None:
        start = START.replace("Introduction", "The Library Directions (Updated as on May 5, 2026)")
        found = dated(start=start.replace("LIB/1", "RBI/LIB/1"))

        assert found.updated_as_on == date(2026, 5, 5)
        assert found.reference == "RBI/LIB/1\nREC.No.1"
        assert (found.issued_on, found.start.valid_from) == (ISSUED, ISSUED)
        assert (dated().updated_as_on, dated().reference) == (None, "")

    def test_other_words_about_a_start_are_reported(self) -> None:
        found = dated(
            p(
                "Provided that rooms take effect later.",
                "2. x",
                "(1) w.e.f. May 1, 2030",
                "3. Take effective care",
            )
        )

        assert problems(found) == [
            ("words about a start that we don't use", "lib/1"),
            ("words about a start that we don't use", "lib/2(1)"),
        ]


class TestChanges:
    def test_a_change_moves_the_part_what_is_in_it_and_what_contains_it(self) -> None:
        found = dated(
            p("2. Books", "(1) One", f"(2) {marker(1)}Two", "(i) Deep", "(3) Three", "3. Rooms"),
            notes=note(1, f"Substituted with effect from May 2, 2026 {VIDE}"),
        )

        changed = date(2026, 5, 2)
        assert starts(found) == {
            "1": ISSUED,
            "2": changed,
            "2(1)": ISSUED,
            "2(2)": changed,
            "2(2)(i)": changed,
            "2(3)": ISSUED,
            "3": ISSUED,
        }
        basis = found.parts["lib/2"].from_basis
        assert basis
        assert basis.kind is BasisKind.CHANGE
        assert (basis.sources[0].document, basis.sources[0].place) == ("lib", "footnote 1")
        assert basis.sources[0].words.startswith("Substituted with effect from May 2, 2026")
        before = date(2026, 5, 1)
        assert status(found.parts["lib/2"], before) is Status.UNKNOWN
        assert status(found.parts["lib/2(1)"], before) is Status.IN_FORCE
        assert problems(found) == []

    def test_a_change_in_text_without_a_number_or_in_a_table(self) -> None:
        found = dated(
            p("2. Books", "(1) One", f"[Explanation: {marker(1)}x]", "3. Rooms", "(1) x")
            + table(["Kind"], [f"{marker(2)}Old"]),
            notes=note(1, "Inserted w.e.f. May 2, 2026") + note(2, "Added w.e.f. May 3, 2026"),
        )

        assert starts(found)["2"] == date(2026, 5, 2)
        assert starts(found)["2(1)"] == ISSUED
        assert (starts(found)["3"], starts(found)["3(1)"]) == (date(2026, 5, 3), ISSUED)

    @pytest.mark.parametrize("text", ["{}[2A. Two", "[{}2A. Two"])
    def test_a_bracket_can_cover_several_paragraphs(self, text: str) -> None:
        found = dated(
            p("2. One", text.format(marker(1)), "(1) x", "2B. Three [aside]", "(1) x]", "3. Four]"),
            notes=note(1, "Inserted with effect from May 2, 2026"),
        )

        changed = date(2026, 5, 2)
        assert starts(found) == {
            "1": ISSUED,
            "2": ISSUED,
            "2A": changed,
            "2A(1)": changed,
            "2B": changed,
            "2B(1)": changed,
            "3": ISSUED,
        }

    def test_a_bracket_that_never_closes_is_reported(self) -> None:
        found = dated(
            p(f"{marker(1)}[2. One", "3. Two"), notes=note(1, "Inserted w.e.f. May 2, 2026")
        )

        assert starts(found) == {"1": ISSUED, "2": date(2026, 5, 2), "3": ISSUED}
        assert problems(found) == [("a change with a bracket that never closes", "lib/2")]

    def test_the_last_of_several_changes_counts(self) -> None:
        found = dated(
            p(f"2. {marker(1)}Books", f"(1) {marker(2)}One", f"(2) {marker(3)}Two"),
            notes=note(1, "Inserted w.e.f. May 2, 2026")
            + note(2, "Amended w.e.f. June 3, 2026")
            + note(3, "Amended w.e.f. June 3, 2026"),
        )

        basis = found.parts["lib/2"].from_basis
        assert starts(found)["2"] == date(2026, 6, 3)
        assert basis
        assert [source.place for source in basis.sources] == ["footnote 2", "footnote 3"]

    @pytest.mark.parametrize(
        ("text", "what"),
        [
            ("Inserted later", "a change without one date that we can read"),
            (
                "Inserted with effect from May 2, 2026 and with effect from May 3, 2026",
                "a change without one date that we can read",
            ),
            (
                "Inserted with effect from May 2, 2024",
                "a change from before the start of the Direction",
            ),
        ],
    )
    def test_a_change_without_a_good_date_is_unknown(self, text: str, what: str) -> None:
        found = dated(p("2. Books", f"(1) {marker(1)}One", "3. x"), notes=note(1, text))

        assert starts(found) == {"1": ISSUED, "2": None, "2(1)": None, "3": ISSUED}
        assert problems(found) == [(what, "footnote 1")]

    def test_a_change_on_the_first_day_changes_nothing(self) -> None:
        found = dated(p(f"2. {marker(1)}x"), notes=note(1, "Inserted w.e.f. June 1, 2025"))

        assert found.parts["lib/2"] == found.start

    def test_a_change_without_a_place_moves_everything(self) -> None:
        found = dated(p("2. Books"), notes=note(1, "Inserted w.e.f. May 2, 2026"))

        assert set(starts(found).values()) == {date(2026, 5, 2)}
        assert problems(found) == [("a change, but not of what", "footnote 1")]

    def test_a_removed_text_is_reported(self) -> None:
        found = dated(
            p("2. Books", f"(1) {marker(1)}[***]"), notes=note(1, "Deleted w.e.f. May 2, 2026")
        )

        assert problems(found) == [("a removed text, of which only the number is left", "lib/2(1)")]

    def test_an_ordinary_footnote_changes_nothing(self) -> None:
        found = dated(p(f"2. {marker(1)}x"), notes=note(1, "With effect from May 2, 2026"))

        assert starts(found) == {"1": ISSUED, "2": ISSUED}


def test_a_direction_that_replaces_another_is_recognised() -> None:
    title = "Reserve Bank of India (Libraries \N{EN DASH} Books) Directions, 2025"
    text = (
        f"2. Libraries shall continue to be governed by the {title} until the date of commencement "
        "of these Directions. On such commencement, the said Directions shall stand repealed."
    )
    (found,) = dated(p(text)).replaces

    assert found.title == title
    assert (found.source.document, found.source.place) == ("lib", "lib/2")
    assert found.source.words == text
    assert dated(p("2. The existing Directions stand repealed.")).replaces == ()
