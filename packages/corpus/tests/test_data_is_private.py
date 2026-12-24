"""The repository is public, so git must never track RBI's pages, which are in data/ (LAW-04)."""

import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GIT = shutil.which("git") or "git"


def git(repo: Path, *arguments: str) -> str:
    return subprocess.run(  # noqa: S603 - a fixed program and arguments
        [GIT, "-C", str(repo), *arguments],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def tracked_data(repo: Path) -> list[str]:
    return git(repo, "ls-files", "-z", "--", "data").split("\0")[:-1]


def test_git_tracks_nothing_in_data() -> None:
    assert tracked_data(REPO) == []


def test_git_ignores_data() -> None:
    path = "data/originals/index.jsonl"

    assert git(REPO, "check-ignore", "--no-index", path).strip() == path


def test_a_file_that_was_forced_in_is_noticed(tmp_path: Path) -> None:
    git(tmp_path, "init", "--quiet")
    (tmp_path / ".gitignore").write_text("/data/\n")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "page").write_text("an invented page")
    assert tracked_data(tmp_path) == []

    git(tmp_path, "add", "--force", "data/page")

    assert tracked_data(tmp_path) == ["data/page"]
