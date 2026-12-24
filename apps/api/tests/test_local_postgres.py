"""Tests for the throwaway server itself."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from sqlalchemy import URL, create_engine, text

from local_postgres import DATA_ROOT, kept_database, kept_postgres, local_postgres


@pytest.mark.skipif("NIYAM_TEST_DATABASE_URL" in os.environ, reason="a server was given")
def test_the_local_server_uses_only_a_unix_socket_and_cleans_up() -> None:
    before = set(DATA_ROOT.iterdir()) if DATA_ROOT.exists() else set()
    with local_postgres() as url:
        engine = create_engine(url)
        with engine.connect() as connection:
            assert connection.scalar(text("SHOW listen_addresses")) == ""
        engine.dispose()

    assert set(DATA_ROOT.iterdir()) == before


def test_the_test_server_is_postgres_18(postgres: URL) -> None:
    """This covers the local server and one given in NIYAM_TEST_DATABASE_URL."""
    engine = create_engine(postgres)
    with engine.connect() as connection:
        number = connection.scalar(text("SELECT current_setting('server_version_num')::int"))
    engine.dispose()

    assert number // 10000 == 18


def test_a_kept_server_keeps_its_data_and_serves_one_command_at_a_time() -> None:
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=DATA_ROOT, prefix="") as name:
        folder = Path(name) / "kept"
        with kept_postgres(folder) as server:
            _run(kept_database(server).owner, "CREATE TABLE kept (id int)")
            with pytest.raises(RuntimeError, match="another command"), kept_postgres(folder):
                pass
            _run(kept_database(server).owner, "SELECT * FROM kept")
        assert folder.stat().st_mode & 0o777 == 0o700
        assert not (folder / "data" / "postmaster.pid").exists()

        with kept_postgres(folder) as server:
            _run(kept_database(server).owner, "SELECT * FROM kept")


def _run(url: URL, statement: str) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text(statement))
    engine.dispose()
