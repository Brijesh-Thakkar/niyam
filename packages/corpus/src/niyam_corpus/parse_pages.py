"""Parses every page that we keep: `make parse` (COR-10 to COR-13).

The paragraphs, the leftovers and the text outside the Direction go to data/parsed/, which git
ignores. Only counts, IDs, hashes and percentages go to results/ and to the screen (LAW-04).
"""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from niyam_corpus.originals import Entry, Originals, StoreError
from niyam_corpus.pages import PAGES
from niyam_corpus.parse import Direction, Footnote, Kind, Node, ParseError, Text, parse
from niyam_corpus.proof import LEAST_COVERAGE, PageWords, Proof, page_words, prove

REPO = Path(__file__).resolve().parents[4]
_COLUMNS = (
    "Page",
    "Paragraphs",
    "Numbered parts",
    "Words",
    "Coverage",
    "Footnotes",
    "Tables",
    "Problems",
)


def run(store: Originals, private: Path, report: Path) -> int:
    """Parse the newest original of each page. Return 0 only if every page reaches the limit."""
    try:
        newest = {entry.page: entry for entry in store.entries()}
        originals = {name: store.read(newest[name].sha256) for name in PAGES if name in newest}
    except StoreError as error:
        print(f"PROBLEM: {error}")
        return 1

    pages: dict[str, dict[str, Any]] = {}
    print(f"| {' | '.join(_COLUMNS)} |\n|{' --- |' * len(_COLUMNS)}")
    for name, body in originals.items():
        entry = newest[name]
        try:
            direction = parse(name, body, entry.charset)
            words = page_words(body, entry.charset)
        except (ParseError, ValueError) as error:
            why = "a wrong character" if isinstance(error, UnicodeError) else str(error)
            pages[name] = {"original_sha256": entry.sha256, "failed": why}
            print(f"| {name} | FAILED: {why} |")
            continue
        proof = prove(words.inside, direction.words())
        parsed_sha256 = _write_private(private / name, direction, words, proof)
        pages[name] = _summary(entry, direction, words, proof, parsed_sha256)
        _print_row(name, pages[name])

    missing = [name for name in PAGES if name not in originals]
    report.parent.mkdir(parents=True, exist_ok=True)
    _write_json(
        report,
        {
            "what_this_is": "How much of each page the parser kept. Counts, IDs and hashes only.",
            "least_coverage_percent": LEAST_COVERAGE * 100,
            "outside_the_direction": (
                "Everything that isn't in the one table of class td: menus, search, the row with "
                "the title and the PDF, and the archive"
            ),
            "pages": pages,
            "not_stored": missing,
        },
    )
    print()
    for name, page in pages.items():
        for problem in page.get("problems", []):
            print(f"PROBLEM in {name}: {problem['what']}: {problem['where']}")
    for name in missing:
        print(f"NOT STORED: {name}")
    failed = [name for name, page in pages.items() if not page.get("is_enough")]
    print(f"BELOW {LEAST_COVERAGE:.1%}: {', '.join(failed)}" if failed else "Every page is enough.")
    return 1 if failed or missing else 0


def _summary(
    entry: Entry, direction: Direction, words: PageWords, proof: Proof, parsed_sha256: str
) -> dict[str, Any]:
    nodes = list(direction.tree.walk())
    kinds = Counter(node.kind.value for node in nodes)
    tables = [node.table for node in nodes if node.table]
    return {
        "original_sha256": entry.sha256,
        "parsed_sha256": parsed_sha256,
        "is_enough": proof.is_enough,
        # Cut, not rounded, so that 99.499 can't look like 99.5.
        "coverage_percent": int(proof.coverage * 100_000) / 1_000,
        "words": proof.words,
        "words_kept": proof.kept,
        "leftovers": len(proof.leftovers),
        "extra_words": proof.extra,
        "words_outside": len(words.before) + len(words.after),
        "paragraphs": kinds[Kind.PARAGRAPH],
        "numbered_parts": sum(1 for node in nodes if node.id),
        "kinds": dict(sorted(kinds.items())),
        "footnotes": len(direction.footnotes),
        "amendment_footnotes": sum(1 for note in direction.footnotes if note.amendment),
        "tables": len(tables),
        "tables_without_headings": sum(1 for table in tables if not table.heading_rows),
        "list_items_without_a_printed_number": sum(
            1 for node in nodes if node.list_style not in {"", "bullet"}
        ),
        "problems": [{"what": p.what, "where": p.where} for p in direction.problems],
    }


def _print_row(name: str, page: dict[str, Any]) -> None:
    cells = (
        name,
        page["paragraphs"],
        page["numbered_parts"],
        f"{page['words']:,}",
        f"{page['coverage_percent']:.3f}%",
        page["footnotes"],
        page["tables"],
        len(page["problems"]),
    )
    print(f"| {' | '.join(map(str, cells))} |", flush=True)


def _write_private(folder: Path, direction: Direction, words: PageWords, proof: Proof) -> str:
    """Write what a person has to look at. Return the SHA-256 of the parsed Direction."""
    folder.mkdir(parents=True, exist_ok=True)
    parsed = {
        "page": direction.page,
        "tree": _node(direction.tree),
        "footnotes": [_footnote(note) for note in direction.footnotes],
    }
    _write_json(folder / "paragraphs.json", parsed)
    leftovers = [{"after_words": left.position, "words": left.words} for left in proof.leftovers]
    _write_json(folder / "leftovers.json", leftovers)
    outside = {"before": " ".join(words.before), "after": " ".join(words.after)}
    _write_json(folder / "excluded.json", outside)
    return hashlib.sha256((folder / "paragraphs.json").read_bytes()).hexdigest()


def _node(node: Node) -> dict[str, Any]:
    found: dict[str, Any] = {"kind": node.kind.value}
    if node.id:
        found["id"] = node.id
    if node.label:
        found["label"] = node.label
    if node.after:
        found["after"] = node.after.value
    if node.list_style:
        found["list_style"] = node.list_style
    if node.table:
        found["heading_rows"] = node.table.heading_rows
        found["rows"] = [
            [{**_text(c.text), "colspan": c.colspan, "rowspan": c.rowspan} for c in row]
            for row in node.table.rows
        ]
    elif node.text.exact:
        found |= _text(node.text)
    if node.kind is Kind.PARAGRAPH:
        found["full_text"] = node.full_text()
    if node.children:
        found["children"] = [_node(child) for child in node.children]
    return found


def _text(text: Text) -> dict[str, Any]:
    found: dict[str, Any] = {"exact": text.exact, "search": text.search}
    if text.markers:
        found["markers"] = [{"offset": m.offset, "footnote": m.footnote} for m in text.markers]
    return found


def _footnote(note: Footnote) -> dict[str, Any]:
    amendment = note.amendment
    return {
        "key": note.key,
        "number": note.number,
        "nodes": note.nodes,
        "exact": note.text.exact,
        "change": note.change,
        "effective": note.effective,
        "amendment": {"title": amendment[0], "address": amendment[1]} if amendment else None,
        "links": [{"title": title, "address": address} for title, address in note.links],
    }


def _write_json(path: Path, content: object) -> None:
    text = json.dumps(content, ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    """Parse the real store."""
    data = REPO / "data"
    report = REPO / "results" / "v0.1" / "parse.json"
    return run(Originals(data / "originals"), data / "parsed", report)


if __name__ == "__main__":
    sys.exit(main())
