"""Tests for `make eval-answers` with real Postgres and git, a fake Cloudflare, invented rules."""

import json
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import URL

import eval_answers
import private_input
from fake_answering import ACCOUNT, NOW, TOKEN, fill_data, question, quoting_chat
from fake_workers_ai import FakeCloudflare
from niyam_core.clock import FixedClock
from niyam_core.entities import Entity
from niyam_evals.questions import Question, labels_sha256

type Run = Callable[..., tuple[int, str]]

ADVICE = "Should I pay the fee for a late book?"
DEVELOPMENT = [
    question("q_01", Entity.COMMERCIAL_BANK, "cb-kyc-2025/2"),
    question("q_02", Entity.URBAN_COOPERATIVE_BANK, "ucb-kyc-2025/2"),
    question("q_03", Entity.COMMERCIAL_BANK, None, ADVICE),
]
TEST = [
    question("q_11", Entity.NBFC, "nbfc-kyc-2025/2"),
    question("q_12", Entity.NBFC, None, "Is it ok to call 9876543210 about the fee?"),
]


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("data")
    fill_data(folder)
    return folder


def git(root: Path, *arguments: str) -> None:
    who = ("-c", "user.name=test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=0")
    subprocess.run(  # noqa: S603
        ["git", "-C", str(root), *who, *arguments],  # noqa: S607
        check=True,
        capture_output=True,
    )


def commit(root: Path) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-m", "x")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A repository with exported questions, all committed."""
    evals = tmp_path / "evals" / "v0.1"
    evals.mkdir(parents=True)
    split: dict[str, str] = {}
    for name, questions in (("development", DEVELOPMENT), ("test", TEST)):
        body = {"questions": [one.model_dump(mode="json") for one in questions]}
        (evals / f"{name}.json").write_text(json.dumps(body))
        split |= {one.question_id: name for one in questions}
    (evals / "split.json").write_text(json.dumps(split))
    write_manifest(evals, TEST)
    git(tmp_path, "init", "-b", "main")
    commit(tmp_path)
    return tmp_path


def write_manifest(evals: Path, questions: list[Question]) -> None:
    manifest = {"test_labels_sha256": labels_sha256(questions)}
    (evals / "manifest.json").write_text(json.dumps(manifest))


@pytest.fixture
def run(
    data: Path,
    root: Path,
    postgres: URL,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Run:
    @contextmanager
    def server() -> Iterator[URL]:
        yield postgres

    def run(
        split: str, cloudflare: FakeCloudflare | None = None, typed: str = "yes"
    ) -> tuple[int, str]:
        cloudflare = cloudflare or FakeCloudflare(chat=quoting_chat)
        secrets = iter([ACCOUNT, TOKEN])
        monkeypatch.setattr(eval_answers, "require_terminal", lambda: None)
        monkeypatch.setattr(private_input, "getpass", lambda _: next(secrets))
        monkeypatch.setattr(eval_answers, "open_connection", cloudflare.connect)
        places = eval_answers.Places(root)
        try:
            code = eval_answers.main(
                {"SPLIT": split}, data, places, lambda _: typed, server, FixedClock(NOW)
            )
        except SystemExit as end:
            code = int(end.code or 0)
        shown = "".join(capfd.readouterr())
        assert ACCOUNT not in shown
        assert TOKEN not in shown
        return code, shown

    return run


def read(root: Path, name: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((root / "results" / "v0.1" / name).read_text())
    return found


def log(root: Path) -> list[dict[str, Any]]:
    file = root / "results" / "v0.1" / "test-runs.jsonl"
    return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []


def test_development_sets_the_floor_and_scores_both_systems(run: Run, root: Path) -> None:
    (root / "evals" / "v0.1" / "test.json").write_text("{")  # opening it would fail
    code, shown = run("development")
    results = read(root, "answers-development.json")
    floor = json.loads((root / "config" / "answers-v0.1.json").read_text())

    assert code == 0, shown
    answerable = [results["best_scores"][name] for name in ("q_01", "q_02")]
    assert floor["floor"] == results["floor"] == min(answerable)
    full, plain = results["systems"]["full system"], results["systems"]["plain RAG"]
    assert full["strictly_right"] == "3 of 3 (100%)"
    assert full["right"] == ["q_01", "q_02", "q_03"]
    assert full["refused"] == ["q_03"]
    assert full["reasons_to_refuse"]["q_03"] in {"legal_advice", "not_covered"}
    assert full["answers_with_a_wrong_type_of_institution"] == "0 of 2 (0%)"
    # Without the filter, plain RAG quotes the same paragraph for both types of institution.
    assert plain["answers_with_a_wrong_type_of_institution"] == "1 of 2 (50%)"
    assert plain["language_models"]["calls"] == 3
    assert results["has_uncommitted_changes"] is True
    assert len(results["commit"]) == 40
    # Counts and IDs only.
    text = json.dumps(results)
    assert "coins" not in text
    assert "late book" not in text
    assert "cites another type of institution" in shown
    assert log(root) == []


def test_the_test_needs_a_committed_floor_and_hash_and_code(run: Run, root: Path) -> None:
    cloudflare = FakeCloudflare(chat=quoting_chat)

    def refused(message: str) -> None:
        code, shown = run("test", cloudflare)
        assert code == 1
        assert message in shown
        assert cloudflare.asked == []
        assert log(root) == []

    refused("The floor isn't fixed. Run SPLIT=development")
    assert run("development")[0] == 0
    refused("The floor isn't fixed. Run SPLIT=development")  # it is there, but not committed
    commit(root)

    (root / "README.md").write_text("x")
    git(root, "add", "README.md")
    refused("Something isn't committed")
    commit(root)
    (root / "packages").mkdir()
    (root / "packages" / "new.py").write_text("")
    refused("Something isn't committed")
    commit(root)

    evals = root / "evals" / "v0.1"
    write_manifest(evals, DEVELOPMENT)
    refused("aren't those of evals/v0.1/manifest.json")
    commit(root)
    write_manifest(evals, TEST)
    refused("The hash of these test labels isn't committed")


def test_every_test_run_is_logged_and_the_floor_stays(run: Run, root: Path) -> None:
    assert run("development")[0] == 0
    commit(root)
    code, shown = run("test")

    assert code == 0, shown
    assert "This is test run 1." in shown
    started, finished = log(root)
    assert (started["event"], started["run"]) == ("started", 1)
    assert len(started["commit"]) == 40
    assert started["test_labels_sha256"] == labels_sha256(TEST)
    assert (finished["event"], finished["results"]) == ("finished", "answers-test-1.json")
    results = read(root, "answers-test-1.json")
    assert results["commit"] == started["commit"]
    assert results["has_uncommitted_changes"] is False
    full = results["systems"]["full system"]
    assert full["reasons_to_refuse"] == {"q_12": "stopped: personal_data"}
    # Nothing says why a test question is wrong.
    assert "cites another type of institution" not in shown
    assert "doesn't say" not in shown

    code, shown = run("test")
    assert (code, "Something isn't committed" in shown) == (1, True)

    before = (root / "config" / "answers-v0.1.json").read_text()
    code, shown = run("development")
    assert (code, "so the floor stays as it is" in shown) == (0, True)
    assert (root / "config" / "answers-v0.1.json").read_text() == before


def test_a_test_run_that_fails_is_logged_too(run: Run, root: Path) -> None:
    assert run("development")[0] == 0
    commit(root)
    code, shown = run("test", FakeCloudflare(works_for=1, chat=quoting_chat))

    assert (code, "No results were written." in shown) == (1, True)
    assert [one["event"] for one in log(root)] == ["started", "stopped without results"]
    commit(root)
    assert run("test")[0] == 0
    assert read(root, "answers-test-2.json")


def test_a_model_that_fails_is_counted_as_failed_and_not_as_a_refusal(run: Run, root: Path) -> None:
    code, _ = run("development", FakeCloudflare(chat=lambda _model, _body: "{"))
    systems = read(root, "answers-development.json")["systems"]

    assert code == 0
    assert systems["full system"]["no_usable_output"] == ["q_01", "q_02", "q_03"]
    assert systems["plain RAG"]["no_usable_output"] == ["q_01", "q_02", "q_03"]
    assert systems["plain RAG"]["refused"] == []


def test_a_floor_for_other_pieces_is_refused(run: Run, root: Path) -> None:
    assert run("development")[0] == 0
    file = root / "config" / "answers-v0.1.json"
    file.write_text(json.dumps({**json.loads(file.read_text()), "pieces_sha256": "x"}))
    commit(root)
    code, shown = run("test")

    assert (code, "measured with other pieces" in shown) == (1, True)
    assert log(root) == []


def test_nothing_is_sent_without_a_split_or_a_yes(run: Run, root: Path) -> None:
    cloudflare = FakeCloudflare()
    code, shown = run("all", cloudflare)
    assert (code, "Give SPLIT=development or SPLIT=test" in shown) == (1, True)
    code, shown = run("development", cloudflare, typed="")
    assert (code, "at most" in shown) == (1, True)
    assert cloudflare.asked == []
    assert not (root / "config").exists()
