"""Tests for the clock and India-time dates (COR-23, Appendix C)."""

import time
from datetime import UTC, datetime, timedelta, timezone

import pytest

from niyam_core.clock import Clock, FixedClock, SystemClock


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
