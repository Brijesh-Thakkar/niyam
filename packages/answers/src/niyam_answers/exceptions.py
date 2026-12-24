"""Finds the exceptions of a rule, and whether an answer mentions them (PRD 7.6)."""

import re

from niyam_answers.exact import Span
from niyam_answers.plain_words import content
from niyam_answers.rule_text import sentences

_MARK = re.compile(
    r"\bprovided(?: (?:that|further|also|however)\b|,)|\bexcept(?:ing)?\b"
    r"|\bunless\b(?!\s+(?:the context\s+)?otherwise\b)"
    r"|\b(?:shall|does|do|will|is|are) not (?:be )?appl(?:y|icable)\b|\bexempt(?:ed)?\b",
    re.IGNORECASE,
)
_ENOUGH = 4
"""So many words of a long exception are enough."""


def missing_exceptions(rule: str, answer: str) -> list[str]:
    """Return the words of each exception that the answer says nothing about."""
    said = content(answer)
    missing: dict[str, None] = {}
    for mark in _MARK.finditer(rule):
        sentence = sentences(rule, Span(mark.start(), mark.end()))
        at = sentence.find(rule[mark.start() : mark.end()])
        # "This doesn't apply to ..." is an exception from its first word.
        is_whole = re.search("appl|exempt", mark[0], re.IGNORECASE)
        clause = sentence if is_whole else sentence[at:]
        words = content(clause)
        own = words - content(rule.replace(clause, " ")) or words
        needed = min((len(own) + 1) // 2, _ENOUGH)
        if len(own & said) < needed:
            missing[" ".join(clause.split())] = None
    return list(missing)
