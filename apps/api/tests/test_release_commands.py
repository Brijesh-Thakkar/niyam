"""Tests for `make release-build` and the others, `make show` and `make check-dates`."""

import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

import release_commands
from fake_index import fill
from invented_page import direction, marker, note, p
from local_postgres import DATA_ROOT
from niyam_core.clock import FixedClock
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_corpus.originals import Originals
from niyam_corpus.pages import PAGES, RELEASED, SWITCH
from niyam_corpus.release import ReleaseError, assemble
from niyam_retrieval.index import prepare
from niyam_retrieval.vectors import VectorStore
from release_commands import main

NOW = datetime(2027, 1, 5, 6, tzinfo=UTC)
STARTS = "1. These Directions shall come into force with immediate effect."
LATER = "1. These Directions shall come into force with effect from April 1, 2027."
REPLACES = (
    "2. Banks shall continue to be governed by the Reserve Bank of India (Commercial Banks - Asset "
    "Classification) Directions, 2025 until the date of commencement of these Directions. On such "
    "commencement, the said Directions shall stand repealed."
)
CHANGE = note(1, "Inserted with effect from January 2, 2027 vide <a href='https://x'>An Act</a>")


@pytest.fixture(scope="module")
def data() -> Iterator[Path]:
    """A data folder with an invented page for each Direction. Its path must be short."""
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=DATA_ROOT, prefix="") as folder:
        store = Originals(Path(folder) / "originals")
        for name in RELEASED:
            _add(store, name, STARTS, "2. Books", f"(1) {marker(1)}One", "(2) Two", "(2) Three")
        _add(store, SWITCH[0], STARTS, "2. Old")
        _add(store, SWITCH[1], LATER, REPLACES)
        prepared = prepare(assemble(store, RELEASED))
        fill(prepared, EMBEDDING_MODEL, VectorStore(Path(folder) / "vectors"))
        yield Path(folder)


def _add(store: Originals, name: str, *texts: str) -> None:
    kept = PAGES[name]
    notes = CHANGE if "One" in "".join(texts) else ""
    store.add_by_hand(
        kept, direction(kept.entity, kept.topic, name[-4:], p(*texts), notes=notes), NOW
    )


def run(data: Path, command: str, *, typed: str = "", **environment: str) -> int:
    return main([command], environment, data, FixedClock(NOW), lambda _: typed)


def test_a_release_from_the_first_command_to_the_last(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def said(command: str, *, typed: str = "", code: int = 0, **environment: str) -> str:
        assert run(data, command, typed=typed, **environment) == code
        return capsys.readouterr().out

    assert "there is no release yet" in said("show", ID="cb-kyc-2025/2", code=1)
    assert "No release is live." in said("status")
    assert "2027.01 is a candidate, with 24 parts of 8 Directions." in said("build")

    review = said("review")
    assert "Release 2027.01: candidate, manifest " in review
    assert "Starts: 2025-06-01 [date of issue, start is immediate]" in review
    assert f'cb-kyc-2025, cb-kyc-2025/1: "{STARTS}"' in review
    assert "Other dates for 2 of its parts: cb-kyc-2025/2, cb-kyc-2025/2(1)" in review
    assert "ERRORS OF THE PARSER: 16" in review
    assert "cb-kyc-2025: the same ID more than once: cb-kyc-2025/2(2)" in review

    assert f"SEARCH: 16 pieces, embedded with {EMBEDDING_MODEL}" in review
    assert "so they are only recorded: 0" in review

    refused = said("approve", typed="yes", code=1)
    assert "DATES TO REVIEW" in refused
    assert "nothing was approved" in refused
    assert "no release is approved" in said("publish", code=1)
    assert "NOT LIVE: 2027.01 is candidate" in said("show", ID="cb-kyc-2025/1")
    assert "2027.01 is approved" in said("approve", typed="2027.01")
    assert "2027.01 is live" in said("publish")
    assert "no release before 2027.01" in said("rollback", code=1)

    said("build")
    said("approve", typed="2027.02", RELEASE="2027.02")
    said("publish", RELEASE="2027.02")
    assert "2027.01 is live" in said("rollback")
    assert said("status").splitlines() == [
        "2027.02  retired    built 2027-01-05 11:30 IST (a rollback can use it)",
        "2027.01  live       built 2027-01-05 11:30 IST <- live",
    ]

    shown = said("show", ID="cb-kyc-2025/2(1)", DATE="2027-01-02")
    assert "cb-kyc-2025/2(1)@v1, in release 2027.01" in shown
    assert "  Chapter I \N{EN DASH} Books\n  A. Lending\n  Inside cb-kyc-2025/2" in shown
    assert "\n(1) One\n" in shown
    assert "On 2027-01-02: in_force" in shown
    assert "Starts: 2027-01-02 [date of a change, older text not held]" in shown
    assert "not affiliated with RBI" in shown
    assert "On 2027-01-01: unknown" in said("show", ID="cb-kyc-2025/2(1)", DATE="2027-01-01")
    assert "On 2027-01-05: in_force" in said("show", ID="cb-kyc-2025/2(1)")
    missing = said("show", ID="cb-kyc-2025/2(2)", code=1)
    assert "The nearest part above it is cb-kyc-2025/2." in missing
    assert "nearest" not in said("show", ID="cb-kyc-2025/9", code=1)


def test_wrong_use_is_explained(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(data, "show") == 2
    assert run(data, "show", ID="cb-kyc-2025/2", DATE="24 December") == 2
    assert run(data, "other") == 2
    assert "make show ID=" in capsys.readouterr().out


def test_a_failed_build_says_why(
    data: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release_commands, "RELEASED", ("cb-kyc-2025", "cb-irac-2030"))

    assert run(data, "build") == 1
    assert "PROBLEM: cb-irac-2030 isn't stored" in capsys.readouterr().out
    rejected = next(line for line in _status(data, capsys) if "rejected" in line)
    assert run(data, "review", RELEASE=rejected[:7]) == 1
    assert "its build failed" in capsys.readouterr().out


def _status(data: Path, capsys: pytest.CaptureFixture[str]) -> list[str]:
    run(data, "status")
    return capsys.readouterr().out.splitlines()


def test_a_script_cannot_approve() -> None:
    with pytest.raises(ReleaseError, match="only a person can approve"):
        release_commands._ask("Name? ")


def test_check_dates_shows_the_switch(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(data, "check-dates") == 0

    out = capsys.readouterr().out
    assert [line.split(" | ")[2:] for line in out.splitlines() if "cb-irac" in line] == [
        ["cb-irac-2025", "2 in_force |"],
        ["cb-irac-2026", "2 future |"],
        ["cb-irac-2025", "2 in_force |"],
        ["cb-irac-2026", "2 future |"],
        ["cb-irac-2025", "2 repealed |"],
        ["cb-irac-2026", "2 in_force |"],
        ["cb-irac-2025", "2 repealed |"],
        ["cb-irac-2026", "2 in_force |"],
    ]
    assert "The switch is right." in out


def test_check_dates_notices_a_wrong_switch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = Originals(tmp_path / "originals")
    _add(store, SWITCH[0], STARTS)
    _add(store, SWITCH[1], LATER)  # it doesn't say that it replaces the other

    assert run(tmp_path, "check-dates") == 1
    assert "PROBLEM: the switch is wrong." in capsys.readouterr().out


def test_make_has_every_command() -> None:
    makefile = (Path(__file__).resolve().parents[3] / "Makefile").read_text()

    for command in ("build", "review", "approve", "publish", "rollback", "status"):
        assert re.search(rf"^release-{command}:.*\n\t@\$\(RELEASES\) {command}$", makefile, re.M)
    for command in ("show", "check-dates"):
        assert re.search(rf"^{command}:.*\n\t@\$\(RELEASES\) {command}$", makefile, re.M)
