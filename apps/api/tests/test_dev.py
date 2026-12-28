"""Tests for how `make dev` chooses between the real models and the demo."""

from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

import pytest

from dev import live_database, real_models
from private_errors import SafeError
from secrets_file import REPOSITORY, SecretsFileError, create


def test_without_a_token_it_is_the_demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = tmp_path / "secrets"
    monkeypatch.setenv("NIYAM_SECRETS_FILE", str(file))
    assert real_models({}) is None

    create(file, {"WORKERS_AI_ACCOUNT_ID": token_hex(16)})
    assert real_models({"NIYAM_SECRETS_FILE": str(file)}) is None


def test_a_token_in_the_private_file_means_the_real_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "secrets"
    values = {"WORKERS_AI_ACCOUNT_ID": token_hex(16), "WORKERS_AI_TOKEN": token_hex(20)}
    create(file, values)
    monkeypatch.setenv("NIYAM_SECRETS_FILE", str(file))
    assert real_models({"NIYAM_SECRETS_FILE": str(file)}) == values

    file.chmod(0o644)
    with pytest.raises(SecretsFileError, match="Other people can read"):
        real_models({"NIYAM_SECRETS_FILE": str(file)})


def test_the_real_models_need_a_live_release() -> None:
    # Not in pytest's folder, because the path of a socket can't be long.
    with (
        TemporaryDirectory(dir=REPOSITORY / ".cache") as folder,
        pytest.raises(SafeError, match="No release is live"),
        live_database(Path(folder)),
    ):
        pass
