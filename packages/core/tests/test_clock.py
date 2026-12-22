"""Tests for the clock and India-time dates (COR-23, Appendix C)."""

import time
from datetime import timedelta

from niyam_core.clock import Clock, SystemClock


def test_system_clock_returns_the_current_time_in_utc() -> None:
    clock: Clock = SystemClock()

    before = time.time()
    now = clock.now()
    after = time.time()

    assert now.utcoffset() == timedelta(0)
    # A datetime holds whole microseconds, so allow for rounding.
    assert before - 0.001 <= now.timestamp() <= after + 0.001
