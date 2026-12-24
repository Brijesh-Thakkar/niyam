"""Tests for the versions of a paragraph (COR-23, COR-24). Every page here is invented."""

from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

from hypothesis import given
from hypothesis import strategies as st

from invented_page import START, marker, note, p, page
from niyam_core.clock import FixedClock
from niyam_corpus.dates import Basis, BasisKind, Dates, Source, Status, status, status_now
from niyam_corpus.direction_dates import read_dates
from niyam_corpus.pages import Page
from niyam_corpus.parse import Problem, parse
from niyam_corpus.versions import Snapshot, Version, history, overlaps, replace_directions

FIRST = datetime(2026, 1, 5, tzinfo=UTC)
SECOND = datetime(2026, 7, 5, tzinfo=UTC)
ISSUED = date(2025, 6, 1)
CHANGED = date(2026, 7, 1)
COMMENCEMENT = "1. These Directions shall come into force with immediate effect."
CHANGE = note(1, "Substituted with effect from July 1, 2026")


def snapshot(
    *texts: str,
    notes: str = "",
    at: datetime = FIRST,
    name: str = "lib-2025",
    first: str = COMMENCEMENT,
    start: str = START,
) -> Snapshot:
    direction = parse(name, page(p(first, *texts), notes=notes, start=start))
    return Snapshot(f"{at:%m}" * 32, at, direction, read_dates(direction))


def of(versions: list[Version], name: str) -> list[Version]:
    return [version for version in versions if version.paragraph_id == f"lib-2025/{name}"]


def test_one_original_gives_one_version_of_each_part() -> None:
    found, problems = history([snapshot("2. Books", "(1) One  \N{EM DASH} x")])

    assert problems == []
    assert [version.paragraph_id for version in found] == [
        "lib-2025/1",
        "lib-2025/2",
        "lib-2025/2(1)",
    ]
    paragraph, part = found[1:]
    assert paragraph.text == "2. Books\n(1) One \N{EM DASH} x"
    assert (paragraph.parent_id, part.parent_id) == (None, "lib-2025/2")
    assert (paragraph.kind, part.kind) == ("paragraph", "sub-paragraph")
    assert part.headings == ("Chapter I \N{EN DASH} Books", "A. Lending")
    assert part.search == "(1) one - x"
    assert (part.known_from, part.known_to) == (FIRST, None)
    assert part.dates.valid_from == ISSUED


def test_a_newer_text_ends_the_older_one_on_its_own_date() -> None:
    newer = snapshot(f"2. {marker(1)}Seven days", "3. x", notes=CHANGE, at=SECOND)
    found, problems = history([snapshot("2. Five days", "3. x"), newer])

    assert problems == []
    assert len(of(found, "3")) == 1
    first, ended, new = of(found, "2")
    # What we knew at first stays as it was.
    assert (first.dates.valid_to, first.known_from, first.known_to) == (None, FIRST, SECOND)
    assert (ended.text, ended.dates.valid_to, ended.known_from) == ("2. Five days", CHANGED, SECOND)
    assert (new.text, new.dates.valid_from, new.known_to) == ("2. Seven days", CHANGED, None)
    day_before = CHANGED - timedelta(days=1)
    assert [status(v.dates, day_before) for v in (ended, new)] == [Status.IN_FORCE, Status.UNKNOWN]
    assert [status(v.dates, CHANGED) for v in (ended, new)] == [Status.SUPERSEDED, Status.IN_FORCE]
    assert overlaps(found) == []


def test_a_new_text_without_a_new_date_is_unknown_and_stays_so() -> None:
    again = snapshot("2.  SEVEN", at=SECOND + timedelta(days=1))
    found, problems = history([snapshot("2. Five"), snapshot("2. Seven", at=SECOND), again])

    what = "a text with a date that an older text already has"
    assert problems == [Problem(what, "lib-2025/2")]
    assert of(found, "2")[-1].dates == Dates()
    assert of(found, "2")[0].known_to == SECOND


def test_a_change_that_is_dated_back_later_is_unknown() -> None:
    def seven(day: str, at: datetime) -> Snapshot:
        text = f"Amended with effect from July {day}, 2026"
        return snapshot(f"2. {marker(1)}Seven", notes=note(1, text), at=at)

    third = SECOND + timedelta(days=1)
    found, problems = history([snapshot("2. Five"), seven("9", SECOND), seven("1", third)])

    assert [problem.where for problem in problems] == ["lib-2025/2"]
    assert of(found, "2")[-1].dates == Dates()
    assert overlaps(found) == []


def test_a_new_text_with_an_unknown_date_stays_unknown() -> None:
    newer = snapshot(f"2. {marker(1)}Seven", notes=note(1, "Substituted"), at=SECOND)
    found, _ = history([snapshot("2. Five"), newer])

    assert [version.dates.valid_from for version in of(found, "2")] == [ISSUED, None]


def test_a_correction_of_spaces_keeps_the_date() -> None:
    found, problems = history([snapshot("2. A-B"), snapshot("2. A\N{EN DASH}B", at=SECOND)])

    assert problems == []
    assert [version.dates.valid_from for version in of(found, "2")] == [ISSUED, ISSUED]
    assert [version.known_to for version in of(found, "2")] == [SECOND, None]


def test_a_paragraph_that_disappears_is_no_longer_known_and_can_return() -> None:
    third = snapshot("2. x", at=SECOND + timedelta(days=1))
    found, problems = history([snapshot("2. x"), snapshot(at=SECOND), third])

    assert problems == [Problem("a paragraph that is no longer there", "lib-2025/2")]
    assert [version.known_to for version in of(found, "2")] == [SECOND, None]


# One Direction replaces another

PAGES = {
    name: Page(name, "", "Libraries", "Books") for name in ("lib-2025", "lib-2026", "lib-2027")
}
REPLACES = (
    "2. Libraries shall continue to be governed by the Reserve Bank of India (Libraries - Books) "
    "Directions, 2025 until the date of commencement of these Directions. On such commencement, "
    "the said Directions shall stand repealed."
)
LATER = "1. These Directions shall come into force with effect from April 1, 2027."


def switch(*snapshots: Snapshot) -> tuple[list[Version], list[Problem]]:
    versions = [version for one in snapshots for version in history([one])[0]]
    return replace_directions(versions, {one.direction.page: one for one in snapshots}, PAGES)


def test_the_rules_switch_at_midnight_in_india_without_a_restart() -> None:
    new = snapshot(REPLACES, name="lib-2026", first=LATER, at=SECOND)
    found, problems = switch(snapshot("2. Books"), new)

    assert problems == []
    old, replacing = of(found, "2")[0], found[-1]
    assert old.dates.to_basis
    assert old.dates.to_basis.kind is BasisKind.REPLACEMENT
    assert [source.place for source in old.dates.to_basis.sources] == ["lib-2026/2", "lib-2026/1"]
    assert old.known_from == SECOND
    before = FixedClock(datetime(2027, 3, 31, 18, 29, 59, tzinfo=UTC))
    after = FixedClock(datetime(2027, 3, 31, 18, 30, tzinfo=UTC))
    seen = [[status_now(v.dates, clock) for v in (old, replacing)] for clock in (before, after)]
    assert seen == [[Status.IN_FORCE, Status.FUTURE], [Status.REPEALED, Status.IN_FORCE]]


def test_a_replacement_that_cannot_be_applied_is_reported() -> None:
    old = snapshot("2. Books")
    new = snapshot(REPLACES, name="lib-2026", first=LATER)
    undated = snapshot(REPLACES, name="lib-2026", first="1. Books are lent.")
    another = snapshot(REPLACES, name="lib-2027", first=LATER)

    assert switch(new)[1] == [Problem("it replaces a Direction that we don't have", "lib-2026/2")]
    found, problems = switch(old, undated)
    assert problems == [Problem("it replaces another, on an unknown date", "lib-2026/2")]
    assert of(found, "2")[0].dates.valid_to is None
    assert switch(old, new, another)[1] == [
        Problem("two Directions replace the same one", "lib-2025")
    ]


def test_a_change_after_the_end_is_unknown_until_the_end() -> None:
    late = note(1, "Substituted with effect from May 1, 2027")
    new = snapshot(REPLACES, name="lib-2026", first=LATER)
    found, problems = switch(snapshot(f"2. {marker(1)}Books", notes=late), new)

    assert problems == [Problem("it changes after its Direction ends", "lib-2025/2")]
    dates = of(found, "2")[0].dates
    assert (dates.valid_from, dates.valid_to) == (None, date(2027, 4, 1))


# Properties


def version(start: date | None, end: date | None = None) -> Version:
    source = (Source("lib", "lib/1", "x"),)
    dates = Dates(
        start,
        Basis(BasisKind.STATED, source) if start else None,
        end,
        Basis(BasisKind.NEW_TEXT, source) if end else None,
    )
    return Version("lib/1", None, "paragraph", (), "x", "0" * 64, dates, FIRST)


def test_overlaps_are_found() -> None:
    first = version(ISSUED, CHANGED)

    assert overlaps([version(CHANGED), first, version(None)]) == []
    assert overlaps([first, version(CHANGED - timedelta(days=1))]) == ["lib/1"]
    assert overlaps([version(ISSUED), version(CHANGED)]) == ["lib/1"]


@given(
    st.lists(
        st.tuples(st.sampled_from(["Five", "Six", "Seven"]), st.integers(0, 60) | st.none()),
        min_size=1,
        max_size=8,
    )
)
def test_versions_never_overlap_and_the_past_never_changes(
    pages: list[tuple[str, int | None]],
) -> None:
    snapshots = []
    for number, (text, days) in enumerate(pages):
        change = "" if days is None else f"{date(2025, 12, 31) + timedelta(days=days):%B %d, %Y}"
        notes = note(1, f"Amended with effect from {change}") if change else ""
        body = f"2. {marker(1) if change else ''}{text}"
        snapshots.append(snapshot(body, notes=notes, at=FIRST + timedelta(days=number)))
    found = history(snapshots)[0]

    assert overlaps(found) == []
    known = of(found, "2")
    for one in known:
        assert one.known_to is None or one.known_from < one.known_to
        if one.dates.valid_from and one.dates.valid_to:
            assert one.dates.valid_from < one.dates.valid_to
    current = sorted(v.dates.valid_from for v in known if v.known_to is None and v.dates.valid_from)
    assert all(first < then for first, then in pairwise(current))
    # A later original only ends what we knew. It never rewrites it.
    earlier = of(history(snapshots[:-1])[0], "2") if len(snapshots) > 1 else []
    for old, now in zip(earlier, known, strict=False):
        assert (old.text, old.dates, old.known_from) == (now.text, now.dates, now.known_from)
