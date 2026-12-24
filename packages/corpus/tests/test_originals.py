"""Tests for the private store of originals (COR-03). Every page here is invented."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from local_rbi import NOW
from niyam_corpus.fetch import Download
from niyam_corpus.originals import BY_HAND, FETCHED, NotStoredError, Originals, StoreError
from niyam_corpus.pages import PAGES

PAGE = PAGES["cb-kyc-2025"]
TITLE = "Reserve Bank of India (Commercial Banks - Know Your Customer) Directions, 2025"
BODY = f"<h1>{TITLE}</h1><p>Two books at a time.</p>".encode()


def download(body: bytes = BODY, status: int = 200) -> Download:
    return Download(
        status=status,
        address=f"{PAGE.address}&final=1",
        content_type="text/html",
        charset="utf-8",
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
        fetched_at=NOW,
        seconds=1.5,
        body=body,
    )


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "data" / "originals"


@pytest.fixture
def store(folder: Path) -> Originals:
    return Originals(folder)


def files(folder: Path) -> set[str]:
    return {path.name for path in folder.iterdir()} if folder.exists() else set()


def test_a_fetched_page_is_stored_unchanged_with_everything_about_it(
    store: Originals, folder: Path
) -> None:
    body = BODY + b"\r\n\xff\x00"

    entry, is_new = store.add_fetched(PAGE, download(body))

    sha256 = hashlib.sha256(body).hexdigest()
    assert is_new
    assert (folder / sha256).read_bytes() == body
    assert store.read(sha256) == body
    assert store.entries() == [entry]
    assert [json.loads(line) for line in (folder / "index.jsonl").read_text().splitlines()] == [
        {
            "page": "cb-kyc-2025",
            "address": PAGE.address,
            "final_address": f"{PAGE.address}&final=1",
            "how": FETCHED,
            "at": "2026-12-23T06:30:00+00:00",
            "status": 200,
            "content_type": "text/html",
            "charset": "utf-8",
            "size": len(body),
            "sha256": sha256,
        }
    ]
    assert files(folder) == {sha256, "index.jsonl"}


def test_a_page_saved_by_hand_has_no_status_or_final_address(store: Originals) -> None:
    entry, is_new = store.add_by_hand(PAGE, BODY, NOW)

    assert is_new
    assert (entry.how, entry.status, entry.final_address) == (BY_HAND, None, None)
    assert (entry.address, entry.content_type, entry.charset) == (
        PAGE.address,
        "text/html",
        "utf-8",
    )
    assert store.read(entry.sha256) == BODY


@pytest.mark.parametrize(
    ("start", "charset"),
    [
        (b"", "utf-8"),
        (b"\xef\xbb\xbf<meta charset='latin-1'>", "utf-8"),
        (b'<META CHARSET="Windows-1252">', "windows-1252"),
        (b"<meta http-equiv=a content='text/html; charset=iso-8859-1'>", "iso-8859-1"),
    ],
)
def test_the_charset_of_a_saved_page_comes_from_the_page(
    store: Originals, start: bytes, charset: str
) -> None:
    assert store.add_by_hand(PAGE, start + BODY, NOW)[0].charset == charset


def test_the_same_body_twice_is_one_file_and_two_lines(store: Originals, folder: Path) -> None:
    first, _ = store.add_fetched(PAGE, download())
    before = (folder / "index.jsonl").read_bytes()
    second, is_new = store.add_by_hand(PAGE, BODY, NOW)

    assert not is_new
    assert store.entries() == [first, second]
    assert (folder / "index.jsonl").read_bytes().startswith(before)
    assert files(folder) == {first.sha256, "index.jsonl"}


def test_a_page_that_changed_is_stored_next_to_the_old_one(store: Originals) -> None:
    old, _ = store.add_fetched(PAGE, download())
    new, is_new = store.add_fetched(PAGE, download(BODY + b"<p>Three books.</p>"))

    assert is_new
    assert store.read(old.sha256) == BODY
    assert store.read(new.sha256) == BODY + b"<p>Three books.</p>"


@pytest.mark.parametrize(
    ("page", "why"),
    [
        (download(status=404), "status 404"),
        (download(BODY.replace(b"Commercial", b"Small Finance")), "wrong title"),
        (download(b"<p>Two books.</p>"), "no title of a Direction"),
        (download(b"<title>Request Rejected</title>" + BODY), "a block page"),
        (replace(download(), content_type="application/pdf"), "unexpected content type"),
        (replace(download(), sha256="0" * 64), "the hash is wrong"),
    ],
)
def test_a_page_that_is_not_right_is_not_stored(
    store: Originals, folder: Path, page: Download, why: str
) -> None:
    with pytest.raises(NotStoredError, match=why):
        store.add_fetched(PAGE, page)

    assert files(folder) == set()


def test_a_saved_page_passes_the_same_checks(store: Originals, folder: Path) -> None:
    for body in (b"<p>Two books.</p>", b"<title>Request Rejected</title>" + BODY):
        with pytest.raises(NotStoredError):
            store.add_by_hand(PAGE, body, NOW)

    assert files(folder) == set()


def test_a_stored_file_that_changed_is_noticed_and_never_overwritten(
    store: Originals, folder: Path
) -> None:
    entry, _ = store.add_fetched(PAGE, download())
    assert store.problems() == []
    (folder / entry.sha256).chmod(0o600)
    (folder / entry.sha256).write_bytes(b"changed")

    with pytest.raises(StoreError, match="has changed"):
        store.read(entry.sha256)
    with pytest.raises(StoreError, match="has changed"):
        store.add_fetched(PAGE, download())

    assert (folder / entry.sha256).read_bytes() == b"changed"
    assert len(store.entries()) == 1
    assert store.problems() == [f"{entry.sha256} has changed"]


def test_missing_and_unknown_files_are_problems(store: Originals, folder: Path) -> None:
    entry, _ = store.add_fetched(PAGE, download())
    (folder / entry.sha256).unlink()
    (folder / "notes.txt").write_text("mine")

    assert store.problems() == [f"{entry.sha256} is missing", "notes.txt isn't in the index"]


def test_only_a_hash_can_be_read(store: Originals, folder: Path) -> None:
    folder.mkdir(parents=True)
    (folder.parent / "secret").write_text("x")

    with pytest.raises(StoreError, match="not a SHA-256"):
        store.read("../secret")


@pytest.mark.parametrize("line", ["{", "[]", "{}", '{"page": 1}\n', "\n"])
def test_a_damaged_index_stops_everything(store: Originals, folder: Path, line: str) -> None:
    store.add_fetched(PAGE, download())
    index = folder / "index.jsonl"
    index.write_text(index.read_text() + line)
    before = index.read_bytes()

    with pytest.raises(StoreError, match=r"line 2 of index\.jsonl is damaged"):
        store.entries()
    with pytest.raises(StoreError, match="damaged"):
        store.add_fetched(PAGE, download(BODY + b" "))

    assert index.read_bytes() == before
    assert len(files(folder)) == 2


def test_a_failed_write_leaves_nothing_behind(
    store: Originals, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("niyam_corpus.originals.os.fsync", fail)

    with pytest.raises(OSError, match="disk full"):
        store.add_fetched(PAGE, download())

    assert files(folder) == set()


def test_an_empty_store_has_no_entries_and_no_problems(store: Originals, folder: Path) -> None:
    assert store.entries() == []
    assert store.problems() == []
    assert not folder.exists()
