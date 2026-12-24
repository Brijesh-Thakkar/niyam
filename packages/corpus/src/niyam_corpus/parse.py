"""Turns the page of a Direction into one tree of numbered paragraphs (COR-10 to COR-12).

RBI's page is a flat run of blocks in one table cell. Nothing says how deep a block is, so the tree
comes from the printed numbers. An ID is made of those numbers only, never of a position. Whatever
looks wrong becomes a problem in the report, and is never repaired. If RBI prints a number twice in
one list, neither item gets an ID.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Self

from lxml import html

from niyam_corpus.numbers import (
    Number,
    Printed,
    comes_after,
    item_number,
    paragraph_number,
    split_paragraph_label,
)

type _Element = Any  # lxml ships no types
_SPACE = " \t\r\n\f"
_CHAPTER = re.compile(r"cha\w{4,5}[\s-]*([ivxlc]+)\b", re.IGNORECASE)  # one page has "Chatper"
_SECTION = re.compile(r"\[?([A-Z])(?:\.(\d+)\.?|(\d+)\.|\.)(?=\s|$)")
_ANNEX = re.compile(
    r"(?:annex(?:ure)?|appendix|schedule)\b[\s-]*([ivxlc]+|\d+|[a-z])?(?![\w])", re.IGNORECASE
)
_SIGNATURE = re.compile(r"(?:General Manager|Executive Director|Governor)\b")
_SIGNATURE_WORDS = 20
_DATE = re.compile(
    r"(?:with effect from|w\.\s?e\.\s?f\.?)\s+"
    r"((?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{1,2},\s+\d{4})",
    re.IGNORECASE,
)
_CHANGE = re.compile(r"(Inserted|Substituted|Deleted|Added|Modified|Amended|Omitted)\b")
_BLOCKS = frozenset({"p", "table", "ul", "ol", "div", "h1", "h2", "h3", "h4", "h5", "h6", "hr"})


class ParseError(Exception):
    """The page doesn't have the structure that we know."""


class Kind(StrEnum):
    """What a node is."""

    DIRECTION = "direction"
    PREFACE = "preface"
    CHAPTER = "chapter"
    SECTION = "section"
    ANNEX = "annex"
    PARAGRAPH = "paragraph"
    SUB_PARAGRAPH = "sub-paragraph"
    ITEM = "item"
    HEADING = "heading"
    PROVISO = "proviso"
    EXPLANATION = "explanation"
    ILLUSTRATION = "illustration"
    NOTE = "note"
    TEXT = "text"
    LIST_ITEM = "list item"
    TABLE = "table"
    SIGNATURE = "signature"


_UNNUMBERED = (
    ("provided", Kind.PROVISO),
    ("explanation", Kind.EXPLANATION),
    ("illustration", Kind.ILLUSTRATION),
    ("note", Kind.NOTE),
)


@dataclass(frozen=True)
class Marker:
    """Where the marker of a footnote stood. It isn't part of the text."""

    offset: int
    footnote: str
    """The ID that the marker links to."""
    printed: str


@dataclass(frozen=True)
class Text:
    """The exact words, without markers. Spaces are as a browser shows them."""

    exact: str = ""
    markers: tuple[Marker, ...] = ()

    @property
    def search(self) -> str:
        """The same words in one spelling, for searching only. Never quote it (COR-11)."""
        return normalise(self.exact)

    def split(self, at: int) -> tuple[Self, Self]:
        """Cut in two. A marker at the cut belongs to the second part."""
        rest = self.exact[at:]
        gap = len(rest) - len(rest.lstrip(" "))
        first = tuple(marker for marker in self.markers if marker.offset < at)
        second = tuple(
            Marker(max(0, marker.offset - at - gap), marker.footnote, marker.printed)
            for marker in self.markers
            if marker.offset >= at
        )
        kind = type(self)
        return kind(self.exact[:at].rstrip(" "), first), kind(rest[gap:], second)

    def words(self) -> list[str]:
        """The words with the markers back in their places, for the proof (COR-13)."""
        pieces, last = [], 0
        for marker in self.markers:
            pieces += [self.exact[last : marker.offset], marker.printed]
            last = marker.offset
        return " ".join([*pieces, self.exact[last:]]).split()


@dataclass(frozen=True)
class Cell:
    """One cell of a table."""

    text: Text
    colspan: int = 1
    rowspan: int = 1


@dataclass(frozen=True)
class Table:
    """The rows as they are printed."""

    rows: tuple[tuple[Cell, ...], ...]
    heading_rows: int
    """How many rows at the top are headings. 0 if the page doesn't show any."""


@dataclass
class Node:
    """One part of the Direction."""

    kind: Kind
    text: Text = field(default_factory=Text)
    label: str = ""
    """The printed number, such as "42", "(iv)" or "F.1"."""
    id: str | None = None
    """Only for a numbered paragraph and what is numbered inside it, if no other has the number."""
    after: Kind | None = None
    """For the first item of a list that a proviso or other unnumbered text introduces."""
    list_style: str = ""
    """For a list item: how a browser would number it. The page has no number in its text."""
    table: Table | None = None
    children: list[Node] = field(default_factory=list)

    def walk(self) -> Iterator[Node]:
        """This node and everything under it, in the order of the page."""
        yield self
        for child in self.children:
            yield from child.walk()

    def full_text(self) -> str:
        """The exact words of this node and everything under it, one block on each line."""
        return "\n".join(filter(None, (node.own_text() for node in self.walk())))

    def own_text(self) -> str:
        """The exact words of this node alone. A table has a line for each row."""
        if self.table is None:
            return self.text.exact
        return "\n".join("\t".join(cell.text.exact for cell in row) for row in self.table.rows)

    def texts(self) -> list[Text]:
        """The text, or that of each cell."""
        if self.table is None:
            return [self.text]
        return [cell.text for row in self.table.rows for cell in row]


@dataclass(frozen=True)
class Footnote:
    """A footnote. An amendment gives the kind of change, its date and a link."""

    key: str
    """The ID in the page that the markers link to."""
    number: str
    text: Text
    change: str | None
    effective: str | None
    """The date as it is printed."""
    links: tuple[tuple[str, str], ...]
    """The words and the address of each link."""
    nodes: tuple[str, ...]
    """The IDs of what the markers stand in, or the kind and label of a heading."""

    @property
    def amendment(self) -> tuple[str, str] | None:
        """The linked amendment, if the footnote describes a change."""
        return self.links[0] if self.change and self.links else None


@dataclass(frozen=True)
class Problem:
    """Something for a person to look at. It never contains words of the page."""

    what: str
    where: str


@dataclass(frozen=True)
class Direction:
    """A parsed page."""

    page: str
    tree: Node
    footnotes: tuple[Footnote, ...]
    problems: tuple[Problem, ...]

    def words(self) -> list[str]:
        """Every word that was kept, in the order of the page."""
        found = [
            word for node in self.tree.walk() for text in node.texts() for word in text.words()
        ]
        for note in self.footnotes:
            found += [note.number, *note.text.words()]
        return found


def normalise(text: str) -> str:
    """Make case, spaces, quotes, dashes and forms of one character equal."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    return " ".join(_dashes(text).split()).casefold()


_QUOTES = str.maketrans(
    {
        "\N{LEFT SINGLE QUOTATION MARK}": "'",
        "\N{RIGHT SINGLE QUOTATION MARK}": "'",
        "\N{LEFT DOUBLE QUOTATION MARK}": '"',
        "\N{RIGHT DOUBLE QUOTATION MARK}": '"',
    }
)


def parse(page: str, body: bytes, charset: str = "utf-8") -> Direction:
    """Parse one page. ``page`` is its name, such as cb-kyc-2025, and starts every ID."""
    # Decoded here and strictly, so that a wrong character stops us instead of changing a word.
    source = body.decode(charset).removeprefix("\ufeff").encode()
    parser = html.HTMLParser(
        encoding="utf-8", no_network=True, remove_comments=True, remove_pis=True
    )
    cell = _direction_cell(html.document_fromstring(source, parser=parser))
    return _Builder(page, _contents(cell)).build(cell)


def _direction_cell(document: _Element) -> _Element:
    """Find the cell with the whole Direction: the only one in the table of class "td"."""
    cells = document.xpath("//table[@class='td']/tr/td | //table[@class='td']/tbody/tr/td")
    if len(cells) != 1:
        raise ParseError("the table with the Direction isn't there exactly once")
    return cells[0]


def _contents(cell: _Element) -> frozenset[str]:
    """The places that the table of contents links to. Each is a heading."""
    links = cell.xpath(".//table//a[not(ancestor::sup)][starts-with(@href, '#')]/@href")
    return frozenset(str(link)[1:] for link in links)


@dataclass
class _Level:
    """An open list: its last number, and the node with that number."""

    number: Number
    node: Node


class _Builder:
    def __init__(self, page: str, contents: frozenset[str]) -> None:
        self._page = page
        self._contents = contents
        self._root = Node(Kind.DIRECTION)
        self._chapter = self._root
        self._sections: list[Node] = []
        self._annex = ""
        self._paragraph: Node | None = None
        self._levels: list[_Level] = []
        self._after: Kind | None = None
        self._problems: list[Problem] = []
        self._footnotes: list[Footnote] = []

    def build(self, cell: _Element) -> Direction:
        blocks = list(_blocks(cell))
        start = next((i for i, block in enumerate(blocks) if self._starts_the_body(block)), None)
        if start is None:
            raise ParseError("no chapter and no numbered paragraph")
        preface = Node(Kind.PREFACE)
        self._root.children.append(preface)
        for block in blocks[:start]:
            preface.children.append(_plain_node(block))
        for at in range(start, len(blocks)):
            self._add(blocks, at)
        self._check_ids()
        self._check_footnotes()
        self._check_media(cell)
        return Direction(self._page, self._root, tuple(self._footnotes), tuple(self._problems))

    def _starts_the_body(self, block: _Block) -> bool:
        if block.table is not None:
            return False
        is_chapter = self._is_heading(block) and _CHAPTER.match(_dashes(block.text.exact))
        return bool(is_chapter or paragraph_number(block.text.exact))

    def _is_heading(self, block: _Block) -> bool:
        return block.is_bold or bool(block.anchors & self._contents)

    def _add(self, blocks: Sequence[_Block], at: int) -> None:
        block = blocks[at]
        exact = block.text.exact
        if block.is_footnote:
            self._add_footnote(block)
        elif block.table is not None or block.is_list_item:
            self._add_unnumbered(blocks, at)
        elif printed := paragraph_number(exact):
            self._add_paragraph(printed, block.text, _later_numbers(blocks, at))
        elif self._is_heading(block) and not item_number(exact):
            self._add_heading(block)
        elif block.has_break and _is_signature(exact):
            self._close_paragraph()
            self._chapter = self._root
            self._sections = []
            self._root.children.append(Node(Kind.SIGNATURE, block.text))
        elif item := item_number(exact):
            self._add_item(item, block.text, _later_numbers(blocks, at))
        else:
            self._add_unnumbered(blocks, at)

    # Headings

    def _add_heading(self, block: _Block) -> None:
        self._close_paragraph()
        exact = _dashes(block.text.exact)
        if annex := _ANNEX.match(exact):
            self._annex = f"annex-{annex[1].upper()}" if annex[1] else "annex"
            self._chapter = Node(Kind.ANNEX, block.text, label=annex[1] or "")
            self._chapter.id = f"{self._page}/{self._annex}"
            self._root.children.append(self._chapter)
            self._sections = []
        elif chapter := _CHAPTER.match(exact):
            self._chapter = Node(Kind.CHAPTER, block.text, label=chapter[1].upper())
            self._root.children.append(self._chapter)
            self._sections = []
        else:
            found = _SECTION.match(exact)
            number = (found[2] or found[3]) if found else None
            label = f"{found[1]}.{number}" if found and number else found[1] if found else ""
            node = Node(Kind.SECTION, block.text, label=label)
            letter, parent = label[:1], self._sections[:1]
            if not label:  # a heading without a letter sits in the current section
                self._sections = [s for s in self._sections if s.label]
            elif number and parent and parent[0].label == letter:
                self._sections = parent
            else:
                self._sections = []
            self._host().children.append(node)
            self._sections.append(node)

    def _host(self) -> Node:
        return self._sections[-1] if self._sections else self._chapter

    def _close_paragraph(self) -> None:
        self._paragraph = None
        self._levels = []
        self._after = None

    # Numbers

    def _add_paragraph(self, printed: Printed, text: Text, later: Sequence[Printed]) -> None:
        self._close_paragraph()
        prefix = f"{self._page}/{self._annex}/" if self._annex else f"{self._page}/"
        node = Node(Kind.PARAGRAPH, label=printed.label, id=prefix + printed.label)
        self._host().children.append(node)
        self._paragraph = node
        self._take_text(node, text, printed.end, later)

    def _take_text(self, node: Node, text: Text, end: int, later: Sequence[Printed]) -> None:
        """Give a node its text. One block can start two nodes: "45. (1) In a"."""
        start = end + (text.exact[end : end + 1] == " ")
        item = item_number(text.exact, start)
        if not (item and any(number.is_first for number in item.readings)):
            start = self._list_after_a_title(text.exact, end, later)
        node.text, rest = text.split(start) if start else (text, None)
        if rest and (item := item_number(rest.exact)):
            self._add_item(item, rest, later)

    def _list_after_a_title(self, exact: str, end: int, later: Sequence[Printed]) -> int:
        """Find the list in "(1) Case: (i) One", if the next blocks go on with (ii).

        If they don't, "(i)" belongs to the sentence and gets no ID.
        """
        for colon in re.finditer(r":\s+(?=\()", exact[end:]):
            at = end + colon.end()
            item = item_number(exact, at)
            first = next((n for n in item.readings if n.is_first), None) if item else None
            if first and self._continued([*self._open_numbers(), first], later) == first:
                return at
        return 0

    def _open_numbers(self) -> list[Number]:
        return [level.number for level in self._levels]

    def _add_item(self, printed: Printed, text: Text, later: Sequence[Printed]) -> None:
        depth, number = self._place(printed, later)
        parent = self._levels[depth - 1].node if depth else self._paragraph
        kind = Kind.SUB_PARAGRAPH if depth == 0 else Kind.ITEM
        node = Node(kind, label=printed.label)
        if parent is None:
            self._problem("a number outside a paragraph", printed.label)
            self._host().children.append(node)
            node.text = text
            return
        node.id = f"{parent.id}{printed.label}"
        if depth == len(self._levels):
            node.after = self._after
        self._after = None
        parent.children.append(node)
        self._levels = [*self._levels[:depth], _Level(number, node)]
        self._take_text(node, text, printed.end, later)

    def _place(self, printed: Printed, later: Sequence[Printed]) -> tuple[int, Number]:
        """Decide in which open list a number belongs, or that it starts a new one."""
        choices = [
            (depth, number)
            for depth in reversed(range(len(self._levels)))
            for number in printed.readings
            if number.follows(self._levels[depth].number)
        ]
        first = next((number for number in printed.readings if number.is_first), None)
        open_styles = {level.number.style for level in self._levels}
        if first and first.style not in open_styles:
            choices.append((len(self._levels), first))
        if len(choices) > 1:
            # "(i)" after "(h)": the next number shows whether it is a letter.
            following = later[0].readings if later else ()
            continued = [c for c in choices if any(n.follows(c[1]) for n in following)]
            if len(continued) == 1:
                return continued[0]
            self._problem("a number with two meanings", self._path(printed))
        if choices:
            return choices[0]
        return self._misplaced(printed)

    def _misplaced(self, printed: Printed) -> tuple[int, Number]:
        """No list expects this number. Report it, and take the nearest list of its style."""
        self._problem("a gap in the numbers before", self._path(printed))
        same = [
            (depth, number)
            for depth, level in enumerate(self._levels)
            for number in printed.readings
            if number.style == level.number.style
        ]
        if not same:
            return len(self._levels), printed.readings[0]
        return min(same, key=lambda c: abs(c[1].value - self._levels[c[0]].number.value))

    def _path(self, printed: Printed) -> str:
        parent = self._levels[-1].node if self._levels else self._paragraph
        return f"{parent.id if parent else self._page} {printed.label}"

    # Text without a number

    def _add_unnumbered(self, blocks: Sequence[_Block], at: int) -> None:
        node = _plain_node(blocks[at])
        if self._paragraph is None:
            self._host().children.append(node)
            return
        depth = self._continued_depth(_later_numbers(blocks, at))
        self._levels = self._levels[:depth]
        (self._levels[-1].node if self._levels else self._paragraph).children.append(node)
        if node.kind not in {Kind.LIST_ITEM, Kind.TABLE}:
            self._after = node.kind

    def _continued_depth(self, later: Sequence[Printed]) -> int:
        """Say how many of the open lists go on after a text without a number.

        Nothing on the page says whether "Provided that" belongs to item (6) or to the whole
        paragraph. If the list goes on, it is inside the item before it. If not, it goes to the
        whole paragraph, which is never wrong, only less exact.
        """
        numbers = self._open_numbers()
        found = self._continued(numbers, later)
        return numbers.index(found) + 1 if found else 0

    @staticmethod
    def _continued(numbers: Sequence[Number], later: Sequence[Printed]) -> Number | None:
        """Return the first of these open numbers that a later one follows.

        Lists that start in between are skipped.
        """
        fresh: list[Number] = []
        for printed in later:
            inner = [n for n in printed.readings if any(n.follows(last) for last in fresh)]
            if inner:
                fresh = [last for last in fresh if not inner[0].follows(last)] + inner
                continue
            for number in reversed(numbers):
                if any(n.follows(number) for n in printed.readings):
                    return number
            fresh += [number for number in printed.readings if number.is_first]
        return None

    # Footnotes

    def _add_footnote(self, block: _Block) -> None:
        found, exact = block.text, block.text.exact
        change, date = _CHANGE.match(exact), _DATE.search(exact)
        self._footnotes.append(
            Footnote(
                key=next(iter(sorted(block.anchors)), ""),
                number=block.footnote_number,
                text=found,
                change=change[1] if change else None,
                effective=date[1] if date else None,
                links=block.links,
                nodes=(),
            )
        )

    def _check_footnotes(self) -> None:
        places: dict[str, list[str]] = {}
        for node, name in _with_nearest_id(self._root, ""):
            for text in node.texts():
                for marker in text.markers:
                    places.setdefault(marker.footnote, []).append(name)
        keys = [note.key for note in self._footnotes]
        for key in sorted(places.keys() - set(keys)):
            self._problem("a marker without a footnote", key)
        for note in self._footnotes:
            if note.key not in places:
                self._problem("a footnote without a marker", note.number)
            if note.change and not (note.effective and note.links):
                self._problem("a change without a date or a link", f"footnote {note.number}")
        self._footnotes = [
            Footnote(
                note.key,
                note.number,
                note.text,
                note.change,
                note.effective,
                note.links,
                tuple(dict.fromkeys(places.get(note.key, []))),
            )
            for note in self._footnotes
        ]

    # Checks

    def _check_ids(self) -> None:
        nodes = [node for node in self._root.walk() if node.id]
        paragraphs = [(node, node.id) for node in nodes if node.kind is Kind.PARAGRAPH and node.id]
        for name, count in Counter(node.id for node in nodes).items():
            if count > 1:
                self._problem("the same ID more than once", str(name))
                for node in nodes:
                    if node.id == name:
                        # Nothing says which one is meant, so a citation stops at the part above.
                        for part in node.walk():
                            part.id = None
        lasts: dict[str, tuple[int, str]] = {}
        for paragraph, number_id in paragraphs:
            place = number_id.rpartition("/")[0]
            number = split_paragraph_label(paragraph.label)
            if not comes_after(number, lasts.get(place, (0, ""))):
                self._problem("a gap in the numbers before", number_id)
            lasts[place] = number

    def _check_media(self, cell: _Element) -> None:
        for _ in cell.iter("img", "svg", "object", "embed", "iframe"):
            self._problem("an image, whose words we can't read", self._page)
        for element in cell.iter("sup", "sub"):
            if not _is_marker(element) and element.getparent().get("class") != "footnote":
                self._problem("a raised or lowered text that isn't a marker", self._page)

    def _problem(self, what: str, where: str) -> None:
        self._problems.append(Problem(what, where))


# Reading the HTML


@dataclass(frozen=True)
class _Block:
    text: Text = field(default_factory=Text)
    is_bold: bool = False
    has_break: bool = False
    anchors: frozenset[str] = frozenset()
    is_footnote: bool = False
    footnote_number: str = ""
    links: tuple[tuple[str, str], ...] = ()
    is_list_item: bool = False
    list_style: str = ""
    table: Table | None = None


def _blocks(parent: _Element, list_style: str | None = None) -> Iterator[_Block]:
    """Read the blocks of an element in order, also the text that is in none."""
    loose = _Writer()
    loose.add(parent.text)
    for child in parent:
        if child.tag in _BLOCKS or child.tag == "li":
            yield from _loose_block(loose, list_style)
            loose = _Writer()
            yield from _block(child, list_style)
        else:
            loose.element(child)
        loose.add(child.tail)
    yield from _loose_block(loose, list_style)


def _loose_block(writer: _Writer, list_style: str | None) -> Iterator[_Block]:
    text = writer.text()
    if text.exact or text.markers:
        yield _Block(text, is_list_item=list_style is not None, list_style=list_style or "")


def _block(element: _Element, list_style: str | None) -> Iterator[_Block]:
    if element.tag == "table":
        yield _Block(table=_table(element))
    elif element.tag in {"ul", "ol"}:
        style = element.get("type", "1") if element.tag == "ol" else "bullet"
        yield from _blocks(element, style)
    elif element.tag in {"li", "div"}:
        yield from _blocks(element, list_style)
    elif element.tag != "hr":
        if any(child.tag in _BLOCKS for child in element):
            raise ParseError(f"a block inside <{element.tag}>")
        is_footnote = element.get("class") == "footnote"
        writer = _Writer(is_footnote=is_footnote)
        writer.inside(element)
        text = writer.text()
        if text.exact or text.markers:
            yield _Block(
                text,
                is_bold=element.get("class") == "head" or element.tag != "p",
                has_break=element.find(".//br") is not None,
                anchors=frozenset(map(str, element.xpath(".//a/@id | .//a/@name"))),
                is_footnote=is_footnote,
                footnote_number=writer.footnote_number,
                links=tuple(
                    (_plain_text(link), str(link.get("href")))
                    for link in element.xpath(".//a[@href]")
                    if not str(link.get("href")).startswith("#")
                )
                if is_footnote
                else (),
                is_list_item=list_style is not None,
                list_style=list_style or "",
            )


def _is_marker(element: _Element) -> bool:
    return element.tag == "sup" and _marker_link(element) is not None


def _marker_link(element: _Element) -> str | None:
    """A marker is a <sup> with a link inside the page, or in such a link."""
    links = element.xpath(".//a/@href | parent::a/@href")
    return next((str(link)[1:] for link in links if str(link).startswith("#")), None)


class _Writer:
    """Collects text as a browser shows it, and keeps the markers apart."""

    def __init__(self, *, is_footnote: bool = False) -> None:
        self._out = ""
        self._markers: list[Marker] = []
        self._is_footnote = is_footnote
        self.footnote_number = ""

    def add(self, text: str | None) -> None:
        for piece in re.split(f"([{_SPACE}]+)", text or ""):
            if not piece.strip(_SPACE):
                if piece and self._out and self._out[-1] not in " \n":
                    self._out += " "
            else:
                self._out += piece

    def inside(self, element: _Element) -> None:
        self.add(element.text)
        for child in element:
            self.element(child)
            self.add(child.tail)

    def element(self, element: _Element) -> None:
        if element.tag == "br":
            self._out = self._out.rstrip(" ") + "\n"
        elif element.tag in _BLOCKS or element.tag == "li":  # only in the cell of a table
            self._own_line()
            self.inside(element)
            self._own_line()
        elif element.tag == "sup" and self._is_footnote and not self.footnote_number:
            self.footnote_number = _plain_text(element)
        elif _is_marker(element):
            offset, link = len(self._out), _marker_link(element) or ""
            self._markers.append(Marker(offset, link, _plain_text(element)))
        elif element.tag not in {"script", "style"}:
            self.inside(element)

    def _own_line(self) -> None:
        self._out = self._out.rstrip(" ")
        if self._out and not self._out.endswith("\n"):
            self._out += "\n"

    def text(self) -> Text:
        start = len(self._out) - len(self._out.lstrip(" \n"))
        exact = self._out.strip(" \n")
        return Text(
            exact,
            tuple(
                Marker(min(max(0, m.offset - start), len(exact)), m.footnote, m.printed)
                for m in self._markers
            ),
        )


def _plain_text(element: _Element) -> str:
    return " ".join("".join(element.itertext()).split())


def _table(element: _Element) -> Table:
    rows: list[tuple[Cell, ...]] = []
    is_bold: list[bool] = []
    is_centred: list[bool] = []
    for row in element.xpath("./tr | ./thead/tr | ./tbody/tr | ./tfoot/tr"):
        cells = row.xpath("./td | ./th")
        if row.find(".//table") is not None:
            raise ParseError("a table inside a table")
        rows.append(tuple(_cell(cell) for cell in cells))
        full = [cell for cell in cells if _plain_text(cell)]
        is_bold.append(bool(full) and all(map(_is_bold_cell, full)))
        is_centred.append(bool(full) and all(cell.get("align") == "center" for cell in full))
    return Table(tuple(rows), _heading_rows(rows, is_bold, is_centred))


def _heading_rows(
    rows: Sequence[Sequence[Cell]], is_bold: Sequence[bool], is_centred: Sequence[bool]
) -> int:
    """Count the headings. The page marks them only by bold type, or by centring the first row."""
    if len(rows) < 2 or not (is_bold[0] or is_centred[0]):
        return 0
    has_groups = any(cell.colspan > 1 for cell in rows[0])
    count = 1
    while count < len(rows) and (is_bold[count] or (has_groups and count == 1 and is_centred[1])):
        count += 1
    return count if count < len(rows) else 0


def _cell(element: _Element) -> Cell:
    writer = _Writer()
    writer.inside(element)
    return Cell(writer.text(), _span(element, "colspan"), _span(element, "rowspan"))


def _span(element: _Element, name: str) -> int:
    value = str(element.get(name, "1")).strip()
    return int(value) if re.fullmatch(r"[1-9][0-9]{0,2}", value) else 1


def _is_bold_cell(element: _Element) -> bool:
    if element.tag == "th" or element.get("class") == "head":
        return True
    bold = element.xpath(".//span[@class='head'] | .//b | .//strong")
    return _plain_text(element) == " ".join(_plain_text(part) for part in bold)


# Deciding what a block is


def _dashes(text: str) -> str:
    return "".join("-" if _is_dash(character) else character for character in text)


def _is_dash(character: str) -> bool:
    return unicodedata.category(character) == "Pd" or character == "\N{MINUS SIGN}"


def _is_signature(exact: str) -> bool:
    return len(exact.split()) <= _SIGNATURE_WORDS and _SIGNATURE.search(exact) is not None


def _plain_node(block: _Block) -> Node:
    """Make a node for a block that has no number of its own."""
    if block.table is not None:
        return Node(Kind.TABLE, table=block.table)
    if block.is_list_item:
        return Node(Kind.LIST_ITEM, block.text, list_style=block.list_style)
    if block.is_bold:
        return Node(Kind.HEADING, block.text)
    start = block.text.exact.lstrip("[").lower()
    kinds = (kind for word, kind in _UNNUMBERED if re.match(rf"{word}\b", start))
    return Node(next(kinds, Kind.TEXT), block.text)


def _with_nearest_id(node: Node, above: str) -> Iterator[tuple[Node, str]]:
    """Walk the tree. What has no ID, such as a proviso or a table, gets that of its parent."""
    name = node.id or above or f"{node.kind.value} {node.label}".strip()
    yield node, name
    for child in node.children:
        yield from _with_nearest_id(child, name if node.id else "")


def _later_numbers(blocks: Sequence[_Block], at: int) -> list[Printed]:
    """Read the item numbers that follow in the same paragraph."""
    found = []
    for block in blocks[at + 1 :]:
        exact = block.text.exact
        if block.is_footnote or paragraph_number(exact):
            break
        item = None if block.is_list_item or block.table else item_number(exact)
        if item:
            found.append(item)
        elif block.is_bold:
            break
    return found
