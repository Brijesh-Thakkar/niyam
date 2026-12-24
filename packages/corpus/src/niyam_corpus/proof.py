"""Proves that the parser lost nothing (COR-13).

It reads the words of the page a second time, with Python's own HTML reader and as little code as
possible. It must never import ``niyam_corpus.parse``: a mistake there would hide itself.

The Direction is everything inside the one table of class "td". Everything else on the page is
outside: the menus, the search box, the row with the title and the PDF, and the archive.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from html.parser import HTMLParser

LEAST_COVERAGE = 0.995
"""COR-13. Never lower it."""

_INVISIBLE = frozenset({"script", "style"})
# A browser draws no gap around these, so a word can go on after the tag.
_INLINE = frozenset({"a", "b", "em", "font", "i", "span", "strong", "sub", "sup", "u"})


@dataclass(frozen=True)
class PageWords:
    """Every visible word of a page, in order."""

    inside: tuple[str, ...]
    before: tuple[str, ...]
    after: tuple[str, ...]


@dataclass(frozen=True)
class Leftover:
    """Words of the page that the parser doesn't have at this place."""

    position: int
    """The number of words before it."""
    words: tuple[str, ...]


@dataclass(frozen=True)
class Proof:
    """How much of the Direction the parser kept, in the same order."""

    words: int
    kept: int
    leftovers: tuple[Leftover, ...]
    extra: int
    """Words that the parser has and the page doesn't, at that place."""

    @property
    def coverage(self) -> float:
        """The part that was kept, from 0 to 1."""
        return self.kept / self.words if self.words else 0

    @property
    def is_enough(self) -> bool:
        """Say whether it reaches the limit."""
        return self.coverage >= LEAST_COVERAGE


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: dict[str, list[str]] = {"before": [], "inside": [], "after": []}
        self.directions = 0
        self._place = "before"
        self._tables = 0
        self._invisible = 0
        self._raised: list[str] | None = None
        self._has_link = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _INVISIBLE:
            self._invisible += 1
        elif tag == "table" and self._place == "inside":
            self._tables += 1
        elif tag == "table" and dict(attrs).get("class") == "td":
            self._place, self._tables = "inside", 1
            self.directions += 1
        elif tag == "sup":
            self._raised, self._has_link = [], False
        elif tag == "a":
            self._has_link = True
        self._gap(tag)

    def handle_endtag(self, tag: str) -> None:
        self._gap(tag)
        if tag in _INVISIBLE:
            self._invisible -= 1
        elif tag == "table" and self._place == "inside":
            self._tables -= 1
            if not self._tables:
                self._place = "after"
        elif tag == "sup" and self._raised is not None:
            # The marker of a footnote is a word of its own, although it touches the next one.
            space = " " if self._has_link else ""
            self.parts[self._place].append(f"{space}{''.join(self._raised)}{space}")
            self._raised = None

    def handle_data(self, data: str) -> None:
        if self._raised is not None:
            self._raised.append(data)
        elif not self._invisible:
            self.parts[self._place].append(data)

    def _gap(self, tag: str) -> None:
        if tag not in _INLINE:
            self.parts[self._place].append(" ")


def page_words(body: bytes, charset: str = "utf-8") -> PageWords:
    """Read the words of a page."""
    reader = _Reader()
    reader.feed(body.decode(charset).removeprefix("\ufeff"))
    reader.close()
    if reader.directions != 1:
        raise ValueError("the table with the Direction isn't there exactly once")
    words = {place: tuple("".join(parts).split()) for place, parts in reader.parts.items()}
    return PageWords(**words)


def prove(page: Sequence[str], parsed: Sequence[str]) -> Proof:
    """Compare the words of the page with the parser's, in order."""
    start = 0
    while start < min(len(page), len(parsed)) and page[start] == parsed[start]:
        start += 1
    end = 0
    most = min(len(page), len(parsed)) - start
    while end < most and page[-1 - end] == parsed[-1 - end]:
        end += 1
    left, right = page[start : len(page) - end], parsed[start : len(parsed) - end]
    leftovers = []
    kept = start + end
    for kind, a, b, c, d in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if kind == "equal":
            kept += d - c
        elif b > a:
            leftovers.append(Leftover(start + a, tuple(left[a:b])))
    return Proof(len(page), kept, tuple(leftovers), len(parsed) - kept)
