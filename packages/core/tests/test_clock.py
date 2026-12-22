"""Tests for the clock and India-time dates (COR-23, Appendix C)."""

import time
import zoneinfo
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from niyam_core.clock import IST, Clock, FixedClock, SystemClock, ist_day_start_utc, today_ist


def test_system_clock_returns_the_current_time_in_utc() -> None:
    clock: Clock = SystemClock()

    before = time.time()
    now = clock.now()
    after = time.time()

    assert now.utcoffset() == timedelta(0)
    # A datetime holds whole microseconds, so allow for rounding.
    assert before - 0.001 <= now.timestamp() <= after + 0.001


def test_fixed_clock_always_returns_the_same_instant() -> None:
    instant = datetime(2027, 3, 31, 18, 30, tzinfo=UTC)
    clock: Clock = FixedClock(instant)

    assert clock.now() == instant
    assert clock.now() == instant


def test_fixed_clock_rejects_a_naive_datetime() -> None:
    naive = datetime(2027, 4, 1)  # noqa: DTZ001 - naive on purpose

    with pytest.raises(ValueError, match="timezone-aware"):
        FixedClock(naive)


def test_fixed_clock_converts_other_timezones_to_utc() -> None:
    new_york_summer = timezone(timedelta(hours=-4))
    now = FixedClock(datetime(2027, 3, 31, 14, 30, tzinfo=new_york_summer)).now()

    # Equal instants compare equal in any timezone, so check the timezone as well.
    assert now == datetime(2027, 3, 31, 18, 30, tzinfo=UTC)
    assert now.tzinfo is UTC


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        (datetime(2027, 3, 31, 18, 29, 59, 999999, tzinfo=UTC), date(2027, 3, 31)),
        (datetime(2027, 3, 31, 18, 30, tzinfo=UTC), date(2027, 4, 1)),
    ],
    ids=["last microsecond of 31 March", "first instant of 1 April"],
)
def test_today_ist_changes_at_midnight_in_india(instant: datetime, expected: date) -> None:
    assert today_ist(FixedClock(instant)) == expected


def test_india_time_loads_without_system_timezone_files() -> None:
    zoneinfo.reset_tzpath(to=[])
    try:
        from_package = zoneinfo.ZoneInfo.no_cache("Asia/Kolkata")
    finally:
        zoneinfo.reset_tzpath()

    instant = datetime(2027, 4, 1, tzinfo=UTC)
    assert instant.astimezone(from_package).utcoffset() == timedelta(hours=5, minutes=30)
    assert IST.key == "Asia/Kolkata"


def test_india_day_starts_at_1830_utc_the_day_before() -> None:
    start = ist_day_start_utc(date(2027, 4, 1))

    assert start == datetime(2027, 3, 31, 18, 30, tzinfo=UTC)
    assert start.tzinfo is UTC


@given(day=st.dates(min_value=date(1990, 1, 1), max_value=date(2100, 12, 31)))
def test_day_start_is_the_exact_boundary_between_two_dates(day: date) -> None:
    start = ist_day_start_utc(day)

    assert today_ist(FixedClock(start)) == day
    just_before = FixedClock(start - timedelta(microseconds=1))
    assert today_ist(just_before) == day - timedelta(days=1)
