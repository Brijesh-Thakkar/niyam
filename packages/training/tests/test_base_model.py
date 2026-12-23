"""Tests for the check of the downloaded files. Small files stand in for the weights."""

import hashlib
from pathlib import Path

import pytest

from niyam_training import base_model
from niyam_training.base_model import OTHER_FILES, REVISION, WEIGHTS_SHA256, WrongFileError


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    pins = {name: hashlib.sha256(name.encode()).hexdigest() for name in WEIGHTS_SHA256}
    monkeypatch.setattr(base_model, "WEIGHTS_SHA256", pins)
    for name in (*WEIGHTS_SHA256, *OTHER_FILES):
        (tmp_path / name).write_text(name)
    return tmp_path


def test_the_right_files_pass(folder: Path) -> None:
    assert base_model.check_files(folder) == base_model.WEIGHTS_SHA256


def test_a_changed_weight_file_is_refused(folder: Path) -> None:
    name = next(iter(WEIGHTS_SHA256))
    (folder / name).write_text("changed")

    with pytest.raises(WrongFileError, match=name):
        base_model.check_files(folder)


def test_a_missing_file_is_refused(folder: Path) -> None:
    (folder / "config.json").unlink()

    with pytest.raises(WrongFileError, match=r"config\.json"):
        base_model.check_files(folder)


@pytest.mark.parametrize("name", ["modeling_qwen.py", "pytorch_model.bin"])
def test_a_file_that_was_not_asked_for_is_refused(folder: Path, name: str) -> None:
    (folder / name).touch()

    with pytest.raises(WrongFileError, match=name):
        base_model.check_files(folder)


def test_everything_is_pinned_in_full() -> None:
    assert len(REVISION) == 40
    assert all(len(pin) == 64 for pin in WEIGHTS_SHA256.values())
    assert all(name.endswith((".json", ".txt")) for name in OTHER_FILES)
