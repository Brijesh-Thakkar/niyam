"""The current time, and dates in India.

Legal dates start at 00:00 India time, which is 18:30 UTC the day before (PRD Appendix C).
Rule status is worked out from dates when a question is asked (COR-23), so code that needs
the time takes a ``Clock``. Tests can then choose the time.
"""

from datetime import UTC, datetime
from typing import Protocol


class Clock(Protocol):
    """Something that knows the current time."""

    def now(self) -> datetime:
        """Return the current instant, always timezone-aware and in UTC."""
        ...


class SystemClock:
    """The real time. This is the only place that reads the machine's clock."""

    def now(self) -> datetime:
        """Return the current instant in UTC."""
        return datetime.now(UTC)
