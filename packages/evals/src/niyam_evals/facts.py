"""Finds facts in an answer, with code only (PRD 10.2, Appendix C).

"Two years", "2 years" and "24 months" are one duration. "30 days", "one month" and "30 working
days" are three. An answer that says "at least" where the rule says "at most" doesn't have the
fact, and neither does one that denies it.
"""

import re
from collections.abc import Callable, Iterator
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


class Kind(StrEnum):
    """How a fact is compared."""

    DURATION = "duration"
    AMOUNT = "amount"
    PERCENT = "percent"
    NUMBER = "number"
    DATE = "date"
    PHRASE = "phrase"
    """A duty or a condition, as a list of accepted wordings."""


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
            elif len({found.value for found in _READERS[self.kind](plain(wording))}) != 1:
                raise ValueError(f"not one {self.kind.value}: {wording}")
        return self

    def is_in(self, text: str) -> bool:
        """Say whether the text states this fact."""
        if self.kind is Kind.PHRASE:
            return any(_has_phrase(wording, text) for wording in self.accepted)
        read, words = _READERS[self.kind], plain(text)
        wanted = [found.value for wording in self.accepted for found in read(plain(wording))]
        return any(
            is_equal(found.value, one) and self._allows(words[: found.start])
            for found in read(words)
            for one in wanted
        )

    def _allows(self, before: str) -> bool:
        said = bound_before(before)
        return self.bound is None or said is None or said is self.bound


_READERS: dict[Kind, Callable[[str], Iterator[Found]]] = {
    Kind.DURATION: durations,
    Kind.AMOUNT: amounts,
    Kind.PERCENT: percents,
    Kind.NUMBER: numbers,
    Kind.DATE: dates,
}


# Phrases

_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?|[.,;:!?()]")
_DENIALS = frozenset({"not", "no", "never", "without", "cannot", "neither", "nor"})
_REACH = 6
"""How many words before a phrase can deny it, inside one part of a sentence."""


def _words(text: str) -> list[str]:
    return [word for word in _WORD.findall(plain(text)) if word[0].isalnum()]


def _has_phrase(phrase: str, text: str) -> bool:
    wanted = _words(phrase)
    words: list[str] = []
    parts: list[int] = []  # in which part of a sentence each word is
    part = 0
    for word in _WORD.findall(plain(text)):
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
