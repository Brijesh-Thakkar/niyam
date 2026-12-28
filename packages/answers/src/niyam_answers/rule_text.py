"""Reads what stands around a quote in the stored rule: its sentences, and what introduces it.

A quote can stop just before "not", and an item of a list has its duty in the words above the list.
So the verifier never trusts the quote alone. Everything here comes from the database.
"""

import re
from collections.abc import Iterator, Mapping

from niyam_answers.exact import Span
from niyam_retrieval.corpus import Part, Scope

_SHORT_FORMS = r"(?<!\bRs)(?<!\bNo)(?<!\bNos)(?<!\bviz)(?<!\betc)(?<!\be\.g)(?<!\bi\.e)(?<!\bpara)"
_OPENING = "\"'\N{LEFT SINGLE QUOTATION MARK}\N{LEFT DOUBLE QUOTATION MARK}"
_END = re.compile(rf"{_SHORT_FORMS}\.(?=\s+[A-Z(\[{_OPENING}]|\s*$)|;|\n")
_LABEL = re.compile(r"(?:^|(?<=\s))(?:\d+[A-Z]?\.|\([^()\s]{1,5}\))(?=\s)")


def sentences(text: str, span: Span) -> str:
    """Return the whole sentences that a place in a text belongs to."""
    start, end = 0, len(text)
    for stop in _END.finditer(text):
        if stop.end() <= span.start:
            start = stop.end()
        elif stop.end() >= span.end:
            end = stop.end()
            break
    return text[start:end].strip()


def without_labels(text: str) -> str:
    """Leave out numbers of paragraphs and items, such as "4." and "(1)"."""
    return _LABEL.sub(" ", text)


def narrowest(scope: Scope, part: Part, span: Span) -> tuple[Part, Span]:
    """Go down to the smallest numbered part that holds the whole quote.

    The part stays as it is if two places could be meant, or if the inner part isn't in force.
    """
    while True:
        holding = [
            (child, Span(span.start - at.start, span.end - at.start))
            for child, at in _children(scope.parts, part)
            if at.start <= span.start and span.end <= at.end
        ]
        if len(holding) != 1:
            return part, span
        part, span = holding[0]


def own_text(scope: Scope, part: Part, span: Span | None = None) -> str:
    """Return a part without the numbered parts inside it, except those that the quote touches."""
    kept, end = [], 0
    for _, at in _children(scope.parts, part):
        if span and at.start < span.end and span.start < at.end:
            continue
        kept.append(part.text[end : at.start])
        end = at.end
    return "\n".join((*(one.strip() for one in kept), part.text[end:].strip())).strip()


def around(scope: Scope, part: Part, span: Span) -> Iterator[tuple[Part, str]]:
    """Return the part's own words, then those of each part around it, the nearest first."""
    yield part, own_text(scope, part, span)
    for parent in _parents(scope, part):
        yield parent, own_text(scope, parent)


def introductions(scope: Scope, part: Part, span: Span) -> Iterator[str]:
    """Return the words that introduce a quote, the nearest first, such as "A bank shall:"."""
    before = part.text[: span.start]
    for colon in reversed(list(re.finditer(":", before))):
        yield _last_sentence(before[: colon.end()])
    child = part
    for parent in _parents(scope, part):
        at = parent.text.find(child.text)
        first = min((one.start for _, one in _children(scope.parts, parent)), default=at)
        if lead := parent.text[: max(first, 0)].strip():
            yield _last_sentence(lead)
        child = parent


def not_in_force(scope: Scope, part: Part) -> tuple[Span, ...]:
    """Find the numbered parts inside a text that don't apply on this day.

    The text of a part repeats the parts inside it, and one of them can start later or have ended.
    """
    found = set()
    for other in scope.corpus.parts.values():
        if other.paragraph_id.startswith(f"{part.paragraph_id}("):
            now = scope.parts.get(other.paragraph_id)
            start = part.text.find(other.text)
            if start >= 0 and (now is None or now.text not in part.text):
                found.add(Span(start, start + len(other.text)))
    return tuple(sorted(found))


def _last_sentence(text: str) -> str:
    text = text.strip()
    return sentences(text, Span(len(text) - 1, len(text)))


def _parents(scope: Scope, part: Part) -> Iterator[Part]:
    while part.parent_id and (parent := scope.parts.get(part.parent_id)):
        yield parent
        part = parent


def _children(parts: Mapping[str, Part], part: Part) -> list[tuple[Part, Span]]:
    """Find the numbered parts directly inside a part, in the order of its text."""
    found, end = [], 0
    for child in parts.values():
        if child.parent_id == part.paragraph_id:
            start = part.text.find(child.text, end)
            if start < 0:
                start = part.text.find(child.text)
            if start >= 0:
                found.append((child, Span(start, start + len(child.text))))
                end = start + len(child.text)
    return sorted(found, key=lambda one: one[1])
