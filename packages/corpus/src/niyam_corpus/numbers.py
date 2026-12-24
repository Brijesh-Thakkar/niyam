"""Reads the numbers that RBI prints in front of a paragraph or an item: 62A. (1) (via) (b) a.

"(i)" can be the Roman one or the letter after "(h)", so a number alone doesn't always say what it
is. ``niyam_corpus.parse`` decides that from the numbers around it.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Self

_PARAGRAPH = re.compile(r"\[?(\d{1,3})([A-Z]{0,2})\.(?=\s|\[|$)")
_ITEM = re.compile(r"\[?(?:\((\d{1,3}[A-Z]?|[a-z]{1,7})\)|([a-z]{1,5})\.(?=\s))")
_ROMAN = re.compile(r"(?=.)(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})")
_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


class Style(StrEnum):
    """How a list counts. "a." and "(a)" are different lists."""

    DIGIT = "(1)"
    ROMAN = "(i)"
    LETTER = "(a)"
    ROMAN_DOT = "i."
    LETTER_DOT = "a."


@dataclass(frozen=True)
class Number:
    """One way to read a printed number. "(via)" is 6 with the suffix "a"."""

    style: Style
    value: int
    suffix: str = ""

    @property
    def is_first(self) -> bool:
        """Say whether a list can start with it."""
        return self.value == 1 and not self.suffix

    def follows(self, other: Self) -> bool:
        """Say whether it comes straight after ``other`` in one list."""
        return self.style == other.style and comes_after(
            (self.value, self.suffix), (other.value, other.suffix)
        )


@dataclass(frozen=True)
class Printed:
    """A number at the start of a text."""

    label: str
    """As in an ID: "62A" for a paragraph and "(via)" for an item."""
    end: int
    """Where it ends in the text."""
    readings: tuple[Number, ...]
    """What it can mean. A paragraph has none."""


def comes_after(this: tuple[int, str], last: tuple[int, str]) -> bool:
    """Compare a value and suffix with the one before: 62, 62A, 62B, 63."""
    if this[0] == last[0] + 1:
        return not this[1]
    expected = chr(ord(last[1]) + 1) if last[1] else "a"
    return this[0] == last[0] and this[1].lower() == expected.lower()


def paragraph_number(text: str) -> Printed | None:
    """Read a number such as "42." or "[62A." at the start."""
    found = _PARAGRAPH.match(text)
    return Printed(f"{found[1]}{found[2]}", found.end(), ()) if found else None


def split_paragraph_label(label: str) -> tuple[int, str]:
    """Split "62A" into 62 and "A"."""
    digits = label.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    return int(digits), label[len(digits) :]


def item_number(text: str, start: int = 0) -> Printed | None:
    """Read a number such as "(1A)", "(iv)" or "b." at ``start``."""
    found = _ITEM.match(text, start)
    if not found:
        return None
    has_brackets = found[1] is not None
    readings = _readings(found[1] or found[2], has_brackets=has_brackets)
    return Printed(f"({found[1] or found[2]})", found.end(), readings) if readings else None


def _readings(printed: str, *, has_brackets: bool) -> tuple[Number, ...]:
    if printed[0].isdigit():
        digits = printed.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        return (Number(Style.DIGIT, int(digits), printed[len(digits) :]),)
    found = []
    roman = _roman(printed)
    if roman:
        found.append(Number(Style.ROMAN if has_brackets else Style.ROMAN_DOT, *roman))
    is_letter = len(printed) == 1 or (len(set(printed)) == 1 and len(printed) == 2 and not roman)
    if is_letter:
        value = ord(printed[0]) - ord("a") + 1 + 26 * (len(printed) - 1)
        found.append(Number(Style.LETTER if has_brackets else Style.LETTER_DOT, value))
    return tuple(found)


def _roman(printed: str) -> tuple[int, str] | None:
    """Read "via" as 6 and "a"."""
    for numeral, suffix in ((printed, ""), (printed[:-1], printed[-1])):
        if _ROMAN.fullmatch(numeral) and not (suffix and suffix not in "abcdefgh"):
            values = [_ROMAN_VALUES[character] for character in numeral]
            pairs = zip(values, [*values[1:], 0], strict=True)
            return sum(-value if value < after else value for value, after in pairs), suffix
    return None
