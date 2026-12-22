"""Tests for the file with production secrets (SEC-21)."""

import os
import stat
from pathlib import Path

import pytest

from private_errors import PrivateErrors, SafeError
from secrets_file import REPOSITORY, SecretsFileError, create, read, secrets_path

FAKE = "fake-secret-value"


def test_the_file_is_private_whatever_the_umask_is(tmp_path: Path) -> None:
    path = tmp_path / "secrets"
    before = os.umask(0)
    try:
        create(path, {"A": FAKE, "B": "2"})
    finally:
        os.umask(before)

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_text() == f"A={FAKE}\nB=2\n"
    assert read(path, "A") == FAKE
    assert read(path, "B") == "2"


@pytest.mark.parametrize("kind", ["file", "link", "broken link"])
def test_nothing_is_overwritten(tmp_path: Path, kind: str) -> None:
    path, other = tmp_path / "secrets", tmp_path / "other"
    if kind != "broken link":
        other.write_text("precious")
    if kind == "file":
        path.write_text("precious")
    else:
        path.symlink_to(other)

    with pytest.raises(SecretsFileError, match="never overwritten"):
        create(path, {"A": FAKE})

    assert (path.read_text() if path.exists() else "precious") == "precious"
    assert other.exists() is (kind != "broken link")


def test_a_missing_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SecretsFileError, match="doesn't exist"):
        create(tmp_path / "missing" / "secrets", {"A": FAKE})


def test_the_path_must_be_outside_the_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "link").symlink_to(REPOSITORY)
    for inside in (
        REPOSITORY / "secrets",
        REPOSITORY / ".cache" / "secrets",
        tmp_path / "link" / "secrets",
        tmp_path / ".." / tmp_path.name / "link" / "secrets",
    ):
        monkeypatch.setenv("NIYAM_SECRETS_FILE", str(inside))
        with pytest.raises(SecretsFileError, match="outside"):
            secrets_path()

    monkeypatch.setenv("NIYAM_SECRETS_FILE", str(tmp_path / "secrets"))
    assert secrets_path() == tmp_path / "secrets"


def test_the_path_must_be_given_and_absolute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NIYAM_SECRETS_FILE", raising=False)
    with pytest.raises(SecretsFileError, match="Set NIYAM_SECRETS_FILE"):
        secrets_path()

    monkeypatch.setenv("NIYAM_SECRETS_FILE", "secrets")
    with pytest.raises(SecretsFileError, match="full path"):
        secrets_path()


def test_half_a_file_is_never_left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(_: int) -> None:
        raise OSError("no space left")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(SecretsFileError, match="couldn't be written"):
        create(tmp_path / "secrets", {"A": FAKE})

    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o644])
def test_a_file_that_others_can_read_is_refused(tmp_path: Path, mode: int) -> None:
    path = tmp_path / "secrets"
    create(path, {"A": FAKE})
    path.chmod(mode)

    with pytest.raises(SecretsFileError, match="mode 600") as caught:
        read(path, "A")

    assert FAKE not in str(caught.value)


def test_a_missing_value_or_file_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "secrets"
    with pytest.raises(SecretsFileError, match="can't be opened"):
        read(path, "A")
    create(path, {"A": FAKE, "B": ""})
    for name in ("B", "C"):
        with pytest.raises(SecretsFileError, match=f"has no {name}") as caught:
            read(path, name)
        assert FAKE not in str(caught.value)


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (ValueError(FAKE), "ValueError"),
        (SafeError("the reason"), "the reason"),
        (KeyboardInterrupt(), "You stopped it"),
    ],
)
def test_the_text_of_an_unexpected_error_is_never_shown(
    capfd: pytest.CaptureFixture[str], error: BaseException, shown: str
) -> None:
    def fail() -> None:
        with PrivateErrors(lambda: "what is left"):
            try:
                raise OSError(FAKE)
            except OSError as cause:
                raise error from cause

    with pytest.raises(SystemExit) as caught:
        fail()

    output = "".join(capfd.readouterr())
    assert caught.value.code == 1
    assert shown in output
    assert "what is left" in output
    assert FAKE not in output
