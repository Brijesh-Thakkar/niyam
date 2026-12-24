"""When a paragraph applies in law, and what its status is on a chosen day (COR-20 to COR-23).

Status is never stored. It is worked out from the dates each time, so a rule that starts later
starts by itself.
"""

import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from niyam_core.clock import Clock, today_ist

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
PRINTED_DATE = rf"(?:{'|'.join(_MONTHS)})\s+\d{{1,2}},\s*\d{{4}}"
"""A date as RBI prints it, such as "April 1, 2027". A pattern without groups."""


class BasisKind(StrEnum):
    """How we know a date. The builder reads these words in the review."""

    STATED = "date stated in the commencement paragraph"
    ISSUE = "date of issue"
    IMMEDIATE = "date of issue, start is immediate"
    PUBLICATION = "date of issue, start is on publication"
    NOT_ANNOUNCED = "start not announced"
    CHANGE = "date of a change, older text not held"
    NEW_TEXT = "replaced by a newer text"
    REPLACEMENT = "repealed by the Direction that replaces it"


_OF_AN_END = frozenset({BasisKind.NEW_TEXT, BasisKind.REPLACEMENT})


@dataclass(frozen=True)
class Source:
    """Where a date came from (COR-21)."""

    document: str
    """The name of the page, such as cb-kyc-2025."""
    place: str
    """A paragraph ID, a footnote, or the top of the page."""
    words: str
    """The exact words."""


@dataclass(frozen=True)
class Basis:
    """How we know one date."""

    kind: BasisKind
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class Dates:
    """When one text of a paragraph applies in law. The last day is the one before ``valid_to``."""

    valid_from: date | None = None
    """None if we don't know."""
    from_basis: Basis | None = None
    """Without a date, only "start not announced" is possible."""
    valid_to: date | None = None
    """None if nothing ends it."""
    to_basis: Basis | None = None

    def __post_init__(self) -> None:
        """Refuse dates that can't be true, or that come from nowhere."""
        if self.valid_from is None:
            if self.from_basis and self.from_basis.kind is not BasisKind.NOT_ANNOUNCED:
                raise ValueError("a basis without a start")
        elif self.from_basis is None or self.from_basis.kind in {
            BasisKind.NOT_ANNOUNCED,
            *_OF_AN_END,
        }:
            raise ValueError("a start without a basis")
        if (self.valid_to is None) != (self.to_basis is None):
            raise ValueError("an end without a basis, or the other way round")
        if self.to_basis and self.to_basis.kind not in _OF_AN_END:
            raise ValueError("a basis that can't end a paragraph")
        if self.valid_from and self.valid_to and self.valid_from >= self.valid_to:
            raise ValueError("the start isn't before the end")


class Status(StrEnum):
    """What a paragraph is on one day (PRD 6.3)."""

    IN_FORCE = "in_force"
    FUTURE = "future"
    FUTURE_UNDATED = "future_undated"
    SUPERSEDED = "superseded"
    REPEALED = "repealed"
    UNKNOWN = "unknown"


def status(dates: Dates, day: date) -> Status:
    """Work out the status on a day in India."""
    if dates.valid_to and dates.to_basis and day >= dates.valid_to:
        is_newer_text = dates.to_basis.kind is BasisKind.NEW_TEXT
        return Status.SUPERSEDED if is_newer_text else Status.REPEALED
    if dates.valid_from is None or dates.from_basis is None:
        return Status.FUTURE_UNDATED if dates.from_basis else Status.UNKNOWN
    if day >= dates.valid_from:
        return Status.IN_FORCE
    # Before a change there was another text, or none. We hold neither, so we can't say.
    return Status.UNKNOWN if dates.from_basis.kind is BasisKind.CHANGE else Status.FUTURE


def status_now(dates: Dates, clock: Clock) -> Status:
    """Work out the status at this moment. A legal day starts at 00:00 in India."""
    return status(dates, today_ist(clock))


def read_date(printed: str) -> date | None:
    """Read a date such as "April 1, 2027". Return None for anything else, such as June 31."""
    if not re.fullmatch(PRINTED_DATE, printed):
        return None
    month, day, year = printed.replace(",", " ").split()
    try:
        return date(int(year), _MONTHS.index(month) + 1, int(day))
    except ValueError:
        return None
