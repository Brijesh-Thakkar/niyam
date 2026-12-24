"""Tests for `make fetch`, `make ingest` and `make originals`. Every page here is invented."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from local_rbi import NOW, Answer, FakeTime, Server, fetcher_for
from niyam_core.clock import FixedClock
from niyam_corpus import keep
from niyam_corpus.fetch import Fetcher
from niyam_corpus.keep import fetch, ingest, main, show
from niyam_corpus.originals import BY_HAND, FETCHED, Originals
from niyam_corpus.pages import PAGES, Page

SECRET = "zebra"  # noqa: S105 - a word of the pages, which must never be shown
CLOCK = FixedClock(NOW)
REPO = Path(__file__).resolve().parents[3]


def title(page: Page) -> str:
    year = page.name[-4:]
    return f"Reserve Bank of India ({page.entity} - {page.topic}) Directions, {year}"


def body(page: Page) -> bytes:
    return f"<h1>{title(page)}</h1><p>{SECRET}</p>".encode()


def at(name: str) -> str:
    return PAGES[name].address.removeprefix("https://")


@pytest.fixture
def server() -> Server:
    server = Server()
    server.answers |= {at(name): Answer(body(page)) for name, page in PAGES.items()}
    return server


@pytest.fixture
def fetcher(server: Server) -> Iterator[Fetcher]:
    with fetcher_for(server, FakeTime()) as fetcher:
        yield fetcher


@pytest.fixture
def store(tmp_path: Path) -> Originals:
    return Originals(tmp_path / "originals")


def rows(output: str) -> list[list[str]]:
    lines = [line for line in output.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]


class TestFetch:
    def test_all_pages_are_stored_once_in_order(
        self,
        fetcher: Fetcher,
        server: Server,
        store: Originals,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        assert fetch("all", store, fetcher) == 0

        assert server.pages() == [at(name) for name in PAGES]
        assert [(entry.page, entry.how) for entry in store.entries()] == [
            (name, FETCHED) for name in PAGES
        ]
        out, err = capfd.readouterr()
        assert rows(out) == [
            [name, "stored", title(page), f"{len(body(page)):,}"] for name, page in PAGES.items()
        ]
        assert SECRET not in out + err

    def test_only_the_named_pages_are_asked_for_and_none_twice(
        self, fetcher: Fetcher, server: Server, store: Originals
    ) -> None:
        assert fetch(" ucb-kyc-2025  cb-kyc-2025 ucb-kyc-2025", store, fetcher) == 0

        assert server.pages() == [at("ucb-kyc-2025"), at("cb-kyc-2025")]

    def test_the_same_body_again_is_said_to_be_there(
        self, fetcher: Fetcher, store: Originals, capfd: pytest.CaptureFixture[str]
    ) -> None:
        fetch("cb-kyc-2025", store, fetcher)
        capfd.readouterr()

        assert fetch("cb-kyc-2025", store, fetcher) == 0

        assert rows(capfd.readouterr().out)[0][1] == "already stored"
        assert len(store.entries()) == 2

    @pytest.mark.parametrize("names", ["cb-kyc-2025 no-such-page", "all cb-kyc-2025", "", " "])
    def test_an_unknown_name_stops_before_anything_is_asked(
        self,
        fetcher: Fetcher,
        server: Server,
        store: Originals,
        capfd: pytest.CaptureFixture[str],
        names: str,
    ) -> None:
        assert fetch(names, store, fetcher) == 2

        assert server.asked == []
        assert "nbfc-outsourcing-2025" in capfd.readouterr().out

    def test_a_page_that_is_not_right_fails_and_the_next_is_still_asked_for(
        self,
        fetcher: Fetcher,
        server: Server,
        store: Originals,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        names = ["cb-kyc-2025", "sfb-kyc-2025", "ucb-kyc-2025", "nbfc-kyc-2025"]
        server.answers[at(names[0])] = Answer(status=404)
        server.answers[at(names[1])] = Answer(body(PAGES["cb-irac-2025"]))
        server.answers[at(names[2])] = Answer(b"%PDF", content_type="application/pdf")

        assert fetch(" ".join(names), store, fetcher) == 1

        assert [row[1:3] for row in rows(capfd.readouterr().out)] == [
            ["FAILED: status 404", "-"],
            ["FAILED: wrong title", title(PAGES["cb-irac-2025"])],
            ["FAILED: unexpected content type", "-"],
            ["stored", title(PAGES["nbfc-kyc-2025"])],
        ]
        assert [entry.page for entry in store.entries()] == ["nbfc-kyc-2025"]

    @pytest.mark.parametrize(
        ("answer", "why"),
        [
            (Answer(b"<title>Request Rejected</title><p>Your support ID is 1</p>"), "a block page"),
            (Answer(status=403), "status 403"),
            (Answer(status=429, headers={"Retry-After": "3600"}), "status 429"),
        ],
    )
    def test_the_first_refusal_ends_the_run(
        self,
        fetcher: Fetcher,
        server: Server,
        store: Originals,
        capfd: pytest.CaptureFixture[str],
        answer: Answer,
        why: str,
    ) -> None:
        server.answers[at("sfb-kyc-2025")] = answer

        assert fetch("all", store, fetcher) == 1

        assert server.pages() == [at("cb-kyc-2025"), at("sfb-kyc-2025")]
        out = capfd.readouterr().out
        assert [row[1] for row in rows(out)] == [
            "stored",
            f"REFUSED: {why}",
            *["not tried"] * 8,
        ]
        assert "make ingest" in out
        assert ("come back after 2026-12-23 07:30 UTC" in out) == ("429" in why)
        assert len(store.entries()) == 1

    def test_a_damaged_store_stops_before_anything_is_asked(
        self,
        fetcher: Fetcher,
        server: Server,
        store: Originals,
        tmp_path: Path,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        (tmp_path / "originals").mkdir()
        (tmp_path / "originals" / "index.jsonl").write_text("{")

        assert fetch("all", store, fetcher) == 1

        assert server.asked == []
        assert "line 1 of index.jsonl is damaged" in capfd.readouterr().out


class TestIngest:
    def test_a_saved_page_is_stored(
        self, store: Originals, tmp_path: Path, capfd: pytest.CaptureFixture[str]
    ) -> None:
        page = PAGES["cb-kyc-2025"]
        file = tmp_path / "Saved page.HTML"
        file.write_bytes(body(page))

        assert ingest(page.name, str(file), store, CLOCK) == 0

        (entry,) = store.entries()
        assert (entry.page, entry.how, entry.at) == (page.name, BY_HAND, NOW.isoformat())
        assert store.read(entry.sha256) == file.read_bytes()
        out = capfd.readouterr().out
        assert rows(out) == [[page.name, "stored", title(page), f"{len(body(page)):,}"]]
        assert SECRET not in out

    @pytest.mark.parametrize(
        ("name", "content", "why"),
        [
            ("page.html", b"<p>Two books.</p>", "no title of a Direction"),
            ("page.html", body(PAGES["sfb-kyc-2025"]), "wrong title"),
            ("page.html", b"x" * 101, "larger than 25 MB"),
            ("page.mhtml", body(PAGES["cb-kyc-2025"]), "not an .html file"),
        ],
    )
    def test_a_wrong_file_is_not_stored(
        self,
        store: Originals,
        tmp_path: Path,
        capfd: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
        name: str,
        content: bytes,
        why: str,
    ) -> None:
        if why.startswith("larger"):
            monkeypatch.setattr(keep, "MAX_BYTES", 100)
        (tmp_path / name).write_bytes(content)

        assert ingest("cb-kyc-2025", str(tmp_path / name), store, CLOCK) == 1

        assert f"FAILED: {why}" in capfd.readouterr().out
        assert store.entries() == []

    def test_a_file_that_cannot_be_read_fails(
        self, store: Originals, tmp_path: Path, capfd: pytest.CaptureFixture[str]
    ) -> None:
        assert ingest("cb-kyc-2025", str(tmp_path / "none.html"), store, CLOCK) == 1

        assert "FAILED: the file can't be read" in capfd.readouterr().out

    @pytest.mark.parametrize(("name", "file"), [("no-such-page", "x.html"), ("cb-kyc-2025", "")])
    def test_a_wrong_command_is_explained(
        self, store: Originals, capfd: pytest.CaptureFixture[str], name: str, file: str
    ) -> None:
        assert ingest(name, file, store, CLOCK) == 2

        assert "make ingest PAGE=name FILE=path" in capfd.readouterr().out


class TestShow:
    def test_every_entry_is_listed_and_every_hash_checked(
        self, store: Originals, tmp_path: Path, capfd: pytest.CaptureFixture[str]
    ) -> None:
        for name in ("cb-kyc-2025", "cb-irac-2026"):
            store.add_by_hand(PAGES[name], body(PAGES[name]), NOW)

        assert show(store) == 0

        out = capfd.readouterr().out
        first = store.entries()[0]
        assert rows(out)[0] == [
            "cb-kyc-2025",
            BY_HAND,
            "2026-12-23 06:30",
            f"{first.size:,}",
            first.sha256[:12],
        ]
        assert "2 entries, 2 files. Every hash is right." in out

        file = tmp_path / "originals" / first.sha256
        file.chmod(0o600)
        file.write_bytes(b"changed")

        assert show(store) == 1

        assert f"PROBLEM: {first.sha256} has changed" in capfd.readouterr().out

    def test_an_empty_store_is_fine(
        self, store: Originals, capfd: pytest.CaptureFixture[str]
    ) -> None:
        assert show(store) == 0

        assert "0 entries, 0 files." in capfd.readouterr().out

    def test_a_damaged_index_is_reported(
        self, store: Originals, tmp_path: Path, capfd: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "originals").mkdir()
        (tmp_path / "originals" / "index.jsonl").write_text("{")

        assert show(store) == 1

        assert "PROBLEM: line 1 of index.jsonl is damaged" in capfd.readouterr().out


class TestMain:
    def test_the_store_is_the_folder_that_git_ignores(self) -> None:
        assert REPO / "data" / "originals" == keep.FOLDER

    def test_make_passes_its_variables_through_the_environment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(keep, "FOLDER", tmp_path / "originals")
        (tmp_path / "page.html").write_bytes(body(PAGES["cb-kyc-2025"]))
        saved = {"PAGE": "cb-kyc-2025", "FILE": str(tmp_path / "page.html")}

        assert main(["ingest"], saved) == 0
        assert main(["originals"], {}) == 0
        assert main(["fetch"], {"PAGES": "no-such-page"}) == 2
        assert main([], {}) == 2

        assert "1 entries, 1 files." in capfd.readouterr().out

    @pytest.mark.parametrize("command", ["fetch", "ingest", "originals"])
    def test_make_has_the_command(self, command: str) -> None:
        makefile = (REPO / "Makefile").read_text()

        assert re.search(
            rf"^{command}:.*\n\t@\$\(RUN\) python -m niyam_corpus\.keep {command}$",
            makefile,
            re.MULTILINE,
        )
