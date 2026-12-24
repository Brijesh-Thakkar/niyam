"""Compares how strongly a claim and its rule bind (PRD 7.6, Appendix C).

"Shall" and "must" are equal. "May not" is a prohibition. "Need not" is neither a prohibition nor a
duty. A claim without any of these words states no strength, and passes.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from niyam_answers.plain_words import content
from niyam_answers.stated_values import read_values
from niyam_core.values import Bound, plain


class Strength(StrEnum):
    """What a sentence does to the one that it is about."""

    MUST = "must"
    MUST_NOT = "must not"
    SHOULD = "should"
    SHOULD_NOT = "should not"
    MAY = "may"
    NEED_NOT = "need not"
    LIMIT = "must not exceed"
    """ "Shall not exceed 5" and "shall be at most 5" bind in the same way."""


_BE = r"(?:is|are|be|been|was|were)"
_PATTERNS = (
    (Strength.SHOULD_NOT, r"(?:should|ought) not|shouldn't"),
    (
        Strength.NEED_NOT,
        r"need not|needn't|(?:do|does) not (?:have|need) to|(?:don't|doesn't) (?:have|need) to"
        rf"|{_BE} not (?:required|obliged|obligatory|mandatory|compulsory|necessary)"
        r"|(?:isn't|aren't) (?:required|obliged|obligatory|mandatory|compulsory|necessary)"
        rf"|no (?:[\w-]+ ){{1,5}}?{_BE} (?:required|obliged)",
    ),
    (
        Strength.MUST_NOT,
        r"(?:shall|must|may|can|could) (?:not|never)|cannot|can't|mustn't"
        rf"|{_BE} (?:not (?:permitted|allowed|entitled)|prohibited|forbidden|barred)"
        r"|(?:isn't|aren't) (?:permitted|allowed|entitled)"
        r"|(?:no|neither|none of) (?:[\w-]+ ){1,6}?(?:shall|must|may|can)",
    ),
    (
        Strength.MUST,
        rf"shall|must|{_BE} (?:required|obliged|obligated|mandated|bound) to|{_BE} required"
        r"|has to|have to|needs to|need to|mandatory|compulsory|obligatory",
    ),
    (
        Strength.SHOULD,
        rf"should|ought to|{_BE} (?:advised|expected|encouraged|recommended|desirable)",
    ),
    (
        Strength.MAY,
        r"(?<!as the case )(?<!as )may|can|could|optional"
        rf"|{_BE} (?:permitted|allowed|free|entitled|eligible) to",
    ),
)
_DUTY = re.compile("|".join(rf"\b(?P<{one.name}>{pattern})\b" for one, pattern in _PATTERNS))
_OVER = re.compile(r"\b(?:exceed|more than|over|above|beyond|longer than|later than)\b")


@dataclass(frozen=True)
class Duty:
    """One statement of strength in a text."""

    strength: Strength
    words: str
    after: frozenset[str]
    """What has to be done, or may be."""
    around: frozenset[str]
    has_ceiling: bool
    """It sets the most that something may be, other than a time."""


def read_duties(text: str) -> list[Duty]:
    """Read every statement of strength."""
    text = plain(text)
    found = list(_DUTY.finditer(text))
    duties = []
    for at, one in enumerate(found):
        start = found[at - 1].end() if at else 0
        end = found[at + 1].start() if at + 1 < len(found) else len(text)
        after = text[one.end() : end]
        strength = Strength[str(one.lastgroup)]
        has_ceiling = any(
            value.bound is Bound.AT_MOST and value.kind in ("number", "amount", "percentage")
            for value in read_values(after)
        )
        if strength is Strength.MUST_NOT and _OVER.search(after):
            strength, has_ceiling = Strength.LIMIT, True
        around = content(text[start : one.start()]) | content(one[0]) | content(after)
        duties.append(Duty(strength, one[0], content(after), around, has_ceiling))
    return duties


def wrong_duties(claim: str, rules: Sequence[str], leads: Iterable[str]) -> list[tuple[str, str]]:
    """Return each strength of the claim that its rule doesn't have, with what the rule has.

    ``rules`` are the whole sentences of the quotes. ``leads`` are the words that introduce them.
    Those count only if the sentences have no strength of their own.
    """
    known = [duty for rule in rules for duty in read_duties(rule)]
    for lead in leads:
        if known:
            break
        known = read_duties(lead)
    wrong = []
    for said in read_duties(claim):
        best = max((_likeness(said, one) for one in known), default=0)
        nearest = [one for one in known if _likeness(said, one) == best]
        if not any(_is_same(said, one) for one in nearest):
            wrong.append((said.words, nearest[0].words if nearest else "no word for a duty"))
    return wrong


def _likeness(one: Duty, other: Duty) -> int:
    return 2 * len(one.after & other.after) + len(one.around & other.around)


def _is_same(said: Duty, rule: Duty) -> bool:
    if said.strength is rule.strength:
        return True
    if Strength.LIMIT in (said.strength, rule.strength):
        return said.has_ceiling and rule.has_ceiling
    return False
