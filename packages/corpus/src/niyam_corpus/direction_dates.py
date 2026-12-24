"""Reads the dates of a Direction and of each numbered part from its own words (COR-20, COR-21).

The start comes from the commencement paragraph. A footnote about a change moves the start of the
changed part, and of every larger part that contains it. If two sources disagree, or if there is
none, the date stays unknown and a person has to look. Nothing is guessed.
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from typing import NamedTuple

from niyam_corpus.dates import PRINTED_DATE, Basis, BasisKind, Dates, Source, read_date
from niyam_corpus.parse import Direction, Footnote, Kind, Node, Problem

TOP_OF_THE_PAGE = "the date at the top of the page"

_NUMBER = r"\[?(?:\d+[A-Z]*\.|\([0-9A-Za-z]+\))\s*"
_COMMENCEMENT = re.compile(
    rf"{_NUMBER}these directions shall (?:come into (?:force|effect)|be effective)\s+(?P<when>.+?)"
    r"\.?\s*",
    re.IGNORECASE | re.DOTALL,
)
_NOT_ANNOUNCED = re.compile(
    rf"{_NUMBER}the (?:effective date|(?:date of )?commencement(?: date)?) of these directions "
    r"(?:shall|will) be (?P<when>communicated separately)\.?\s*",
    re.IGNORECASE,
)
_WHEN = (
    (BasisKind.IMMEDIATE, r"with immediate effect"),
    (BasisKind.ISSUE, r"(?:from|on) the date of (?:their )?issue"),
    (
        BasisKind.PUBLICATION,
        r"(?:from|on) the (?:day|date) (?:they are placed on the official website of the "
        r"(?:RBI|Reserve Bank(?: of India)?)|the (?:RBI|Reserve Bank(?: of India)?) places them on "
        r"its official website)",
    ),
    (BasisKind.STATED, rf"(?:with effect )?(?:from|on) (?P<date>{PRINTED_DATE})"),
    (
        BasisKind.NOT_ANNOUNCED,
        r"(?:(?:from|on) a date (?:to|that will) be )?communicated separately",
    ),
)
_OTHER_START = re.compile(
    r"come into (?:force|effect)|takes? effect\b|with effect from|\bw\.\s?e\.\s?f", re.IGNORECASE
)
_CHANGE_DATE = re.compile(
    rf"(?:with effect from|w\.\s?e\.\s?f\.?)\s+({PRINTED_DATE})", re.IGNORECASE
)
_UPDATED = re.compile(rf"updated as on ({PRINTED_DATE})", re.IGNORECASE)
_REPLACES = re.compile(
    r"governed by the (?P<title>Reserve Bank of India \([^()]+\) Directions, \d{4}) until the date "
    r"of commencement of these Directions\. On such commencement, the said Directions shall stand "
    r"repealed",
    re.IGNORECASE,
)
_REMOVED = frozenset({"Deleted", "Omitted"})


@dataclass(frozen=True)
class Replacement:
    """The Direction says that another one ends when it starts."""

    title: str
    """The title of the other one, in its own words."""
    source: Source


@dataclass(frozen=True)
class DatedDirection:
    """What a Direction says about time."""

    reference: str
    """RBI's own number for the document. Empty if there isn't one."""
    issued_on: date | None
    updated_as_on: date | None
    """Only for information. It is never a legal date (COR-20)."""
    start: Dates
    """The start of the Direction as a whole."""
    parts: dict[str, Dates]
    """For each ID, when its present text applies."""
    replaces: tuple[Replacement, ...]
    problems: tuple[Problem, ...]
    """For a person to look at. They never contain words of the page."""


def read_dates(direction: Direction) -> DatedDirection:
    """Date a parsed Direction."""
    return _Reader(direction).read()


class _Change(NamedTuple):
    source: Source
    starts: date | None


class _Reader:
    def __init__(self, direction: Direction) -> None:
        self._direction = direction
        self._page = direction.page
        preface, *body = direction.tree.children
        self._preface = [node.own_text() for node in preface.walk()]
        self._body = [found for part in body for found in _with_id(part, "")]
        self._problems: list[Problem] = []

    def read(self) -> DatedDirection:
        issued_on = self._printed_once()
        updated = [found[1] for text in self._preface if (found := _UPDATED.search(text))]
        reference = next((text for text in self._preface if text.startswith("RBI/")), "")
        start = self._start(issued_on)
        return DatedDirection(
            reference=reference,
            issued_on=issued_on,
            updated_as_on=read_date(updated[0]) if updated else None,
            start=start,
            parts=self._parts(start),
            replaces=tuple(self._replaces()),
            problems=tuple(self._problems),
        )

    def _problem(self, what: str, where: str) -> None:
        self._problems.append(Problem(what, where))

    # The start of the whole Direction

    def _printed_once(self) -> date | None:
        """Return the date of issue: the only text before the first chapter that is just a date."""
        dates = {found for text in self._preface if (found := read_date(text))}
        if len(dates) != 1:
            self._problem("no single date at the top of the page", self._page)
            return None
        return dates.pop()

    def _start(self, issued_on: date | None) -> Dates:
        found = []
        for node, place in self._body:
            text = node.own_text()
            if match := _COMMENCEMENT.fullmatch(text) or _NOT_ANNOUNCED.fullmatch(text):
                source = Source(self._page, place, text)
                found.append(self._commencement(" ".join(match["when"].split()), source, issued_on))
            elif _OTHER_START.search(text):
                self._problem("words about a start that we don't use", place)
        if not found:
            self._problem("no commencement paragraph that we can read", self._page)
            return Dates()
        if len({dates.valid_from for dates in found}) > 1:
            self._problem("commencement paragraphs that disagree", self._page)
            return Dates()
        return found[0]

    def _commencement(self, when: str, source: Source, issued_on: date | None) -> Dates:
        for kind, pattern in _WHEN:
            if not (found := re.fullmatch(pattern, when, re.IGNORECASE)):
                continue
            if kind is BasisKind.NOT_ANNOUNCED:
                self._problem("a start that isn't announced yet", source.place)
                return Dates(None, Basis(kind, (source,)))
            if kind is BasisKind.STATED:
                stated = read_date(found["date"])
                if stated is None:
                    break
                return Dates(stated, Basis(kind, (source,)))
            if issued_on is None:
                return Dates()
            self._problem(f"to approve: {kind.value}", source.place)
            printed = next(text for text in self._preface if read_date(text))
            top = Source(self._page, TOP_OF_THE_PAGE, printed)
            return Dates(issued_on, Basis(kind, (source, top)))
        self._problem("a commencement that we can't read", source.place)
        return Dates()

    # Changes

    def _parts(self, start: Dates) -> dict[str, Dates]:
        changes = self._changes(start)
        parts = {}
        for node, _ in self._body:
            if node.id:
                # A larger part holds the text of its smaller parts, so it changes with them.
                own = dict.fromkeys(c for part in node.walk() for c in changes.get(id(part), ()))
                parts[node.id] = _after(start, list(own))
        return parts

    def _changes(self, start: Dates) -> dict[int, list[_Change]]:
        """Find what each footnote about a change changed: Python's id of a node, and its changes.

        A change that is inside a node changes the whole node and everything in it. If it starts
        with a bracket, it goes on to the bracket that closes it, also in later paragraphs.
        """
        found: dict[int, list[_Change]] = {}
        brackets = self._brackets()
        for note in self._direction.footnotes:
            if not note.change:
                continue
            change = self._change(note, start)
            places = [
                (at, piece, marker.offset)
                for at, (node, _) in enumerate(self._body)
                for piece, text in enumerate(node.texts())
                for marker in text.markers
                if marker.footnote == note.key
            ]
            changed: list[Node] = []
            if not places:
                self._problem("a change, but not of what", _name(note))
                changed = [node for node, _ in self._body]
            for at, piece, offset in places:
                node, place = self._body[at]
                changed += node.walk()
                if (at, piece, offset) in brackets:
                    last = brackets[at, piece, offset]
                    if last is None:
                        self._problem("a change with a bracket that never closes", place)
                    else:
                        changed += [node for node, _ in self._body[at : last + 1]]
                if note.change in _REMOVED:
                    self._problem("a removed text, of which only the number is left", place)
            for node in {id(node): node for node in changed}.values():
                found.setdefault(id(node), []).append(change)
        return found

    def _change(self, note: Footnote, start: Dates) -> _Change:
        name = _name(note)
        dates = {read_date(printed) for printed in _CHANGE_DATE.findall(note.text.exact)}
        starts = dates.pop() if len(dates) == 1 else None
        if starts is None:
            self._problem("a change without one date that we can read", name)
        elif start.valid_from and starts < start.valid_from:
            self._problem("a change from before the start of the Direction", name)
            starts = None
        return _Change(Source(self._page, name, note.text.exact), starts)

    def _brackets(self) -> dict[tuple[int, int, int], int | None]:
        """Match each "[" with the node of its "]". The key is the node, the cell and the offset.

        The marker of a footnote stands just before or just after the "[".
        """
        found: dict[tuple[int, int, int], int | None] = {}
        still_open: list[list[tuple[int, int, int]]] = []
        for at, (node, _) in enumerate(self._body):
            for piece, text in enumerate(node.texts()):
                for bracket in re.finditer(r"[\[\]]", text.exact):
                    if bracket[0] == "[":
                        places = [(at, piece, bracket.start()), (at, piece, bracket.end())]
                        still_open.append(places)
                        found |= dict.fromkeys(places)
                    elif still_open:
                        found |= dict.fromkeys(still_open.pop(), at)
        return found

    # The end of another Direction

    def _replaces(self) -> Iterator[Replacement]:
        for node, place in self._body:
            text = node.own_text()
            if found := _REPLACES.search(" ".join(text.split())):
                yield Replacement(found["title"], Source(self._page, place, text))


def _after(start: Dates, changes: Sequence[_Change]) -> Dates:
    """Move the start to the last change. Without a date for each source, it is unknown."""
    if not changes or start.valid_from is None:
        return start
    dates = [change.starts for change in changes if change.starts]
    if len(dates) < len(changes):
        return Dates()
    last = max(dates)
    if last == start.valid_from:
        return start
    sources = tuple(change.source for change in changes if change.starts == last)
    return Dates(last, Basis(BasisKind.CHANGE, sources))


def _name(note: Footnote) -> str:
    return f"footnote {note.number}"


def _with_id(node: Node, above: str) -> Iterator[tuple[Node, str]]:
    """Walk the tree, with the ID that a person would look for."""
    place = node.id or above or (f"{node.kind.value} {node.label}".strip())
    yield node, place
    is_part = node.kind not in {Kind.CHAPTER, Kind.SECTION}
    for child in node.children:
        yield from _with_id(child, place if is_part else "")
