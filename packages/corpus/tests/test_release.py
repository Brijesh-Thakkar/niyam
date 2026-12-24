"""Tests for what a release holds (COR-30). Every page here is invented."""

import json
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

import pytest

from invented_page import direction, marker, note, p
from local_rbi import NOW
from niyam_corpus import parse, release, versions
from niyam_corpus.dates import Dates
from niyam_corpus.originals import Originals
from niyam_corpus.pages import PAGES, RELEASED
from niyam_corpus.release import (
    NEXT,
    ReleaseError,
    State,
    assemble,
    basis_from_json,
    basis_to_json,
    check_step,
    content_sha256,
)

STARTS = "1. These Directions shall come into force with immediate effect."
NAMES = ("cb-kyc-2025", "ucb-kyc-2025")
CHANGE = note(1, "Substituted with effect from July 1, 2026 vide <a href='https://x'>Y</a>")


def add(store: Originals, name: str, *texts: str, notes: str = "", days: int = 0) -> None:
    kept = PAGES[name]
    body = direction(kept.entity, kept.topic, name[-4:], p(STARTS, *texts), notes=notes)
    store.add_by_hand(kept, body, NOW + timedelta(days=days))


@pytest.fixture
def store(tmp_path: Path) -> Originals:
    store = Originals(tmp_path / "originals")
    for name in NAMES:
        add(store, name, "2. Five", "(i) One", "(i) Two")
    return store


def problems(content: release.Content) -> list[Sequence[str]]:
    return [tuple(problem.values()) for problem in content.review["problems"]]


def test_the_manifest_has_every_hash(store: Originals) -> None:
    content = assemble(store, NAMES)

    assert content.manifest["sources"] == [
        {"page": entry.page, "original_sha256": entry.sha256} for entry in store.entries()
    ]
    assert content.manifest["parser_version"] == release.parser_version()
    # The two equal numbers have no ID, but their text is in the paragraph.
    assert list(content.manifest["paragraphs"]) == [
        f"{name}/{number}" for name in NAMES for number in (1, 2)
    ]
    second = content.versions[1]
    assert second.text == "2. Five\n(i) One\n(i) Two"
    assert content.manifest["paragraphs"]["cb-kyc-2025/2"] == [content_sha256(second)]


def test_the_same_originals_give_the_same_release(store: Originals) -> None:
    assert assemble(store, NAMES) == assemble(store, NAMES)


def test_the_parser_version_changes_with_the_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    before = release.parser_version()
    (tmp_path / "parse.py").write_text("changed")
    monkeypatch.setattr(parse, "__file__", str(tmp_path / "parse.py"))

    assert release.parser_version() != before


def test_the_review_has_the_dates_and_the_problems(store: Originals) -> None:
    add(store, "cb-kyc-2025", "2. Seven", f"(1) {marker(1)}x", notes=CHANGE, days=1)
    content = assemble(store, NAMES)

    first, second = content.review["directions"]
    assert (first["page"], first["parts"], first["words_kept_percent"]) == ("cb-kyc-2025", 3, 100)
    assert (first["issued_on"], first["start"]["valid_from"]) == ("2025-06-01", "2025-06-01")
    assert first["start"]["from_basis"]["sources"][0]["words"] == STARTS
    changed = {tuple(o["parts"]): o["dates"]["valid_from"] for o in first["other_dates"]}
    assert changed[("cb-kyc-2025/2", "cb-kyc-2025/2(1)")] == "2026-07-01"
    assert second["other_dates"] == []
    assert problems(content) == [
        ("cb-kyc-2025", "dates", "to approve: date of issue, start is immediate", "cb-kyc-2025/1"),
        ("ucb-kyc-2025", "parser", "a gap in the numbers before", "ucb-kyc-2025/2(i) (i)"),
        ("ucb-kyc-2025", "parser", "the same ID more than once", "ucb-kyc-2025/2(i)"),
        (
            "ucb-kyc-2025",
            "dates",
            "to approve: date of issue, start is immediate",
            "ucb-kyc-2025/1",
        ),
    ]
    assert json.loads(json.dumps(content.review)) == content.review


def test_a_page_that_was_fetched_again_is_not_a_new_original(store: Originals) -> None:
    before = assemble(store, NAMES)
    add(store, "cb-kyc-2025", "2. Five", "(i) One", "(i) Two", days=1)

    assert assemble(store, NAMES) == before


def test_an_incomplete_release_is_refused(
    store: Originals, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(ReleaseError, match="sfb-kyc-2025 isn't stored"):
        assemble(store, ["sfb-kyc-2025"])
    with monkeypatch.context() as patch:
        patch.setattr(parse.Direction, "words", lambda _: ["one"])
        with pytest.raises(ReleaseError, match="cb-kyc-2025: too many words"):
            assemble(store, NAMES)
    with monkeypatch.context() as patch:
        patch.setattr(versions, "overlaps", lambda _: ["cb-kyc-2025/2"])
        with pytest.raises(ReleaseError, match="on the same day: cb-kyc-2025/2"):
            assemble(store, NAMES)
    (tmp_path / "originals" / store.entries()[0].sha256).unlink()
    with pytest.raises(ReleaseError, match="is missing"):
        assemble(store, NAMES)
    (tmp_path / "originals" / "index.jsonl").write_text("x")
    with pytest.raises(ReleaseError, match="line 1"):
        assemble(store, NAMES)


def test_a_wrong_character_is_refused(store: Originals) -> None:
    kept = PAGES["sfb-kyc-2025"]
    body = direction(kept.entity, kept.topic, "2025", p(STARTS, "2. Days"))
    store.add_by_hand(kept, body.replace(b"Days", b"\xff"), NOW)

    with pytest.raises(ReleaseError, match="sfb-kyc-2025: a wrong character"):
        assemble(store, ["sfb-kyc-2025"])


def test_only_the_right_steps_are_possible() -> None:
    assert {(now.value, then.value) for now in State for then in NEXT[now]} == {
        ("building", "candidate"),
        ("building", "rejected"),
        ("candidate", "approved"),
        ("candidate", "rejected"),
        ("approved", "live"),
        ("approved", "rejected"),
        ("live", "retired"),
        ("retired", "live"),
    }
    check_step("2027.01", State.APPROVED, State.LIVE)
    with pytest.raises(ReleaseError, match=r"2027\.01 is candidate, so it can't become live"):
        check_step("2027.01", State.CANDIDATE, State.LIVE)


def test_a_basis_survives_the_database(store: Originals) -> None:
    basis = assemble(store, NAMES).versions[0].dates.from_basis

    assert basis
    assert basis_from_json(json.loads(json.dumps(basis_to_json(basis)))) == basis
    assert basis_from_json(basis_to_json(Dates().from_basis)) is None


def test_the_first_release_has_the_8_directions() -> None:
    assert len(RELEASED) == 8
    assert not [name for name in RELEASED if "irac" in name]
