"""Tests for `make embed`. A fake stands in for Cloudflare, and every rule is invented."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

import embed_pieces
import private_input
from fake_workers_ai import FakeCloudflare
from invented_page import direction, p
from niyam_core.embedding import MODELS
from niyam_corpus.originals import Originals
from niyam_corpus.pages import PAGES, RELEASED
from niyam_retrieval.vectors import VectorStore

ACCOUNT = "0123456789abcdef" * 2
TOKEN = "fake-token-" + "x" * 29
NOW = datetime(2027, 1, 5, tzinfo=UTC)

type Run = Callable[..., tuple[int, str]]


@pytest.fixture
def data(tmp_path: Path) -> Path:
    store = Originals(tmp_path / "originals")
    for name in RELEASED:
        kept = PAGES[name]
        texts = ("1. These Directions shall come into force with immediate effect.", f"2. {name}")
        store.add_by_hand(kept, direction(kept.entity, kept.topic, name[-4:], p(*texts)), NOW)
    return tmp_path


@pytest.fixture
def run(data: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> Run:
    """Run the command as the builder would. Nothing secret may come out."""
    monkeypatch.setattr(embed_pieces, "require_terminal", lambda: None)

    def run(cloudflare: FakeCloudflare, typed: str = "yes") -> tuple[int, str]:
        secrets = iter([ACCOUNT, TOKEN])
        monkeypatch.setattr(private_input, "getpass", lambda _: next(secrets))
        monkeypatch.setattr(embed_pieces, "open_connection", cloudflare.connect)
        try:
            code = embed_pieces.main(data, lambda _: typed)
        except SystemExit as end:
            code = int(end.code or 0)
        shown = "".join(capfd.readouterr())
        assert ACCOUNT not in shown
        assert TOKEN not in shown
        return code, shown

    return run


def test_it_shows_the_numbers_and_sends_nothing_without_a_yes(run: Run, data: Path) -> None:
    cloudflare = FakeCloudflare()
    code, shown = run(cloudflare, "no")

    assert code == 1
    assert "16 pieces of 8 Directions" in shown
    # The first paragraph is equal everywhere, but not its header.
    assert f"{MODELS[0]}: 25 new texts, about " in shown
    assert "neurons at most" in shown
    assert cloudflare.asked == []
    assert not (data / "vectors").exists()


def test_it_embeds_everything_once(run: Run) -> None:
    first, second = FakeCloudflare(), FakeCloudflare()

    code, shown = run(first)
    assert code == 0
    assert first.asked == list(MODELS)
    assert "Next: make eval-search" in shown

    code, shown = run(second)
    assert code == 0
    assert second.asked == []
    assert "Nothing is new" in shown


def test_it_continues_after_a_failure(
    run: Run, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(embed_pieces, "BATCH", 10)
    code, shown = run(FakeCloudflare(works_for=2))
    kept = [file for file in (data / "vectors").rglob("*") if file.is_file()]

    assert code == 1
    assert "didn't work: refused" in shown
    assert "Run make embed again to continue" in shown
    assert len(kept) == 20

    rest = FakeCloudflare()
    assert run(rest)[0] == 0
    # 5 texts are missing for the first model, and 25 for the second.
    assert rest.asked == [MODELS[0], *[MODELS[1]] * 3]


def test_a_missing_original_is_explained(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(embed_pieces, "require_terminal", lambda: None)

    with pytest.raises(SystemExit):
        embed_pieces.main(tmp_path)
    assert "isn't stored" in capsys.readouterr().err


def test_it_needs_a_terminal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        embed_pieces.main(tmp_path)
    assert "real terminal" in capsys.readouterr().err
    assert VectorStore(tmp_path).missing(MODELS[0], ["x"]) == ["x"]
