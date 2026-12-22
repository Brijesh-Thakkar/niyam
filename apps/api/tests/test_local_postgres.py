"""Tests for the throwaway server itself."""

import os

import pytest
from sqlalchemy import create_engine, text

from local_postgres import DATA_ROOT, local_postgres


@pytest.mark.skipif("NIYAM_TEST_DATABASE_URL" in os.environ, reason="a server was given")
def test_the_local_server_uses_only_a_unix_socket_and_cleans_up() -> None:
    before = set(DATA_ROOT.iterdir()) if DATA_ROOT.exists() else set()
    with local_postgres() as url:
        engine = create_engine(url)
        with engine.connect() as connection:
            assert connection.scalar(text("SHOW listen_addresses")) == ""
        engine.dispose()

    assert set(DATA_ROOT.iterdir()) == before
