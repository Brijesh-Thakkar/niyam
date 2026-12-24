"""Tests for `make parse`. Every page here is invented."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from invented_page import START, marker, note, p, page, table
from local_rbi import NOW
from niyam_corpus import parse_pages
from niyam_corpus.originals import Originals
from niyam_corpus.pages import PAGES
from niyam_corpus.parse import Direction
from niyam_corpus.parse_pages import run

SECRET = "zebra"  # noqa: S105 - a word of the pages, which may only go to data/
LINK = f"<a href='https://www.rbi.org.in/x?Id=1'>The {SECRET} Amendment</a>"
BODY = (
    p(f"1. The {marker(1)}{SECRET}", "(1) One", "(i) \N{RUPEE SIGN}5", "Provided that", "3. x")
    + table(["Kind", "Days"], ["Old", "7"])
    + "<ol type='i'><li>One</li></ol>"
)
NOTES = note(1, f"Inserted with effect from June 5, 2026 vide {LINK}")


def original(name: str, body: str = BODY, extra: str = "") -> bytes:
    kept = PAGES[name]
    title = f"Reserve Bank of India ({kept.entity} - {kept.topic}) Directions, {name[-4:]}"
    return page(body, start=f"<p>{title}</p>{START}", notes=NOTES).replace(
        b"</body>", f"{extra}</body>".encode()
    )


@pytest.fixture
def store(tmp_path: Path) -> Originals:
    store = Originals(tmp_path / "originals")
    for name, kept in PAGES.items():
        store.add_by_hand(kept, original(name), NOW)
    return store


def start(store: Originals, folder: Path) -> tuple[int, dict[str, Any]]:
    code = run(store, folder / "parsed", folder / "results" / "parse.json")
    return code, json.loads((folder / "results" / "parse.json").read_text())


def test_the_text_goes_to_the_private_folder(store: Originals, tmp_path: Path) -> None:
    code, _ = start(store, tmp_path)

    assert code == 0
    folder = tmp_path / "parsed" / "cb-kyc-2025"
    parsed = json.loads((folder / "paragraphs.json").read_text())
    paragraph = parsed["tree"]["children"][1]["children"][0]["children"][0]
    assert paragraph["id"] == "cb-kyc-2025/1"
    assert paragraph["exact"] == f"1. The {SECRET}"
    assert paragraph["search"] == f"1. the {SECRET}"
    assert paragraph["full_text"].splitlines()[-1] == "Provided that"
    assert paragraph["markers"] == [{"offset": 7, "footnote": "F1"}]
    (footnote,) = parsed["footnotes"]
    assert footnote["nodes"] == ["cb-kyc-2025/1"]
    assert footnote["effective"] == "June 5, 2026"
    assert footnote["amendment"]["address"] == "https://www.rbi.org.in/x?Id=1"
    assert json.loads((folder / "leftovers.json").read_text()) == []
    assert json.loads((folder / "excluded.json").read_text())["after"] == "Archives 2024"


def test_the_report_and_the_screen_have_no_text(
    store: Originals, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    _, report = start(store, tmp_path)

    summary = report["pages"]["cb-kyc-2025"]
    assert list(report["pages"]) == list(PAGES)
    assert (summary["paragraphs"], summary["numbered_parts"]) == (2, 4)
    assert (summary["tables"], summary["tables_without_headings"]) == (2, 0)
    assert (summary["footnotes"], summary["amendment_footnotes"]) == (1, 1)
    assert summary["list_items_without_a_printed_number"] == 1
    assert (summary["coverage_percent"], summary["leftovers"]) == (100, 0)
    assert summary["original_sha256"] == store.entries()[0].sha256
    assert summary["problems"] == [
        {"what": "a gap in the numbers before", "where": "cb-kyc-2025/3"}
    ]
    out, err = capfd.readouterr()
    assert "PROBLEM in cb-kyc-2025: a gap in the numbers before: cb-kyc-2025/3" in out
    assert "Every page is enough." in out
    assert SECRET not in out + err + json.dumps(report)


def test_the_same_originals_give_the_same_report(store: Originals, tmp_path: Path) -> None:
    assert start(store, tmp_path) == start(store, tmp_path)


def test_the_newest_original_is_parsed(store: Originals, tmp_path: Path) -> None:
    newer = p("1. x", "2. x", "3. x")
    store.add_by_hand(PAGES["cb-kyc-2025"], original("cb-kyc-2025", newer), NOW)

    assert start(store, tmp_path)[1]["pages"]["cb-kyc-2025"]["paragraphs"] == 3


def test_lost_words_fail_and_are_listed(
    store: Originals,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whole = Direction.words

    def without_one(self: Direction) -> list[str]:
        words = whole(self)
        if self.page == "sfb-kyc-2025":
            words.remove(SECRET)
        return words

    monkeypatch.setattr(Direction, "words", without_one)

    code, report = start(store, tmp_path)

    assert code == 1
    assert not report["pages"]["sfb-kyc-2025"]["is_enough"]
    leftovers = (tmp_path / "parsed" / "sfb-kyc-2025" / "leftovers.json").read_text()
    assert json.loads(leftovers)[0]["words"] == [SECRET]
    out = capfd.readouterr().out
    assert "BELOW 99.5%: sfb-kyc-2025" in out
    assert SECRET not in out


def test_a_page_that_cannot_be_parsed_fails_and_the_others_go_on(
    store: Originals, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    twice = original("sfb-kyc-2025", extra="<table class='td'><tr><td>x</td></tr></table>")
    store.add_by_hand(PAGES["sfb-kyc-2025"], twice, NOW)
    broken = original("ucb-kyc-2025").replace(b"Days", b"\xff")
    store.add_by_hand(PAGES["ucb-kyc-2025"], broken, NOW)

    code, report = start(store, tmp_path)

    assert code == 1
    assert "exactly once" in report["pages"]["sfb-kyc-2025"]["failed"]
    assert report["pages"]["ucb-kyc-2025"]["failed"] == "a wrong character"
    assert report["pages"]["nbfc-kyc-2025"]["is_enough"]
    assert "BELOW 99.5%: sfb-kyc-2025, ucb-kyc-2025" in capfd.readouterr().out


def test_a_missing_page_or_a_damaged_store_fails(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    store = Originals(tmp_path / "originals")
    entry, _ = store.add_by_hand(PAGES["cb-kyc-2025"], original("cb-kyc-2025"), NOW)

    assert start(store, tmp_path)[0] == 1
    assert "NOT STORED: cb-irac-2026" in capfd.readouterr().out

    (tmp_path / "originals" / entry.sha256).unlink()

    assert start(store, tmp_path)[0] == 1
    assert "is missing" in capfd.readouterr().out


def test_make_has_the_command_and_uses_the_private_folder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folders: list[tuple[Path, Path]] = []

    def record(_: Originals, private: Path, report: Path) -> int:
        folders.append((private, report))
        return 0

    monkeypatch.setattr(parse_pages, "run", record)

    assert parse_pages.main() == 0
    repo = Path(__file__).resolve().parents[3]
    assert folders == [(repo / "data" / "parsed", repo / "results" / "v0.1" / "parse.json")]
    makefile = (repo / "Makefile").read_text()
    assert re.search(
        r"^parse:.*\n\t@\$\(RUN\) python -m niyam_corpus\.parse_pages$", makefile, re.MULTILINE
    )
