"""Checks a question before any model sees it (ANS-01, ANS-02, PRD 7.2).

A ``Stop`` never holds a word of the question, so nothing can store or log one by mistake.
"""

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from niyam_core.entities import Entity
from niyam_retrieval.tokens import QUESTION_LIMIT, at_most_tokens

MOST_CHARACTERS = 500


class Problem(StrEnum):
    """Why a question goes no further."""

    EMPTY = "empty"
    TOO_LONG = "too_long"
    TOO_MANY_WORDS = "too_many_words"
    PERSONAL_DATA = "personal_data"
    OTHER_ENTITY = "other_entity"


@dataclass(frozen=True)
class Stop:
    """What is wrong with a question, in our own words only."""

    problem: Problem
    message: str
    named: tuple[Entity, ...] = ()
    """The other types of institution that the question names, among those that we hold."""


_SEPARATED = r"(?:[\s.\-/]{0,3}\d)"
_EDGE = r"(?<![\d,.])"
_AN_AMOUNT = re.compile(
    r"(?:₹|\brs\.?|\binr|\brupees)\s*\d+(?:[.,]\d+)*"
    r"|\b\d+(?:[.,]\d+)*\s*(?:rupees|lakhs?|crores?)\b",
    re.IGNORECASE,
)
_A_DATE = re.compile(
    r"(?<![\d./-])(?:(?:0?[1-9]|[12]\d|3[01])([./-])(?:0?[1-9]|1[0-2])\1(?:19|20)\d\d"
    r"|(?:19|20)\d\d-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))(?![\d./-]*\d)"
)
_PERSONAL = {
    "an email address": re.compile(r"[\w.+-]+\s?@\s?[\w-]+(?:\.[\w-]+)*"),
    # In small letters and with spaces, only after the word PAN: "since 2025 a bank" is no PAN.
    "a PAN": re.compile(
        r"\b(?:[A-Z]{5}[\s-]?\d{4}[\s-]?[A-Z]|(?i:[a-z]{5}\d{4}[a-z]))\b"
        r"|(?i:\bpan\b\W*(?:\w+\W+){0,2}[a-z]{5}[\s-]?\d{4}[\s-]?[a-z]\b)"
    ),
    "a phone number": re.compile(
        rf"(?:\+|\b00)\d{_SEPARATED}{{7,14}}|{_EDGE}0?[6-9]{_SEPARATED}{{9}}(?!\d)"
    ),
    "an Aadhaar, card or account number": re.compile(
        rf"{_EDGE}\d{_SEPARATED}{{8,}}"
        r"|\b(?:account|a/c|acct|card|aadhaar|aadhar|customer|cif)\s*(?:number|no\b\.?|num\b|id\b|#)"
        r"\W*(?:is\s+)?\w{0,4}\d{4,}",
        re.IGNORECASE,
    ),
}

_BANK = r"[\s-]+banks?\b"
_COOPERATIVE = r"co[\s-]?operative"
_NAMES = {
    Entity.COMMERCIAL_BANK: re.compile(rf"\bcommercial{_BANK}"),
    Entity.SMALL_FINANCE_BANK: re.compile(rf"\bsmall[\s-]+finance{_BANK}|\bsfbs?\b"),
    Entity.URBAN_COOPERATIVE_BANK: re.compile(
        rf"(?<!rural )(?<!state )(?<!central )\b{_COOPERATIVE}{_BANK}|\bucbs?\b"
    ),
    Entity.NBFC: re.compile(
        r"\bnbfcs?\b|\bnon[\s-]*bank(?:ing)?[\s-]+(?:financial|finance)[\s-]+compan(?:y|ies)\b"
    ),
}
_NOT_HELD = re.compile(
    rf"\bpayments?{_BANK}|\bregional[\s-]+rural{_BANK}|\brrbs?\b|\blocal[\s-]+area{_BANK}"
    rf"|\b(?:rural|state|central) {_COOPERATIVE}{_BANK}"
    r"|\bhousing[\s-]+finance[\s-]+compan(?:y|ies)\b|\basset[\s-]+reconstruction[\s-]+compan"
    r"|\bcredit[\s-]+information[\s-]+compan|\ball[\s-]+india[\s-]+financial[\s-]+institution"
)


def check_question(question: str, entity: Entity, *, is_confirmed: bool = False) -> Stop | None:
    """Return why the question must stop, or None.

    ``is_confirmed`` says that the visitor was asked which type of institution they mean, and chose
    ``entity``.
    """
    if not question.strip():
        return Stop(Problem.EMPTY, "Write a question first.")
    if len(question) > MOST_CHARACTERS:
        return Stop(Problem.TOO_LONG, f"A question can have at most {MOST_CHARACTERS} characters.")
    if kinds := personal_data(question):
        return Stop(
            Problem.PERSONAL_DATA,
            f"This looks like {' and '.join(kinds)}. Ask again without it. Nothing was stored.",
        )
    if at_most_tokens(question) > QUESTION_LIMIT:
        return Stop(
            Problem.TOO_MANY_WORDS, "The search can't read all of this. Ask it in fewer words."
        )
    if is_confirmed:
        return None
    lower = _readable(question).casefold()
    named = tuple(one for one, name in _NAMES.items() if one is not entity and name.search(lower))
    if named or _NOT_HELD.search(lower):
        return Stop(
            Problem.OTHER_ENTITY,
            "The question names another type of institution than the one you chose."
            " Which one do you mean?",
            named,
        )
    return None


def personal_data(text: str) -> list[str]:
    """Name the kinds of personal data in a text. When in doubt, it is personal data."""
    without = _A_DATE.sub(" date ", _AN_AMOUNT.sub(" amount ", _readable(text)))
    return [kind for kind, pattern in _PERSONAL.items() if pattern.search(without)]


def _readable(text: str) -> str:
    """Undo wide digits, other scripts and invisible characters, which could hide a number."""
    kept = []
    for character in unicodedata.normalize("NFKC", text):
        category = unicodedata.category(character)
        if category == "Cf":
            continue
        if category == "Nd":
            kept.append(str(unicodedata.digit(character)))
        else:
            kept.append("-" if category == "Pd" else character)
    return "".join(kept)
