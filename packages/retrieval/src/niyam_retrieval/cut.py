"""Cuts the versions of a release into pieces (RET-01, RET-02).

A paragraph that fits becomes one piece, with everything inside it. Otherwise each numbered part
gets its own pieces, and so on down. A part with other dates than the paragraph around it always
gets its own, because a piece has the dates of exactly one version.
"""

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date

from niyam_corpus.pages import Page
from niyam_corpus.parse import Node
from niyam_corpus.pieces import Piece
from niyam_corpus.release import content_sha256
from niyam_corpus.versions import Snapshot, Version
from niyam_retrieval.tokens import PIECE_LIMIT, at_most_tokens

LEADS_LIMIT = 90
"""How much of a header may repeat the opening words of the paragraphs around a piece."""


class CutError(Exception):
    """A piece would be too long, or words would be lost. The message holds no rule text."""


@dataclass(frozen=True)
class _Block:
    text: str
    table_heading: str = ""
    """For a row below the heading rows of its table: those rows."""


def cut(
    snapshots: Iterable[tuple[Page, Snapshot]], versions: Iterable[Version]
) -> tuple[Piece, ...]:
    """Make the pieces of every version that we hold to be true now."""
    known: dict[tuple[str, str], list[Version]] = {}
    for version in versions:
        if version.known_to is None:
            known.setdefault((version.paragraph_id, version.text), []).append(version)
    cutter = _Cutter(known)
    for page, snapshot in snapshots:
        for node in numbered(snapshot.direction.tree):
            cutter.add(page, node, ())
    for (name, _), same in known.items():
        if not {content_sha256(version) for version in same} <= cutter.held:
            raise CutError(f"{name} has no piece")
    texts = {content_sha256(one): one.text for same in known.values() for one in same}
    pieces = tuple(piece for made in cutter.found.values() for piece in made)
    for piece in pieces:
        if at_most_tokens(piece.searched) >= PIECE_LIMIT:
            raise CutError(f"a piece of {piece.paragraph_id} is too long")
        if piece.text not in texts[piece.version_sha256]:
            raise CutError(f"a piece of {piece.paragraph_id} isn't an exact part of it")
    return pieces


class _Cutter:
    """Collects the pieces of each version, by the hash of its content."""

    def __init__(self, known: dict[tuple[str, str], list[Version]]) -> None:
        self._known = known
        self.found: dict[str, list[Piece]] = {}
        self.held: set[str] = set()

    def add(self, page: Page, node: Node, around: tuple[Node, ...]) -> list[Piece]:
        """Cut one numbered part, and return its pieces in the order of the page."""
        versions = self._versions(node)
        if not versions:  # we no longer hold this text to be true, but maybe some of its parts
            inside = [self.add(page, part, (*around, node)) for part in _inside(node)]
            return [piece for pieces in inside for piece in pieces]
        made = [self._add_version(page, node, version, around) for version in versions]
        if _words(piece.text for piece in made[0]) != _words([node.full_text()]):
            raise CutError(f"words of {node.id} were lost")
        return made[0]

    def _versions(self, node: Node) -> list[Version]:
        return self._known.get((node.id or "", node.full_text()), [])

    def _add_version(
        self, page: Page, node: Node, version: Version, around: tuple[Node, ...]
    ) -> list[Piece]:
        sha = content_sha256(version)
        first = _header(page, version, around)
        inside = [part for part in node.walk() if part.id and part is not node]
        equal = [
            [one for one in self._versions(part) if _days(one) == _days(version)] for part in inside
        ]
        if all(equal) and _tokens(first, node.full_text()) < PIECE_LIMIT:
            covers = tuple(part.id for part in (node, *inside) if part.id)
            whole = Piece(version.paragraph_id, sha, 1, first, "", node.full_text(), covers)
            self.held |= {content_sha256(one) for same in equal for one in same}
            for part in _inside(node):  # the same words can also have other dates
                if len(self._versions(part)) > 1:
                    self.add(page, part, (*around, node))
            return self._keep(sha, [whole])

        later = _header(page, version, (*around, node))
        own = self._keep(sha, [])  # now, so that a part comes before the parts inside it
        made: list[Piece] = []
        waiting: list[_Block] = []

        def flush() -> None:
            for heading, words in _pack(waiting, lambda: later if own else first):
                header = later if own else first
                own.append(
                    Piece(version.paragraph_id, sha, len(own) + 1, header, heading, words, ())
                )
                made.append(own[-1])
            waiting.clear()

        for item in _own_blocks(node):
            if isinstance(item, _Block):
                waiting.append(item)
            else:
                flush()
                made += self.add(page, item, (*around, node))
        flush()
        return made

    def _keep(self, sha: str, pieces: list[Piece]) -> list[Piece]:
        self.held.add(sha)
        self.found.setdefault(sha, pieces)  # a later original can print the same text again
        return pieces


def numbered(node: Node) -> Iterator[Node]:
    """Return the outermost numbered parts."""
    if node.id:
        yield node
    else:
        yield from _inside(node)


def _inside(node: Node) -> Iterator[Node]:
    for child in node.children:
        yield from numbered(child)


def _own_blocks(node: Node) -> Iterator[_Block | Node]:
    """The words that belong to no inner part, and each inner part in its place."""
    if node.table is None:
        if node.text.exact:
            yield _Block(node.text.exact)
    else:
        rows = node.own_text().split("\n")
        heading = "\n".join(rows[: node.table.heading_rows])
        for place, row in enumerate(rows):
            yield _Block(row, heading if place >= node.table.heading_rows else "")
    for child in node.children:
        if child.id:
            yield child
        else:
            yield from _own_blocks(child)


def _pack(blocks: Sequence[_Block], header: Callable[[], str]) -> Iterator[tuple[str, str]]:
    """Fill pieces with whole blocks, and split only a block that is too long for one."""
    lines: list[str] = []
    heading = ""
    for block in blocks:
        rest = block.text
        if lines and block.table_heading not in "\n".join((heading, *lines)):
            yield heading, "\n".join(lines)
            lines = []
        while rest:
            starts = block.table_heading if not lines else heading
            room = PIECE_LIMIT - 1 - _tokens(header(), starts, *lines)
            if at_most_tokens(rest) <= room:
                heading = starts
                lines.append(rest)
                break
            if lines:
                yield heading, "\n".join(lines)
                lines = []
            else:
                words, rest = _split(rest, room)
                yield starts, words
    if lines:
        yield heading, "\n".join(lines)


def _split(text: str, room: int) -> tuple[str, str]:
    """Cut at the end of a sentence, or else between two words."""
    end = best = used = 0
    for word in re.finditer(r"\S+", text):
        used += at_most_tokens(word[0])
        if used > room:
            break
        end = word.end()
        if word[0][-1] in ".;:":
            best = end
    end = best if best > end // 2 else end
    if not end:
        raise CutError("a header leaves no room for a word")
    return text[:end], text[end:].lstrip()


def _header(page: Page, version: Version, around: Sequence[Node]) -> str:
    """Name the type of institution, the topic, the chapter, the sections and what is around."""
    room, leads = LEADS_LIMIT, []
    for node in reversed(around):  # the nearest says the most
        lead = _first_words(node.text.exact, room)
        room -= at_most_tokens(lead)
        leads.append(lead)
    names = (page.entity, page.topic, *version.headings, *reversed(leads))
    return " | ".join(" ".join(name.split()) for name in names if name.strip())


def _first_words(text: str, room: int) -> str:
    kept = []
    for word in text.split():
        room -= at_most_tokens(word)
        if room < 0:
            break
        kept.append(word)
    return " ".join(kept)


def _days(version: Version) -> tuple[date | None, date | None]:
    return version.dates.valid_from, version.dates.valid_to


def _tokens(*texts: str) -> int:
    return sum(map(at_most_tokens, texts))


def _words(texts: Iterable[str]) -> list[str]:
    return [word for text in texts for word in text.split()]
