"""Tests for `make eval-search` with real Postgres, a fake Cloudflare and invented rules."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import URL

import eval_search
import private_input
from fake_index import fill
from fake_workers_ai import FakeCloudflare
from invented_page import direction, p
from niyam_core.clock import FixedClock
from niyam_core.embedding import BGE_M3, MODELS
from niyam_core.entities import Entity
from niyam_corpus.originals import Originals
from niyam_corpus.pages import PAGES, RELEASED
from niyam_corpus.release import assemble
from niyam_evals.facts import Fact, Kind
from niyam_evals.questions import Family, Gold, Question, Reason
from niyam_retrieval.index import prepare
from niyam_retrieval.vectors import VectorStore

ACCOUNT = "0123456789abcdef" * 2
TOKEN = "fake-token-" + "x" * 29
NOW = datetime(2027, 1, 5, tzinfo=UTC)
STARTS = "1. These Directions shall come into force with immediate effect."
FEE = "2. The fee for a late book is {} coins."

type Run = Callable[..., tuple[int, str]]


def question(name: str, entity: Entity, gold: str | None, text: str = "") -> Question:
    kept = gold and Gold(
        paragraph_id=gold,
        version=1,
        text_sha256=sha256((text or FEE.format(gold[:2])).encode()).hexdigest(),
        quote_sha256="0" * 64,
    )
    return Question(
        question_id=name,
        family=Family.SINGLE if gold else Family.REFUSE,
        reason=None if gold else Reason.LEGAL_ADVICE,
        entity_type=entity,
        as_of=NOW.date(),
        question="What is the fee for a late book?",
        expected="answer" if gold else "refuse",
        gold=(kept,) if kept else (),
        required_facts=(Fact(kind=Kind.PHRASE, accepted=("coins",)),) if gold else (),
        written_by="test",
        checked_by="test",
    )


GOOD = [
    question("q_01", Entity.COMMERCIAL_BANK, "cb-kyc-2025/2"),
    question("q_02", Entity.URBAN_COOPERATIVE_BANK, "ucb-kyc-2025/2"),
    question("q_03", Entity.COMMERCIAL_BANK, None),
]


def export(folder: Path, questions: list[Question], split: dict[str, str]) -> None:
    folder.mkdir(exist_ok=True)
    body = {"credit": "x", "questions": [one.model_dump(mode="json") for one in questions]}
    (folder / "development.json").write_text(json.dumps(body))
    (folder / "split.json").write_text(json.dumps(split))
    # Reading this one would fail.
    (folder / "test.json").mkdir(exist_ok=True)


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("data")
    store = Originals(folder / "originals")
    for name in RELEASED:
        kept = PAGES[name]
        body = p(STARTS, FEE.format(name[:2]))
        store.add_by_hand(kept, direction(kept.entity, kept.topic, name[-4:], body), NOW)
    prepared = prepare(assemble(store, RELEASED))
    for model in MODELS:
        fill(prepared, model, VectorStore(folder / "vectors"))
    return folder


@pytest.fixture
def run(
    data: Path,
    postgres: URL,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> Run:
    @contextmanager
    def server() -> Iterator[URL]:
        yield postgres

    def run(
        questions: list[Question],
        cloudflare: FakeCloudflare,
        split: dict[str, str] | None = None,
        typed: str = "yes",
        folder: Path = data,
    ) -> tuple[int, str]:
        names = [one.question_id for one in questions]
        export(tmp_path / "evals", questions, split or dict.fromkeys(names, "development"))
        secrets = iter([ACCOUNT, TOKEN])
        monkeypatch.setattr(eval_search, "require_terminal", lambda: None)
        monkeypatch.setattr(private_input, "getpass", lambda _: next(secrets))
        monkeypatch.setattr(eval_search, "open_connection", cloudflare.connect)
        try:
            code = eval_search.main(
                folder, tmp_path / "evals", tmp_path / "out.json", lambda _: typed, server,
                FixedClock(NOW),
            )  # fmt: skip
        except SystemExit as end:
            code = int(end.code or 0)
        shown = "".join(capfd.readouterr())
        assert ACCOUNT not in shown
        assert TOKEN not in shown
        return code, shown

    return run


def test_it_counts_every_system_and_chooses_by_the_rule(run: Run, tmp_path: Path) -> None:
    cloudflare = FakeCloudflare()
    code, shown = run(GOOD, cloudflare)
    results: dict[str, Any] = json.loads((tmp_path / "out.json").read_text())

    assert code == 0, shown
    assert results["chosen"] == BGE_M3  # both models are equal here
    assert results["questions"]["count"] == 3
    assert results["questions"]["with_a_right_paragraph"] == 2
    for model in MODELS:
        systems = results["models"][model]
        assert list(systems) == ["R0", "R1", "R2", "R3", "R4"]
        # Without the filter, the other types of institution come along.
        assert not systems["R1"]["from_the_wrong_type_of_institution"].startswith("0 of")
        assert systems["R3"]["from_the_wrong_type_of_institution"].startswith("0 of")
        assert systems["R4"]["from_the_wrong_type_of_institution"].startswith("0 of")
        assert systems["R4"]["right_paragraph_in_first_8"] == "2 of 2 (100%)"
        assert systems["R4"]["found"] == ["q_01", "q_02"]
    # Counts and IDs, and no words of a rule.
    assert "coins" not in json.dumps(results)
    assert "| R4: R3 with headers" in shown.replace(f"| {BGE_M3} ", "")
    # Each question is embedded once for each model, whatever the number of systems.
    assert cloudflare.asked.count(BGE_M3) == 1


def test_a_test_question_stops_everything(run: Run, tmp_path: Path) -> None:
    cloudflare = FakeCloudflare()
    split = {"q_01": "development", "q_02": "test", "q_03": "development"}
    code, shown = run(GOOD, cloudflare, split)

    assert code == 1
    assert "not for development: q_02" in shown
    assert cloudflare.asked == []
    assert not (tmp_path / "out.json").exists()


@pytest.mark.parametrize(
    ("questions", "message"),
    [
        ([], "no approved development question"),
        ([GOOD[2]], "no approved development question"),
        ([question("q_01", Entity.COMMERCIAL_BANK, "cb-kyc-2025/2", "Old text")], "q_01 changed"),
        ([question("q_01", Entity.URBAN_COOPERATIVE_BANK, "cb-kyc-2025/2")], "q_01 changed"),
    ],
    ids=["none", "only a refusal", "an old label", "another type"],
)
def test_unusable_questions_are_explained(
    run: Run, tmp_path: Path, questions: list[Question], message: str
) -> None:
    code, shown = run(questions, FakeCloudflare())

    assert code == 1
    assert message in shown
    assert not (tmp_path / "out.json").exists()


def test_a_failed_call_gives_no_results(run: Run, tmp_path: Path) -> None:
    code, shown = run(GOOD, FakeCloudflare(works_for=3))

    assert code == 1
    assert "didn't work: refused" in shown
    assert "Nothing was written." in shown
    assert not (tmp_path / "out.json").exists()


def test_nothing_is_sent_without_a_yes_or_without_vectors(
    run: Run, data: Path, tmp_path: Path
) -> None:
    cloudflare = FakeCloudflare()
    code, shown = run(GOOD, cloudflare, typed="")
    assert (code, "neurons at most" in shown) == (1, True)

    (tmp_path / "bare").mkdir()
    (tmp_path / "bare" / "originals").symlink_to(data / "originals")
    code, shown = run(GOOD, cloudflare, folder=tmp_path / "bare")
    assert (code, "Use make embed" in shown) == (1, True)
    assert cloudflare.asked == []


def test_before_the_export_it_says_what_to_do(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(eval_search, "require_terminal", lambda: None)

    with pytest.raises(SystemExit):
        eval_search.main(tmp_path, tmp_path)
    assert "make export-questions" in capsys.readouterr().err
