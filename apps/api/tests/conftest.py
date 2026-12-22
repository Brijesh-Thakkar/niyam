"""Shared fixtures. Database tests use real Postgres, never SQLite or mocks."""

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import URL, make_url

from local_postgres import local_postgres


@pytest.fixture(scope="session")
def postgres() -> Iterator[URL]:
    """The superuser URL of a server for tests: the one given, or a throwaway local one."""
    given = os.environ.get("NIYAM_TEST_DATABASE_URL")
    if given:
        yield make_url(given).set(drivername="postgresql+psycopg")
    else:
        with local_postgres() as url:
            yield url
