"""Compares the numbers, dates, amounts and time limits of a claim with those of its quotes.

"Two years" and "24 months" are equal, and "quarterly" is "every three months". "30 days" and "a
month" are different, and so are "at least" and "at most" (PRD Appendix C).
"""

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date

from niyam_answers.rule_text import without_labels
from niyam_core.values import (
    Bound,
    Found,
    amounts,
    bound_before,
    dates,
    durations,
    is_equal,
    numbers,
    percents,
    plain,
)

type Reader = Callable[[str], Iterator[Found]]


@dataclass(frozen=True)
class Stated:
    """One value in a text."""

    kind: str
    value: tuple[object, ...]
    bound: Bound | None
    words: str


_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
_MONTH = rf"(?P<month>{'|'.join(_MONTHS)}|{'|'.join(one[:3] for one in _MONTHS)}|sept)\.?"
_PARTIAL_DATES = (
    re.compile(rf"\b{_MONTH},?\s+(?P<year>(?:19|20)\d\d)\b"),
    re.compile(rf"\b(?P<day>[0-3]?\d)(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b"),
    re.compile(
        rf"\b{_MONTH}\s+(?P<day>[0-3]?\d)(?:st|nd|rd|th)?\b"
        r"(?!\s*(?:working|calendar|business|day|week|month|year|hour|per|%))"
    ),
)
_UNITS = {
    "hour": ("minute", 60),
    "day": ("day", 1),
    "week": ("day", 7),
    "fortnight": ("day", 14),
    "month": ("month", 1),
    "quarter": ("month", 3),
    "year": ("month", 12),
}
_PERIOD = re.compile(
    rf"\b(?:an?|every|each|per)\s+(?P<working>working\s+|business\s+)?(?P<unit>{'|'.join(_UNITS)})\b"
)
_ADVERBS = {
    "hourly": ("minute", 60),
    "daily": ("day", 1),
    "weekly": ("day", 7),
    "fortnightly": ("day", 14),
    "monthly": ("month", 1),
    "quarterly": ("month", 3),
    "half-yearly": ("month", 6),
    "half yearly": ("month", 6),
    "yearly": ("month", 12),
    "annually": ("month", 12),
    "annual": ("month", 12),
}
_ADVERB = re.compile(rf"\b(?:{'|'.join(_ADVERBS)})\b")
_AT_ONCE = re.compile(
    r"\b(?P<now>immediately|forthwith|at once|instantly|straight ?away|right away"
    r"|without (?:any )?delay)\b|\bpromptly\b"
)
_ONE_AS_A_WORD = re.compile(
    r"(?<!least )(?<!most )(?<!than )(?<!only )(?<!exactly )\bone\b"
    r"(?![\s-]+(?:hundred|thousand|lakh|crore|per|minute|hour|day|week|month|year|working|calendar"
    r"|business|quarter|fortnight)|-)",
    re.IGNORECASE,
)
_MORE = re.compile(r"\b(?:longer|greater|higher|larger) than\b")
_LESS = re.compile(r"\b(?:shorter|lower|smaller) than\b")
# "A minimum period of eight years" is "a minimum of eight years".
_PERIOD_OF = re.compile(
    r"\b(?P<side>minimum|maximum|(?:less|more|later) than|within|exceed(?:ing)?|at least|at most)"
    r" (?:an? )?(?:notice )?(?:period|term|duration) of\b"
)
_AFTER = re.compile(
    r"^\s*(?:[a-z]+\s+)?(?:(?:or|and) (?P<least>more|above|longer|later)"
    r"|(?:or|and) (?P<most>less|fewer|below|under|shorter|earlier)"
    r"|at (?:the )?(?P<side>least|most))\b"
)


def read_values(text: str, before: str = "") -> list[Stated]:
    """Read every value of a text. ``before`` holds the words of the rule just before a quote."""
    return _read(text, before, _READERS)


def _read(text: str, before: str, readers: Iterable[tuple[str, Reader]]) -> list[Stated]:
    start = len(_ready(before)) + 1 if before.strip() else 0
    whole = _ready(f"{before} {text}" if start else text)
    found: list[Stated] = []
    left = whole
    for kind, reader in readers:
        for one in list(reader(left)):
            if one.end > start:
                words = whole[one.start : one.end].strip()
                found.append(Stated(kind, one.value, _bound(whole, one, kind), words))
            left = left[: one.start] + "#" * (one.end - one.start) + left[one.end :]
    return found


def values_not_in(claim: str, quotes: Sequence[tuple[str, str]]) -> list[str]:
    """Return the words of each value of the claim that no quote has.

    Each quote comes with the words just before it in its sentence.
    """
    known = []
    for text, before in quotes:
        bare = without_labels(text)
        known += read_values(bare, before)
        # "Under 14" is in "under 14 years" too.
        known += _read(bare, before, (("number", numbers),))
    return [said.words for said in read_values(claim) if not _is_known(said, known)]


def _is_known(said: Stated, known: Sequence[Stated]) -> bool:
    same = [
        one
        for one in known
        if (one.kind == said.kind and is_equal(said.value, one.value))
        or (said.kind == "number" and one.kind == "amount" and said.value[0] == one.value[1])
        or (said.kind == "amount" and one.kind == "number" and said.value == (None, *one.value))
        or (said.kind == "part of a date" and one.kind == "date" and _has_part(one, said))
    ]
    return any(None in (said.bound, one.bound) or said.bound is one.bound for one in same)


def _has_part(whole: Stated, part: Stated) -> bool:
    day = whole.value[0]
    assert isinstance(day, date)  # noqa: S101 - for the type checker
    return part.value in {(day.year, day.month, None), (None, day.month, day.day)}


def _ready(text: str) -> str:
    text = plain(_ONE_AS_A_WORD.sub("a single", text))
    text = _LESS.sub("less than", _MORE.sub("more than", text))
    text = _PERIOD_OF.sub(r"\g<side>", text)
    # "Once" alone is no number, and "at once" is a time limit.
    return re.sub(r"\btwice\b", "2 times", re.sub(r"\bthrice\b", "3 times", text))


def _bound(text: str, found: Found, kind: str) -> Bound | None:
    after = _AFTER.match(text[found.end :])
    if after:
        is_least = after["least"] or after["side"] == "least"
        return Bound.AT_LEAST if is_least else Bound.AT_MOST
    before = text[: found.start]
    if bound := bound_before(before):
        return bound
    if kind == "time limit" and re.search(r"\bafter\s*$", before):
        return Bound.AT_LEAST
    if "date" in kind and re.search(r"\b(?:by|before|until|till)\s*$", before):
        return Bound.AT_MOST
    return None


def _partial_dates(text: str) -> Iterator[Found]:
    for pattern in _PARTIAL_DATES:
        for found in pattern.finditer(text):
            parts = found.groupdict()
            month = next(
                at for at, name in enumerate(_MONTHS, 1) if name.startswith(parts["month"][:3])
            )
            year, day = parts.get("year"), parts.get("day")
            value = (int(year) if year else None, month, int(day) if day else None)
            yield Found(value, found.start(), found.end())


def _periods(text: str) -> Iterator[Found]:
    for found in _PERIOD.finditer(text):
        unit, count = _UNITS[found["unit"]]
        name = f"working {unit}" if found["working"] else unit
        yield Found((name, float(count)), found.start(), found.end())
    for found in _ADVERB.finditer(text):
        unit, count = _ADVERBS[found[0]]
        yield Found((unit, float(count)), found.start(), found.end())


def _at_once(text: str) -> Iterator[Found]:
    for found in _AT_ONCE.finditer(text):
        if re.search(r"\d \w+ $", text[: found.start()]):
            continue  # "twelve books at once" means together
        yield Found(("at once" if found["now"] else "promptly",), found.start(), found.end())


_READERS: tuple[tuple[str, Reader], ...] = (
    ("date", dates),
    ("part of a date", _partial_dates),
    ("time limit", durations),
    ("time limit", _periods),
    ("time limit", _at_once),
    ("percentage", percents),
    ("amount", amounts),
    ("number", numbers),
)
"""What one reader has read, the next ones don't see."""
