"""Finds a quote inside the stored text, letter for letter (PRD 7.6, Appendix C).

Only spaces, quote marks, dashes and forms of one character count as equal. Case, digits and words
never do. The result is a place in the stored text, because that is what the page shows (ANS-12).
"""

import unicodedata
from typing import NamedTuple

FEWEST_WORDS = 2
"""One word alone proves nothing."""

_SAME = {
    "\N{LEFT SINGLE QUOTATION MARK}": "'",
    "\N{RIGHT SINGLE QUOTATION MARK}": "'",
    "\N{LEFT DOUBLE QUOTATION MARK}": '"',
    "\N{RIGHT DOUBLE QUOTATION MARK}": '"',
    "\N{MINUS SIGN}": "-",
}


class Span(NamedTuple):
    """A part of a stored text."""

    start: int
    end: int

    def of(self, text: str) -> str:
        """Return the stored words."""
        return text[self.start : self.end]


class _Letter(NamedTuple):
    letter: str
    place: int


def find(quote: str, text: str) -> Span | None:
    """Return the first place where the stored text has the quote, as whole words."""
    if len(quote.split()) < FEWEST_WORDS:
        return None
    wanted, kept = "".join(one.letter for one in _fold(quote)), _fold(text)
    folded = "".join(one.letter for one in kept)
    start = folded.find(wanted) if wanted else -1
    while start >= 0:
        end = start + len(wanted)
        if not _cuts(folded, start) and not _cuts(folded, end):
            return Span(kept[start].place, kept[end - 1].place + 1)
        start = folded.find(wanted, start + 1)
    return None


def _fold(text: str) -> list[_Letter]:
    letters: list[_Letter] = []
    space: int | None = None
    for place, character in enumerate(text):
        for letter in _forms(character):
            if letter.isspace():
                space = place
                continue
            if space is not None and letters and _needs_space(letters[-1].letter, letter):
                letters.append(_Letter(" ", space))
            space = None
            letters.append(_Letter(letter, place))
    return letters


def _forms(character: str) -> str:
    category = unicodedata.category(character)
    if category == "Cf":  # invisible
        return ""
    if category == "Pd":
        return "-"
    if category == "No":  # a raised 2 isn't the digit 2
        return character
    return _SAME.get(character, unicodedata.normalize("NFKC", character))


def _needs_space(before: str, after: str) -> bool:
    """Between two words a space matters. Beside a sign it doesn't, except in "1. 5"."""
    return (
        (before.isalnum() and after.isalnum())
        or (before in ".," and after.isdigit())
        or (before.isdigit() and after in ".,")
    )


def _cuts(text: str, at: int) -> bool:
    """Say whether a place is inside a word or a number."""
    if not 0 < at < len(text):
        return False
    before, after = text[at - 1], text[at]
    if before.isalnum() and after.isalnum():
        return True
    number_before = before in ".," and at > 1 and text[at - 2].isdigit() and after.isdigit()
    number_after = (
        after in ".," and before.isdigit() and at + 1 < len(text) and text[at + 1].isdigit()
    )
    return number_before or number_after
