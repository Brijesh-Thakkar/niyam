"""The pages that we keep, and how to recognise them.

The numbers in the addresses may be wrong. So a page counts only if its own title names the right
type of institution, the right topic and the right year.
"""

import re
import unicodedata
from dataclasses import dataclass

from niyam_corpus.fetch import HTML_PAGE
from niyam_corpus.page_text import visible_text

_ADDRESS = "https://www.rbi.org.in/scriptS/BS_ViewMasDirections.aspx?id="
_TITLE = re.compile(
    r"Reserve Bank of India ?\([^()]{1,200}\)(?: \w+){0,3}? Directions\b(?:, \d{4})?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Page:
    """One Direction on RBI's site."""

    name: str
    address: str
    entity: str
    topic: str
    accept: frozenset[str] = HTML_PAGE

    def has_title(self, title: str) -> bool:
        """Say whether this title has our entity, topic and year, and isn't of an amendment."""
        title = _comparable(title)
        return (
            _comparable(self.entity) in title
            and _comparable(self.topic) in title
            and title.endswith(f"directions, {self.name[-4:]}")
            and "amendment" not in title
        )


def _page(name: str, number: int, entity: str, topic: str) -> Page:
    return Page(name, f"{_ADDRESS}{number}", entity, topic)


_CB = "Commercial Banks"
_SFB = "Small Finance Banks"
_UCB = "Urban Co-operative Banks"
_NBFC = "Non-Banking Financial Companies"
_KYC = "Know Your Customer"
_OUTSOURCING = "Managing Risks in Outsourcing"
_IRAC = "Asset Classification"

PAGES = {
    page.name: page
    for page in (
        _page("cb-kyc-2025", 13141, _CB, _KYC),
        _page("sfb-kyc-2025", 13109, _SFB, _KYC),
        _page("ucb-kyc-2025", 13014, _UCB, _KYC),
        _page("nbfc-kyc-2025", 12943, _NBFC, _KYC),
        _page("cb-outsourcing-2025", 13139, _CB, _OUTSOURCING),
        _page("sfb-outsourcing-2025", 13107, _SFB, _OUTSOURCING),
        _page("ucb-outsourcing-2025", 13012, _UCB, _OUTSOURCING),
        _page("nbfc-outsourcing-2025", 12941, _NBFC, _OUTSOURCING),
        # Not among the 8 Directions of v0.1. The second replaces the first later (COR-23).
        _page("cb-irac-2025", 13146, _CB, _IRAC),
        _page("cb-irac-2026", 13400, _CB, _IRAC),
    )
}
RELEASED = tuple(name for name in PAGES if "-irac-" not in name)
"""The 8 Directions of v0.1. cb-irac-2026 has an image that we can't read."""
SWITCH = ("cb-irac-2025", "cb-irac-2026")
"""The second replaces the first on a date that it states itself."""


def direction_title(body: bytes, charset: str = "utf-8") -> str:
    """Return the first title of a Direction that the page shows, or nothing.

    Only the first, because the text of a Direction often names others.
    """
    found = _TITLE.search(" ".join(visible_text(body, charset).words))
    return "".join(filter(str.isprintable, found[0])) if found else ""


def _comparable(text: str) -> str:
    """Make case, spaces and kinds of dash equal."""
    dashed = "".join("-" if _is_dash(character) else character for character in text)
    return re.sub(r" ?- ?", "-", " ".join(dashed.split())).casefold()


def _is_dash(character: str) -> bool:
    return unicodedata.category(character) == "Pd" or character == "\N{MINUS SIGN}"
