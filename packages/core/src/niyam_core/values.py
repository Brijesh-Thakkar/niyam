"""Reads numbers, dates, amounts and time limits in a text, with code only (PRD Appendix C).

"Two years", "2 years" and "24 months" are one duration. "30 days", "one month" and "30 working
days" are three. The scoring code and the verifier both read values here.
"""

import re
import unicodedata
from collections.abc import Iterator
from datetime import date
from enum import StrEnum
from typing import NamedTuple


class Bound(StrEnum):
    """Which side of the value the rule allows."""

    AT_LEAST = "at least"
    AT_MOST = "at most"


class Found(NamedTuple):
    """A value, and where it is in the text."""

    value: tuple[object, ...]
    start: int
    end: int


# Numbers in words

_ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_BELOW_100 = rf"(?:(?:{'|'.join(_TENS)})(?:[- ](?:{'|'.join(_ONES[1:10])}))?|(?:{'|'.join(_ONES)}))"
_IN_WORDS = re.compile(
    rf"\b(?:(?P<hundreds>{'|'.join(_ONES[1:10])}) hundred(?:(?: and)? (?P<rest>{_BELOW_100}))?"
    rf"|(?P<below>{_BELOW_100}))\b"
)


def _in_digits(found: re.Match[str]) -> str:
    hundreds = 100 * _ONES.index(found["hundreds"]) if found["hundreds"] else 0
    words = re.split("[- ]", found["rest"] or found["below"] or "zero")
    return str(
        hundreds
        + sum(
            10 * (_TENS.index(word) + 2) if word in _TENS else _ONES.index(word) for word in words
        )
    )


def plain(text: str) -> str:
    """One spelling for case, dashes, quotes, spaces and numbers. No digit is ever removed."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join("-" if unicodedata.category(c) == "Pd" else c for c in text)
    text = text.replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    return _IN_WORDS.sub(_in_digits, " ".join(text.split()))


# Values

_NUMBER = r"(?<![\d.,])\d(?:[\d,]*\d)?(?:\.\d+)?(?!\d)"
_DURATION = re.compile(
    rf"(?P<number>{_NUMBER})\)?[\s-]*(?:(?P<kind>working|business|calendar)"
    r"(?:\s*/\s*(?:working|business))?[\s-]+)?(?P<unit>minute|hour|day|week|month|year)s?\b"
)
_UNITS = {
    "minute": ("minute", 1),
    "hour": ("minute", 60),
    "day": ("day", 1),
    "week": ("day", 7),
    "month": ("month", 1),
    "year": ("month", 12),
}
_CURRENCY = r"₹|\brs\b\.?|\binr\b|\brupees?\b|\busd\b|us\$|\$|\bdollars?\b"
_AMOUNT = re.compile(
    rf"(?:(?P<before>{_CURRENCY})\s*)?(?P<number>{_NUMBER})"
    rf"(?:\s*(?P<times>thousand|lakhs?|lacs?|crores?|million)\b)?(?:\s*(?P<after>{_CURRENCY}))?"
)
_TIMES = {"thousand": 10**3, "lakh": 10**5, "lac": 10**5, "crore": 10**7, "million": 10**6}
_PERCENT = re.compile(rf"(?P<number>{_NUMBER})\s*(?:%|per\s?cent\b)")
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH = rf"(?P<month>{'|'.join(_MONTHS)})[a-z]*\.?"
_DATES = (
    re.compile(rf"\b{_MONTH}\s*(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>\d{{4}})\b"),
    re.compile(rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?(?: of)?\s+{_MONTH},?\s+(?P<year>\d{{4}})\b"),
    re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})\b"),
)


def _value(number: str) -> float:
    return float(number.replace(",", ""))


def durations(text: str) -> Iterator[Found]:
    """Read time limits, such as "30 working days"."""
    for found in _DURATION.finditer(text):
        unit, times = _UNITS[found["unit"]]
        if found["kind"] in {"working", "business"}:
            unit = f"working {unit}"
        yield Found((unit, _value(found["number"]) * times), found.start(), found.end())


def amounts(text: str) -> Iterator[Found]:
    """Read amounts of money, and numbers written like them."""
    for found in _AMOUNT.finditer(text):
        sign = found["before"] or found["after"]
        if not (sign or found["times"] or "," in found["number"]):
            continue  # a year or the number of a paragraph
        currency = None
        if sign:
            currency = "USD" if re.search(r"usd|\$|dollar", sign) else "INR"
        times = _TIMES[found["times"].rstrip("s")] if found["times"] else 1
        yield Found((currency, _value(found["number"]) * times), found.start(), found.end())


def percents(text: str) -> Iterator[Found]:
    """Read percentages."""
    for found in _PERCENT.finditer(text):
        yield Found((_value(found["number"]),), found.start(), found.end())


def numbers(text: str) -> Iterator[Found]:
    """Read every number."""
    for found in re.finditer(_NUMBER, text):
        yield Found((_value(found[0]),), found.start(), found.end())


def dates(text: str) -> Iterator[Found]:
    """Read whole dates."""
    for pattern in _DATES:
        for found in pattern.finditer(text):
            name = found["month"]
            month = int(name) if name.isdigit() else _MONTHS.index(name) + 1
            try:
                yield Found(
                    (date(int(found["year"]), month, int(found["day"])),),
                    found.start(),
                    found.end(),
                )
            except ValueError:
                continue


def is_equal(said: tuple[object, ...], wanted: tuple[object, ...]) -> bool:
    """Compare two values of one kind."""
    if len(said) == 2 and None in {said[0], wanted[0]}:  # an amount without a currency
        return said[1] == wanted[1]
    return said == wanted


# "At least" and "at most"

_NOT = r"(?:\bnot|\bno|\bnever|\bcannot|n't) (?:be )?"
_AT_MOST = re.compile(
    rf"(?:at most|{_NOT}(?:more than|later than|older than|exceed(?:ing)?|over|above|beyond)"
    r"|less than|under|below|up ?to|within|maximum(?: of)?|max)[\s:]*$"
)
_AT_LEAST = re.compile(
    rf"(?:at least|{_NOT}(?:less than|earlier than|fewer than|under|below)"
    r"|more than|later than|older than|over|above|exceeds?|exceeding|beyond|minimum(?: of)?|min)"
    r"[\s:]*$"
)


def bound_before(before: str) -> Bound | None:
    """Read the words straight before a value. "Not less than" ends with "less than"."""
    most, least = _AT_MOST.search(before), _AT_LEAST.search(before)
    if most and least:
        return Bound.AT_MOST if most.start() < least.start() else Bound.AT_LEAST
    return Bound.AT_MOST if most else Bound.AT_LEAST if least else None
