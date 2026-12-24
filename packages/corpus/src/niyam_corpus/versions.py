"""Turns the originals of each Direction into versions of its paragraphs (COR-23, COR-24, PRD 6.3).

A version has two kinds of time. ``valid_from`` and ``valid_to`` say when the text applies in law.
``known_from`` and ``known_to`` say when Niyam held this to be true. What we learn later never
changes an old version: it ends what we knew, and adds a new version.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from itertools import pairwise

from niyam_corpus.dates import Basis, BasisKind, Dates
from niyam_corpus.direction_dates import DatedDirection
from niyam_corpus.pages import Page
from niyam_corpus.parse import Direction, Kind, Node, Problem, normalise

_HEADINGS = frozenset({Kind.CHAPTER, Kind.SECTION, Kind.ANNEX})


@dataclass(frozen=True)
class Version:
    """One text of one numbered part, with its dates."""

    paragraph_id: str
    parent_id: str | None
    kind: str
    headings: tuple[str, ...]
    """The chapter and the sections that it is in, in RBI's words."""
    text: str
    """The exact words, with everything that is inside it. Quotes come only from here (COR-11)."""
    original_sha256: str
    """The original that we read it from."""
    dates: Dates
    known_from: datetime
    known_to: datetime | None = None

    @property
    def search(self) -> str:
        """The same words in one spelling, for searching only."""
        return normalise(self.text)


@dataclass(frozen=True)
class Snapshot:
    """One original of a Direction, parsed and dated."""

    sha256: str
    known_from: datetime
    direction: Direction
    dated: DatedDirection


def history(snapshots: Sequence[Snapshot]) -> tuple[list[Version], list[Problem]]:
    """Follow the paragraphs of one Direction through its originals, oldest first."""
    versions: dict[str, list[Version]] = {}
    problems: list[Problem] = []
    for snapshot in snapshots:
        present = {version.paragraph_id: version for version in _read(snapshot)}
        for name, new in present.items():
            versions[name] = _add(versions.get(name, []), new, problems)
        for name, known in versions.items():
            if name not in present and known[-1].known_to is None:
                problems.append(Problem("a paragraph that is no longer there", name))
                versions[name] = _forget(known, snapshot.known_from)
    found = [version for known in versions.values() for version in known]
    return found, list(dict.fromkeys(problems))


def replace_directions(
    versions: Iterable[Version], newest: Mapping[str, Snapshot], pages: Mapping[str, Page]
) -> tuple[list[Version], list[Problem]]:
    """End each Direction that another one says it replaces, on the day that the other starts."""
    ends: dict[str, tuple[Dates, Basis, datetime]] = {}
    problems = []
    for snapshot in newest.values():
        for old in snapshot.dated.replaces:
            names = [name for name in newest if pages[name].has_title(old.title)]
            start = snapshot.dated.start
            if len(names) != 1:
                problems.append(
                    Problem("it replaces a Direction that we don't have", old.source.place)
                )
            elif start.valid_from is None:
                problems.append(
                    Problem("it replaces another, on an unknown date", old.source.place)
                )
            elif names[0] in ends:
                problems.append(Problem("two Directions replace the same one", names[0]))
            else:
                sources = (old.source, *(start.from_basis.sources if start.from_basis else ()))
                basis = Basis(BasisKind.REPLACEMENT, sources)
                ends[names[0]] = start, basis, snapshot.known_from
    found = []
    for version in versions:
        page = version.paragraph_id.partition("/")[0]
        if page not in ends or version.known_to or version.dates.valid_to:
            found.append(version)
            continue
        start, basis, known_from = ends[page]
        dates = version.dates
        if dates.valid_from and start.valid_from and dates.valid_from >= start.valid_from:
            problems.append(Problem("it changes after its Direction ends", version.paragraph_id))
            dates = Dates()
        ended = replace(dates, valid_to=start.valid_from, to_basis=basis)
        found.append(replace(version, dates=ended, known_from=max(version.known_from, known_from)))
    return found, problems


def overlaps(versions: Iterable[Version]) -> list[str]:
    """List the paragraphs of which two versions apply on the same day, as far as we know now."""
    known: dict[str, list[Dates]] = {}
    for version in versions:
        if version.known_to is None and version.dates.valid_from:
            known.setdefault(version.paragraph_id, []).append(version.dates)
    found = []
    for name, dates in known.items():
        ordered = sorted(dates, key=lambda one: one.valid_from or date.min)
        if any(
            first.valid_to is None or (then.valid_from and then.valid_from < first.valid_to)
            for first, then in pairwise(ordered)
        ):
            found.append(name)
    return found


def _add(known: list[Version], new: Version, problems: list[Problem]) -> list[Version]:
    start = new.dates.valid_from
    if start and start < _earliest(known, new):
        problems.append(
            Problem("a text with a date that an older text already has", new.paragraph_id)
        )
        new, start = replace(new, dates=Dates()), None
    if not known or known[-1].known_to:
        return [*known, new]
    last = known[-1]
    if _facts(last) == _facts(new):
        return known
    before = _forget(known, new.known_from)
    if last.search != new.search and last.dates.valid_from and start and new.dates.from_basis:
        basis = Basis(BasisKind.NEW_TEXT, new.dates.from_basis.sources)
        ended = replace(last.dates, valid_to=start, to_basis=basis)
        before.append(replace(last, dates=ended, known_from=new.known_from))
    return [*before, new]


def _earliest(known: Iterable[Version], new: Version) -> date:
    """The first day on which this text can start, if what we knew before is right.

    Two different texts can't both start on one day, and a text can't start before an older one
    has ended.
    """
    days = [date.min]
    for version in known:
        dates = version.dates
        if dates.valid_from and version.search != new.search:
            days.append(dates.valid_from + timedelta(days=1))
        if dates.valid_to and version.known_to is None:
            days.append(dates.valid_to)
    return max(days)


def _facts(version: Version) -> tuple[object, ...]:
    """What makes a version a different one. The number of a footnote can change without that."""
    dates = version.dates
    kind = dates.from_basis.kind if dates.from_basis else None
    return version.text, version.headings, version.kind, dates.valid_from, kind


def _forget(known: Sequence[Version], at: datetime) -> list[Version]:
    return [*known[:-1], replace(known[-1], known_to=at)]


def _read(snapshot: Snapshot) -> Iterable[Version]:
    def walk(node: Node, headings: tuple[str, ...], parent: str | None) -> Iterable[Version]:
        if node.id:
            yield Version(
                paragraph_id=node.id,
                parent_id=parent,
                kind=node.kind.value,
                headings=headings,
                text=node.full_text(),
                original_sha256=snapshot.sha256,
                dates=snapshot.dated.parts[node.id],
                known_from=snapshot.known_from,
            )
        inner = (*headings, node.text.exact) if node.kind in _HEADINGS else headings
        for child in node.children:
            yield from walk(child, inner, node.id or parent)

    return walk(snapshot.direction.tree, (), None)
