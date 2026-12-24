"""Tests for `make pgvector`. The download itself is never made here."""

from pathlib import Path

import pytest

import build_pgvector
import local_postgres


def test_another_archive_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="isn't the pgvector"):
        build_pgvector.unpack(b"something else", tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_a_failed_build_keeps_the_old_one(tmp_path: Path) -> None:
    target = tmp_path / "pgvector"
    target.mkdir()
    (target / "vector.so").write_bytes(b"old")

    with pytest.raises(RuntimeError, match="didn't compile"):
        build_pgvector.build(tmp_path, target)

    assert (target / "vector.so").read_bytes() == b"old"


def test_the_server_looks_in_our_folder_only_if_it_was_built(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(local_postgres, "PGVECTOR", tmp_path)
    assert local_postgres._own_pgvector() == ""

    (tmp_path / "vector.so").touch()
    assert f"extension_control_path='{tmp_path}:$system'" in local_postgres._own_pgvector()


def test_the_version_is_the_one_of_ci() -> None:
    workflow = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "ci.yml"

    assert f"pgvector/pgvector:{build_pgvector.VERSION}-pg18@" in workflow.read_text()
