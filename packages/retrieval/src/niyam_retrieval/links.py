"""Finds the references and the defined terms in a Direction (COR-15, COR-16).

A reference becomes a link only if it names a numbered paragraph of the same Direction that exists.
Anything else, such as "clause (i) above" or "paragraph 7 of the Order", is recorded without a
target. We never guess one.
"""

import re
from collections.abc import Collection, Iterable, Iterator, Sequence

from niyam_corpus.parse import Node
from niyam_corpus.pieces import Link, LinkKind
from niyam_corpus.release import content_sha256
from niyam_corpus.versions import Snapshot, Version

_ITEM = r"\((?:\d{1,2}[A-Z]?|[ivxl]+[a-z]?|[a-z]{1,2})\)"
_NUMBER = rf"\d{{1,3}}[A-Z]?(?:\s?{_ITEM})*"
_JOIN = r"\s*(?:,\s*(?:and|or)|,|and|or|to|&|/)\s*"
_ITEMS = rf"{_ITEM}(?:{_JOIN}{_ITEM})*"
_LEVEL = r"(?:sub-?\s?paragraph|sub-?\s?clause|clause|item)s?"
_REFERENCE = re.compile(
    rf"(?P<levels>(?:\b{_LEVEL}\s+{_ITEMS}\s+of\s+(?:the\s+)?)*)"
    rf"\bparagraphs?\s+(?P<numbers>{_NUMBER}(?:{_JOIN}(?:paragraphs?\s+)?{_NUMBER})*)"
    r"(?P<other>\s*of\s+(?!(?:these|this|the)\s+directions?\b|chapter\b)(?:the\s+)?(?:aforementioned\s+)?\w+)?",
    re.IGNORECASE,
)
_RELATIVE = re.compile(
    rf"\b{_LEVEL}\s+{_ITEMS}(?!\s*of\s)|\b(?:chapter\s+[IVX]+|annex\s+[IVX]+)\s+of\s+these\s+directions?",
    re.IGNORECASE,
)
_WIDEST_RANGE = 40

_QUOTE = "'\N{LEFT SINGLE QUOTATION MARK}\N{RIGHT SINGLE QUOTATION MARK}\""
_QUOTE += "\N{LEFT DOUBLE QUOTATION MARK}\N{RIGHT DOUBLE QUOTATION MARK}"


def _quoted(name: str) -> str:
    """A term in quotes, and maybe its short form in brackets."""
    return (
        rf"[{_QUOTE}](?P<{name}>[^{_QUOTE}]{{2,70}})[{_QUOTE}]"
        rf"(?:\s*\((?P<{name}_short>[^()\s]{{2,12}})\))?"
    )


_TERM = re.compile(
    rf"(?:An?\s+|.*?unless the context otherwise requires,\s*)?{_quoted('one')}"
    rf"(?:\s+and\s+{_quoted('two')})?"
)
_PLAIN_TERM = re.compile(
    r"(?P<one>[A-Z][A-Za-z/ -]{2,60}?)(?:\s*\((?P<one_short>[A-Za-z]{2,12})\))?\s*(?::|$)"
)
_SHORT = re.compile(r"(.+?)\s*\(([^()\s]{2,12})\)$")
_LABEL = re.compile(r"\[?\s*(?:\d+[A-Z]?\.|\([^()\s]{1,6}\))\s*")


def find_links(snapshots: Iterable[Snapshot], versions: Iterable[Version]) -> tuple[Link, ...]:
    """Read the links of every version that we hold to be true now."""
    known: dict[tuple[str, str], list[Version]] = {}
    for version in versions:
        if version.known_to is None:
            known.setdefault((version.paragraph_id, version.text), []).append(version)
    ids = list(dict.fromkeys(name for name, _ in known))
    found: dict[Link, None] = {}
    for snapshot in snapshots:
        for node in snapshot.direction.tree.walk():
            if not node.id:
                continue
            for version in known.get((node.id, node.full_text()), ()):
                sha = content_sha256(version)
                for text in _own_texts(node):
                    for printed, target in references(text, node.id, ids):
                        found[Link(LinkKind.REFERENCE, node.id, sha, printed, target)] = None
                if any("definition" in heading.casefold() for heading in version.headings):
                    for term in defined_terms(node.text.exact):
                        found[Link(LinkKind.DEFINITION, node.id, sha, term, node.id)] = None
    return tuple(found)


def references(
    text: str, paragraph_id: str, ids: Sequence[str]
) -> Iterator[tuple[str, str | None]]:
    """Return each reference as it is printed, with its target if there is exactly one."""
    page = paragraph_id.partition("/")[0]
    exist = [name for name in ids if name.startswith(f"{page}/")]
    taken = []
    for match in _REFERENCE.finditer(text):
        taken.append(match.span())
        printed = " ".join(match[0].split())
        if match["other"]:
            yield printed, None
            continue
        targets = [f"{page}/{name}" for name in _numbers(match["numbers"])]
        for level in reversed(re.findall(rf"{_LEVEL}\s+({_ITEMS})", match["levels"], re.I)):
            targets = [inner for outer in targets[-1:] for inner in _items(level, outer, exist)]
        for target in targets:
            yield printed, target if target in exist else None
    for match in _RELATIVE.finditer(text):
        if not any(start <= match.start() < end for start, end in taken):
            yield " ".join(match[0].split()), None


def _numbers(printed: str) -> Iterator[str]:
    """Read "5(1), 23 and 26 to 28"."""
    last, joined = "", ""
    for part in re.finditer(rf"({_JOIN}(?:paragraphs?\s+)?)?({_NUMBER})", printed, re.I):
        joined = (part[1] or "").split()[0].strip(",").casefold() if part[1] else ""
        number = re.sub(r"\s", "", part[2])
        if (
            joined == "to"
            and last.isdigit()
            and number.isdigit()
            and int(number) - int(last) <= _WIDEST_RANGE
        ):
            yield from map(str, range(int(last) + 1, int(number)))
        yield number
        last = number


def _items(printed: str, outer: str, exist: Sequence[str]) -> Iterator[str]:
    """Read "(1) and (3)" or "(i) to (v)" inside one paragraph."""
    last = ""
    for part in re.finditer(rf"({_JOIN})?({_ITEM})", printed, re.I):
        name = outer + part[2]
        if part[1] and part[1].strip().casefold() == "to" and last in exist and name in exist:
            siblings = [one for one in exist if one.rpartition("(")[0] == outer]
            yield from siblings[siblings.index(last) + 1 : siblings.index(name)]
        yield name
        last = name


def defined_terms(text: str) -> list[str]:
    """Return the terms that a part of the definitions explains, and their short forms."""
    label = _LABEL.match(text)
    text = text[label.end() :] if label else text
    match = _TERM.match(text) or _PLAIN_TERM.match(text)
    if not match:
        return []
    found = []
    for name in ("one", "two"):
        term = match.groupdict().get(name)
        if not term:
            continue
        inside = _SHORT.match(term.strip())
        found += [inside[1], inside[2]] if inside else [term.strip()]
        if short := match.groupdict().get(f"{name}_short"):
            found.append(short)
    return list(dict.fromkeys(found))


def term_pattern(term: str) -> re.Pattern[str]:
    """Find a term as whole words, in the singular or the plural."""
    stem = re.escape(term.removesuffix("s"))
    # A term in capitals, such as RE, is only itself in capitals.
    flags = 0 if term.removesuffix("s").isupper() else re.IGNORECASE
    return re.compile(rf"(?<!\w){stem}s?(?!\w)", flags)


def _own_texts(node: Node) -> Iterator[str]:
    """The texts of this part that belong to no numbered part inside it."""
    yield from (text.exact for text in node.texts())
    for child in node.children:
        if not child.id:
            yield from _own_texts(child)


def unresolved(links: Collection[Link]) -> list[Link]:
    """List the references without a target, for the review."""
    return [link for link in links if link.target_id is None]
