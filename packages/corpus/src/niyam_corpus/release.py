"""What a release holds, and which steps it can take (COR-30). Nothing here uses the database.

A release is built from the stored originals alone. Its manifest has the hash of every original
and every paragraph, and a fingerprint of the code that read them.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from niyam_core.canonical import sha256_of
from niyam_corpus import dates, direction_dates, numbers, parse, versions
from niyam_corpus.dates import Basis, BasisKind, Dates, Source
from niyam_corpus.originals import Entry, Originals, StoreError
from niyam_corpus.pages import PAGES, Page, direction_title
from niyam_corpus.parse import ParseError, Problem
from niyam_corpus.pieces import PieceError, SearchIndex
from niyam_corpus.proof import Proof, page_words, prove
from niyam_corpus.versions import Snapshot, Version


class ReleaseError(Exception):
    """This step isn't possible. The message is safe to show."""


class State(StrEnum):
    """Where a release is."""

    BUILDING = "building"
    CANDIDATE = "candidate"
    APPROVED = "approved"
    LIVE = "live"
    RETIRED = "retired"
    REJECTED = "rejected"


NEXT = {
    State.BUILDING: frozenset({State.CANDIDATE, State.REJECTED}),
    State.CANDIDATE: frozenset({State.APPROVED, State.REJECTED}),
    State.APPROVED: frozenset({State.LIVE, State.REJECTED}),
    State.LIVE: frozenset({State.RETIRED}),
    State.RETIRED: frozenset({State.LIVE}),  # a rollback
    State.REJECTED: frozenset[State](),
}


def check_step(name: str, now: State, then: State) -> None:
    """Refuse any step that isn't in ``NEXT``."""
    if then not in NEXT[now]:
        raise ReleaseError(f"{name} is {now.value}, so it can't become {then.value}")


@dataclass(frozen=True)
class Content:
    """Everything in a release."""

    versions: tuple[Version, ...]
    snapshots: tuple[tuple[Page, Snapshot, str], ...]
    """Each original that was read, oldest first for each page, with its title."""
    manifest: dict[str, Any]
    review: dict[str, Any]
    """What the builder has to look at before approving."""
    index: SearchIndex | None = None
    """What search needs. A release without it can't answer anything."""

    def with_index(self, index: SearchIndex) -> Content:
        """Add the pieces, vectors and links, with their hashes and what a person has to see."""
        try:
            hashes = index.manifest()
        except PieceError as error:
            raise ReleaseError(str(error)) from None
        without_target = [link for link in index.links if link.target_id is None]
        search = {
            "model": index.model,
            "pieces": len(index.pieces),
            "links": len(index.links),
            "unresolved": [
                {"where": link.paragraph_id, "printed": link.printed} for link in without_target
            ],
        }
        return replace(
            self,
            index=index,
            manifest={**self.manifest, "search": hashes},
            review={**self.review, "search": search},
        )


def parser_version() -> str:
    """Return a fingerprint of the code that turns an original into dated paragraphs."""
    read = hashlib.sha256()
    for module in (numbers, parse, dates, direction_dates, versions):
        read.update(Path(str(module.__file__)).read_bytes())
    return read.hexdigest()[:16]


def assemble(store: Originals, names: Sequence[str]) -> Content:
    """Read the originals of these pages, and make a release of them. Refuse anything incomplete."""
    try:
        entries = store.entries()
    except StoreError as error:
        raise ReleaseError(str(error)) from None
    snapshots: list[tuple[Page, Snapshot, str]] = []
    proofs: dict[str, Proof] = {}
    found: list[Version] = []
    problems: list[tuple[str, str, Problem]] = []
    for name in names:
        try:
            read = list(_read(store, [entry for entry in entries if entry.page == name]))
        except (StoreError, ParseError, UnicodeError) as error:
            why = "a wrong character" if isinstance(error, UnicodeError) else str(error)
            raise ReleaseError(f"{name}: {why}") from None
        if not read:
            raise ReleaseError(f"{name} isn't stored")
        if not all(proof.is_enough for _, _, proof in read):
            raise ReleaseError(f"{name}: too many words were lost")
        snapshots += [(PAGES[name], snapshot, title) for snapshot, title, _ in read]
        newest_one, _, proofs[name] = read[-1]
        history, changes = versions.history([snapshot for snapshot, _, _ in read])
        found += history
        problems += [(name, "parser", problem) for problem in newest_one.direction.problems]
        problems += [(name, "dates", problem) for problem in (*newest_one.dated.problems, *changes)]

    newest = {page.name: snapshot for page, snapshot, _ in snapshots}
    found, conflicts = versions.replace_directions(found, newest, PAGES)
    problems += [(problem.where.partition("/")[0], "dates", problem) for problem in conflicts]
    if twice := versions.overlaps(found):
        raise ReleaseError(f"two versions apply on the same day: {', '.join(twice)}")

    paragraphs: dict[str, list[str]] = {}
    for version in found:
        paragraphs.setdefault(version.paragraph_id, []).append(content_sha256(version))
    manifest = {
        "parser_version": parser_version(),
        "sources": [
            {"page": page.name, "original_sha256": snapshot.sha256}
            for page, snapshot, _ in snapshots
        ],
        "paragraphs": paragraphs,
    }
    titles = {page.name: title for page, _, title in snapshots}
    review = {
        "directions": [
            _summary(snapshot, titles[name], proofs[name], found)
            for name, snapshot in newest.items()
        ],
        "problems": [
            {"page": page, "from": origin, "what": problem.what, "where": problem.where}
            for page, origin, problem in problems
        ],
    }
    return Content(tuple(found), tuple(snapshots), manifest, review)


def _read(store: Originals, entries: Iterable[Entry]) -> Iterator[tuple[Snapshot, str, Proof]]:
    """Read each original of one page. The same page fetched again is no new original."""
    last = ""
    for entry in entries:
        if entry.sha256 == last:
            continue
        last = entry.sha256
        body = store.read(entry.sha256)
        direction = parse.parse(entry.page, body, entry.charset)
        proof = prove(page_words(body, entry.charset).inside, direction.words())
        dated = direction_dates.read_dates(direction)
        at = datetime.fromisoformat(entry.at)
        snapshot = Snapshot(entry.sha256, at, direction, dated)
        yield snapshot, direction_title(body, entry.charset), proof


def content_sha256(version: Version) -> str:
    """Return the hash of everything in a version. A stored one must still have it."""
    return sha256_of(
        {
            "paragraph_id": version.paragraph_id,
            "parent_id": version.parent_id,
            "kind": version.kind,
            "headings": version.headings,
            "text": version.text,
            "original_sha256": version.original_sha256,
            "dates": dates_to_json(version.dates),
            "known_from": _instant(version.known_from),
            "known_to": _instant(version.known_to) if version.known_to else None,
        }
    )


def basis_to_json(basis: Basis | None) -> dict[str, Any] | None:
    """Write where a date came from."""
    if basis is None:
        return None
    sources = [
        {"document": source.document, "place": source.place, "words": source.words}
        for source in basis.sources
    ]
    return {"kind": basis.kind.value, "sources": sources}


def basis_from_json(found: dict[str, Any] | None) -> Basis | None:
    """Read what ``basis_to_json`` wrote."""
    if found is None:
        return None
    return Basis(BasisKind(found["kind"]), tuple(Source(**source) for source in found["sources"]))


def dates_to_json(found: Dates) -> dict[str, Any]:
    """Write the legal dates of a version."""
    return {
        "valid_from": _day(found.valid_from),
        "from_basis": basis_to_json(found.from_basis),
        "valid_to": _day(found.valid_to),
        "to_basis": basis_to_json(found.to_basis),
    }


def _summary(
    snapshot: Snapshot, title: str, proof: Proof, found: Iterable[Version]
) -> dict[str, Any]:
    """Say when a Direction starts, and which of its parts have other dates."""
    name, dated = snapshot.direction.page, snapshot.dated
    own = [v for v in found if v.known_to is None and v.paragraph_id.startswith(f"{name}/")]
    others: dict[str, dict[str, Any]] = {}
    for version in own:
        if version.dates != dated.start:
            written = dates_to_json(version.dates)
            group = others.setdefault(sha256_of(written), {"dates": written, "parts": []})
            group["parts"].append(version.paragraph_id)
    return {
        "page": name,
        "title": title,
        "issued_on": _day(dated.issued_on),
        "updated_as_on": _day(dated.updated_as_on),
        "words_kept_percent": int(proof.coverage * 100_000) / 1_000,
        "parts": len({version.paragraph_id for version in own}),
        "start": dates_to_json(dated.start),
        "other_dates": list(others.values()),
    }


def _day(day: date | None) -> str | None:
    return day.isoformat() if day else None


def _instant(at: datetime) -> str:
    return at.astimezone(UTC).isoformat()
