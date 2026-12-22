"""The current time, and dates in India.

Legal dates start at 00:00 India time, which is 18:30 UTC the day before (PRD Appendix C).
Rule status is worked out from dates when a question is asked (COR-23), so code that needs
the time takes a ``Clock``. Tests can then choose the time.
"""

from datetime import UTC, date, datetime, time
from typing import Protocol
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class Clock(Protocol):
    """Something that knows the current time."""

    def now(self) -> datetime:
        """Return the current instant, always timezone-aware and in UTC."""
        ...


class SystemClock:
    """The real time. This is the only place that reads the machine's clock."""

    def now(self) -> datetime:
        """Return the current instant in UTC."""
        return datetime.now(UTC)  # noqa: TID251 - the one allowed call


class FixedClock:
    """A clock stopped at one instant, for tests."""

    def __init__(self, instant: datetime) -> None:
        """Stop the clock at ``instant``, which must be timezone-aware."""
        if instant.utcoffset() is None:
            raise ValueError("FixedClock needs a timezone-aware datetime")
        self._instant = instant.astimezone(UTC)

    def now(self) -> datetime:
        """Return the fixed instant in UTC."""
        return self._instant


def today_ist(clock: Clock) -> date:
    """Return today's date in India."""
    return clock.now().astimezone(IST).date()


def ist_day_start_utc(day: date) -> datetime:
    """Return the instant ``day`` starts in India (00:00 IST), in UTC."""
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(UTC)
