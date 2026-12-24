"""Finds facts in an answer, with code only (PRD 10.2, Appendix C).

"Two years", "2 years" and "24 months" are one duration. "30 days", "one month" and "30 working
days" are three. An answer that says "at least" where the rule says "at most" doesn't have the
fact, and neither does one that denies it.
"""

import re
import unicodedata
from collections.abc import Callable, Iterator
from datetime import date
from enum import StrEnum
from typing import NamedTuple, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Kind(StrEnum):
    """How a fact is compared."""

    DURATION = "duration"
    AMOUNT = "amount"
    PERCENT = "percent"
    NUMBER = "number"
    DATE = "date"
    PHRASE = "phrase"
    """A duty or a condition, as a list of accepted wordings."""


class Bound(StrEnum):
    """Which side of the value the rule allows."""

    AT_LEAST = "at least"
    AT_MOST = "at most"


class Fact(BaseModel):
    """One thing that an answer has to say, or must not say."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Kind
    accepted: tuple[str, ...] = Field(min_length=1)
    bound: Bound | None = None
    why: str = ""
    """For a forbidden fact: where the wrong value comes from."""

    @model_validator(mode="after")
    def _can_be_read(self) -> Self:
        for wording in self.accepted:
            if self.kind is Kind.PHRASE:
                if not _words(wording) or self.bound:
                    raise ValueError("a phrase needs words, and has no bound")
            elif len({found.value for found in _READERS[self.kind](_plain(wording))}) != 1:
                raise ValueError(f"not one {self.kind.value}: {wording}")
        return self

    def is_in(self, text: str) -> bool:
        """Say whether the text states this fact."""
        if self.kind is Kind.PHRASE:
            return any(_has_phrase(wording, text) for wording in self.accepted)
        read, plain = _READERS[self.kind], _plain(text)
        wanted = [found.value for wording in self.accepted for found in read(_plain(wording))]
        return any(
            _is_equal(found.value, one) and self._allows(plain[: found.start])
            for found in read(plain)
            for one in wanted
        )

    def _allows(self, before: str) -> bool:
        said = _bound(before)
        return self.bound is None or said is None or said is self.bound


class _Found(NamedTuple):
    value: tuple[object, ...]
    start: int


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
_IN_WORDS = re.compile(
    rf"\b(?:(?P<tens>{'|'.join(_TENS)})(?:[- ](?P<unit>{'|'.join(_ONES[1:10])}))?"
    rf"|(?P<ones>{'|'.join(_ONES)}))\b"
)


def _in_digits(found: re.Match[str]) -> str:
    if found["ones"]:
        return str(_ONES.index(found["ones"]))
    unit = _ONES.index(found["unit"]) if found["unit"] else 0
    return str((_TENS.index(found["tens"]) + 2) * 10 + unit)


def _plain(text: str) -> str:
    """One spelling for case, dashes, quotes, spaces and numbers. No digit is ever removed."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join("-" if unicodedata.category(c) == "Pd" else c for c in text)
    text = text.replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    return _IN_WORDS.sub(_in_digits, " ".join(text.split()))


# Values

_NUMBER = r"(?<![\d.,])\d[\d,]*(?:\.\d+)?(?![\d])"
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


def _durations(text: str) -> Iterator[_Found]:
    for found in _DURATION.finditer(text):
        unit, times = _UNITS[found["unit"]]
        if found["kind"] in {"working", "business"}:
            unit = f"working {unit}"
        yield _Found((unit, _value(found["number"]) * times), found.start())


def _amounts(text: str) -> Iterator[_Found]:
    for found in _AMOUNT.finditer(text):
        sign = found["before"] or found["after"]
        if not (sign or found["times"] or "," in found["number"]):
            continue  # a year or the number of a paragraph
        currency = None
        if sign:
            currency = "USD" if re.search(r"usd|\$|dollar", sign) else "INR"
        times = _TIMES[found["times"].rstrip("s")] if found["times"] else 1
        yield _Found((currency, _value(found["number"]) * times), found.start())


def _percents(text: str) -> Iterator[_Found]:
    for found in _PERCENT.finditer(text):
        yield _Found((_value(found["number"]),), found.start())


def _numbers(text: str) -> Iterator[_Found]:
    for found in re.finditer(_NUMBER, text):
        yield _Found((_value(found[0]),), found.start())


def _dates(text: str) -> Iterator[_Found]:
    for pattern in _DATES:
        for found in pattern.finditer(text):
            name = found["month"]
            month = int(name) if name.isdigit() else _MONTHS.index(name) + 1
            try:
                yield _Found((date(int(found["year"]), month, int(found["day"])),), found.start())
            except ValueError:
                continue


_READERS: dict[Kind, Callable[[str], Iterator[_Found]]] = {
    Kind.DURATION: _durations,
    Kind.AMOUNT: _amounts,
    Kind.PERCENT: _percents,
    Kind.NUMBER: _numbers,
    Kind.DATE: _dates,
}


def _is_equal(said: tuple[object, ...], wanted: tuple[object, ...]) -> bool:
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


def _bound(before: str) -> Bound | None:
    """Read the words straight before a value. "Not less than" ends with "less than"."""
    most, least = _AT_MOST.search(before), _AT_LEAST.search(before)
    if most and least:
        return Bound.AT_MOST if most.start() < least.start() else Bound.AT_LEAST
    return Bound.AT_MOST if most else Bound.AT_LEAST if least else None


# Phrases

_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?|[.,;:!?()]")
_DENIALS = frozenset({"not", "no", "never", "without", "cannot", "neither", "nor"})
_REACH = 6
"""How many words before a phrase can deny it, inside one part of a sentence."""


def _words(text: str) -> list[str]:
    return [word for word in _WORD.findall(_plain(text)) if word[0].isalnum()]


def _has_phrase(phrase: str, text: str) -> bool:
    wanted = _words(phrase)
    words: list[str] = []
    parts: list[int] = []  # in which part of a sentence each word is
    part = 0
    for word in _WORD.findall(_plain(text)):
        if word[0].isalnum():
            words.append(word)
            parts.append(part)
        else:
            part += 1
    for at in range(len(words) - len(wanted) + 1):
        if words[at : at + len(wanted)] == wanted:
            start = max(0, at - _REACH)
            before = [
                w for w, p in zip(words[start:at], parts[start:at], strict=True) if p == parts[at]
            ]
            if any(map(_denies, wanted)) or not _is_denied(before):
                return True
    return False


def _denies(word: str) -> bool:
    return word in _DENIALS or word.endswith("n't")


def _is_denied(before: list[str]) -> bool:
    return any(
        _denies(word) and before[at + 1 : at + 2] != ["only"] for at, word in enumerate(before)
    )
