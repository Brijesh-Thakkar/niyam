"""Tests for the dates of a paragraph, and its status on a day (COR-20 to COR-24)."""

from datetime import UTC, date, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from niyam_core.clock import FixedClock
from niyam_corpus.dates import (
    Basis,
    BasisKind,
    Dates,
    Source,
    Status,
    read_date,
    status,
    status_now,
)

START = date(2027, 4, 1)
END = date(2028, 4, 1)


def basis(kind: BasisKind) -> Basis:
    return Basis(kind, (Source("lib", "lib/2", "words"),))


STATED = basis(BasisKind.STATED)
REPLACED = basis(BasisKind.REPLACEMENT)
NEVER_CHANGED = Dates(START, STATED)


def test_a_rule_starts_at_midnight_in_india_without_a_restart() -> None:
    last_second = FixedClock(datetime(2027, 3, 31, 18, 29, 59, tzinfo=UTC))
    midnight = FixedClock(datetime(2027, 3, 31, 18, 30, tzinfo=UTC))
    old = Dates(date(2025, 11, 28), STATED, START, REPLACED)

    assert (status_now(old, last_second), status_now(NEVER_CHANGED, last_second)) == (
        Status.IN_FORCE,
        Status.FUTURE,
    )
    assert (status_now(old, midnight), status_now(NEVER_CHANGED, midnight)) == (
        Status.REPEALED,
        Status.IN_FORCE,
    )


def test_a_newer_text_supersedes_the_older_one() -> None:
    older = Dates(START, STATED, END, basis(BasisKind.NEW_TEXT))

    assert status(older, END - timedelta(days=1)) is Status.IN_FORCE
    assert status(older, END) is Status.SUPERSEDED


def test_before_a_change_the_status_is_unknown() -> None:
    changed = Dates(START, basis(BasisKind.CHANGE))

    assert status(changed, START - timedelta(days=1)) is Status.UNKNOWN
    assert status(changed, START) is Status.IN_FORCE


def test_an_undated_start_is_never_in_force() -> None:
    not_announced = Dates(None, basis(BasisKind.NOT_ANNOUNCED))

    for day in (date.min, START, date.max):
        assert status(not_announced, day) is Status.FUTURE_UNDATED
        assert status(Dates(), day) is Status.UNKNOWN


def test_a_known_end_counts_even_if_the_start_is_unknown() -> None:
    dates = Dates(valid_to=END, to_basis=REPLACED)

    assert status(dates, END - timedelta(days=1)) is Status.UNKNOWN
    assert status(dates, END) is Status.REPEALED


@pytest.mark.parametrize(
    ("valid_from", "from_basis", "valid_to", "to_basis"),
    [
        (START, None, None, None),
        (START, basis(BasisKind.NOT_ANNOUNCED), None, None),
        (START, REPLACED, None, None),
        (None, STATED, None, None),
        (START, STATED, END, None),
        (START, STATED, None, REPLACED),
        (START, STATED, END, STATED),
        (START, STATED, START, REPLACED),
        (END, STATED, START, REPLACED),
    ],
)
def test_impossible_dates_are_refused(
    valid_from: date | None,
    from_basis: Basis | None,
    valid_to: date | None,
    to_basis: Basis | None,
) -> None:
    with pytest.raises(ValueError, match=r"start|end"):
        Dates(valid_from, from_basis, valid_to, to_basis)


@given(start=st.dates(max_value=date(9999, 1, 1)), length=st.integers(1, 9000), day=st.dates())
def test_a_paragraph_is_in_force_exactly_from_its_start_to_the_day_before_its_end(
    start: date, length: int, day: date
) -> None:
    end = min(start + timedelta(days=min(length, 300)), date.max)
    dates = Dates(start, STATED, end, REPLACED)

    assert (status(dates, day) is Status.IN_FORCE) == (start <= day < end)


@pytest.mark.parametrize(
    ("printed", "expected"),
    [
        ("April 1, 2027", START),
        ("April 01, 2027", START),
        ("February 29, 2028", date(2028, 2, 29)),
        ("February 29, 2027", None),
        ("April 0, 2027", None),
        ("Smarch 1, 2027", None),
        ("on April 1, 2027", None),
        ("", None),
    ],
)
def test_printed_dates(printed: str, expected: date | None) -> None:
    assert read_date(printed) == expected
