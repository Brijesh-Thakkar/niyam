"""Tests for reviewing and exporting questions. Every rule and every decision is invented."""

import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import yaml

from invented_questions import BANK, SPLIT, TEXTS, draft, rules, whole_set
from niyam_evals.question_commands import main
from niyam_evals.questions import Draft, Rules


def write(folder: Path, drafts: list[Draft]) -> None:
    (folder / "data" / "questions").mkdir(parents=True, exist_ok=True)
    (folder / "evals" / "v0.1").mkdir(parents=True, exist_ok=True)
    whole = [one.model_dump(mode="json", exclude_none=True) for one in drafts]
    (folder / "data" / "questions" / "drafts.yaml").write_text(yaml.safe_dump(whole))
    (folder / "evals" / "v0.1" / "split.json").write_text(json.dumps(SPLIT))


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    write(tmp_path, whole_set())
    return tmp_path


def typing(*typed: str) -> Callable[[str], str]:
    answers: Iterator[str] = iter(typed)
    return lambda question: next(answers)


def run(folder: Path, command: str, *typed: str, found: Rules | None = None) -> int:
    return main([command], folder, typing(*typed), lambda data: found or rules())


def exported(folder: Path, name: str) -> list[str]:
    content = json.loads((folder / "evals" / "v0.1" / f"{name}.json").read_text())
    return [question["question_id"] for question in content["questions"]]


def test_check_counts_the_set(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(folder, "check") == 0
    printed = capsys.readouterr().out

    assert "development: 4 (1 single, 2 twin, 1 refuse)" in printed
    assert "pairs whose answers differ: 2 of 2" in printed
    assert "reviewed: 0 of 8 (none)" in printed
    assert "problems: 0" in printed


def test_the_review_shows_the_whole_paragraph(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(folder, "review", "q") == 0
    printed = capsys.readouterr().out

    assert TEXTS[BANK] in printed
    assert 'QUOTE: "not more than 12 books"' in printed
    assert "REQUIRED: number: at most 12" in printed
    assert "1 of 8: q_01 (single, development)" in printed
    assert "q_02" not in printed


def test_stopping_keeps_the_decisions(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(folder, "review", "a", "r", "x", "e", "", "e", "Say members", "q")
    capsys.readouterr()

    assert run(folder, "review", "q") == 0
    printed = capsys.readouterr().out
    assert "5 of 8 questions wait" in printed
    assert "q_04" in printed
    run(folder, "check")
    assert "(1 approved, 1 rejected, 1 to correct)" in capsys.readouterr().out
    assert "Say members" in (folder / "data/questions/reviews.json").read_text()


def test_a_changed_question_or_paragraph_comes_back(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(folder, "review", *"aaaaaaaa")
    changed = whole_set()
    changed[0] = draft(1, question="How many books at one time?")
    write(folder, changed)
    capsys.readouterr()

    run(folder, "review", "q")
    assert "1 of 8 questions wait" in capsys.readouterr().out
    run(folder, "review", "q", found=rules({BANK: TEXTS[BANK] + " Or a map."}))
    assert "4 of 8 questions wait" in capsys.readouterr().out


def test_a_question_with_a_problem_cannot_be_approved(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wrong = rules({BANK: "(2) A library shall lend 12 books."})

    assert run(folder, "check", found=wrong) == 1
    assert run(folder, "review", "a", "q", found=wrong) == 0
    printed = capsys.readouterr().out
    assert "PROBLEM: the quote isn't an exact part" in printed
    assert "can't be approved" in printed
    assert not (folder / "data/questions/reviews.json").exists()


def test_export_writes_only_approved_questions(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(folder, "review", "a", "a", "r", "a", "a", "a", "a", "r")

    assert run(folder, "export") == 0
    printed = capsys.readouterr().out
    assert exported(folder, "development") == ["q_01", "q_04"]
    assert exported(folder, "test") == ["q_05", "q_06", "q_07"]
    assert "Left out, because the other twin isn't approved: q_02" in printed
    manifest = json.loads((folder / "evals/v0.1/manifest.json").read_text())
    assert manifest["counts"] == {"development": 2, "test": 3}
    assert manifest["test_labels_sha256"] in printed


def test_an_export_has_no_rule_text_and_no_private_note(folder: Path) -> None:
    run(folder, "review", *"aaaaaaaa")
    run(folder, "export")

    written = "".join(path.read_text() for path in (folder / "evals").rglob("*.json"))
    assert "not more than 12 books" not in written
    assert "shall" not in written


def test_the_same_labels_have_the_same_hash(folder: Path) -> None:
    run(folder, "review", *"aaaaaaaa")
    run(folder, "export")
    manifest = (folder / "evals/v0.1/manifest.json").read_bytes()
    run(folder, "export")

    assert (folder / "evals/v0.1/manifest.json").read_bytes() == manifest


def test_nothing_is_exported_without_an_approval(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(folder, "export") == 1
    assert "no question is approved" in capsys.readouterr().out
    assert not (folder / "evals/v0.1/test.json").exists()


def test_a_script_cannot_review(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["review"], folder, read=lambda data: rules()) == 1
    assert "only a person can review" in capsys.readouterr().out
    assert not (folder / "data/questions/reviews.json").exists()


def test_closing_the_terminal_keeps_the_decisions(folder: Path) -> None:
    typed = typing("a")

    def ask(question: str) -> str:
        try:
            return typed(question)
        except StopIteration:
            raise EOFError from None

    assert main(["review"], folder, ask, lambda data: rules()) == 1
    assert "approved" in (folder / "data/questions/reviews.json").read_text()


def test_files_that_cannot_be_used(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(folder, whole_set()[1:])
    assert run(folder, "check") == 1
    assert "don't have the same IDs" in capsys.readouterr().out

    (folder / "data/questions/drafts.yaml").write_text("- question_id: q_01\n")
    assert run(folder, "check") == 1
    assert "0.family" in capsys.readouterr().out

    (folder / "data/questions/drafts.yaml").unlink()
    assert run(folder, "check") == 1
    assert "can't read drafts.yaml" in capsys.readouterr().out


def test_unknown_commands_and_a_missing_corpus(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["approve"], tmp_path) == 2
    assert main([], tmp_path) == 2
    assert main(["check"], tmp_path) == 1
    assert "PROBLEM" in capsys.readouterr().out
