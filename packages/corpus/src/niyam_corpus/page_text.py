"""Counts the words that a page shows, and recognises pages that only say "blocked".

This isn't the parser for rules, which comes in Phase 1. It keeps nothing about the structure.
"""

from dataclasses import dataclass
from html.parser import HTMLParser

_INVISIBLE = {"script", "style", "noscript", "template"}
# Words that firewalls and bot checks put on their pages, in lower case.
_BLOCK_SIGNS = (
    "request rejected",
    "access denied",
    "just a moment",
    "attention required!",
    "pardon our interruption",
    "unusual traffic",
    "captcha",
    "_incapsula_resource",
    "you have been blocked",
)
# A rule may contain such words too, but a block page is short.
_BLOCK_PAGE_WORDS = 200


@dataclass(frozen=True)
class PageText:
    """What a reader would see."""

    title: str
    words: list[str]


def _decode(body: bytes, charset: str) -> str:
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode(errors="replace")


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: list[str] = []
        self.text: list[str] = []
        self._inside: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._inside is None and (tag in _INVISIBLE or tag == "title"):
            self._inside = tag

    def handle_endtag(self, tag: str) -> None:
        if tag == self._inside:
            self._inside = None

    def handle_data(self, data: str) -> None:
        if self._inside is None:
            self.text.append(data)
        elif self._inside == "title":
            self.title.append(data)


def visible_text(body: bytes, charset: str = "utf-8") -> PageText:
    """Read a page's title and visible words. A broken page gives fewer words, never an error."""
    reader = _Reader()
    reader.feed(_decode(body, charset))
    reader.close()
    return PageText(" ".join("".join(reader.title).split()), " ".join(reader.text).split())


def looks_like_a_block(body: bytes, charset: str = "utf-8") -> bool:
    """Say whether this page only tells us that we aren't welcome."""
    source = _decode(body, charset).lower()
    if not any(sign in source for sign in _BLOCK_SIGNS):
        return False
    return len(visible_text(body, charset).words) < _BLOCK_PAGE_WORDS
