"""Shared fixtures. Database tests use real Postgres, never SQLite or mocks."""

import logging
import os
from collections.abc import Iterator

import pytest
from sqlalchemy import URL, make_url

from fake_release import FakeRelease, fake_release
from local_postgres import DatabaseUrls, allow_api_login, local_postgres, new_database
from niyam_api.migrate import upgrade


@pytest.fixture(scope="session")
def postgres() -> Iterator[URL]:
    """The superuser URL of a server for tests: the one given, or a throwaway local one."""
    given = os.environ.get("NIYAM_TEST_DATABASE_URL")
    if given:
        yield make_url(given).set(drivername="postgresql+psycopg")
    else:
        with local_postgres() as url:
            yield url


@pytest.fixture
def empty_database(postgres: URL) -> Iterator[DatabaseUrls]:
    """A new database with no tables."""
    with new_database(postgres) as urls:
        yield urls


@pytest.fixture
def database(empty_database: DatabaseUrls) -> DatabaseUrls:
    """A new database with every migration applied, ready for the API role."""
    upgrade(empty_database.owner)
    allow_api_login(empty_database.superuser)
    return empty_database


@pytest.fixture(scope="module")
def one_release(postgres: URL, tmp_path_factory: pytest.TempPathFactory) -> Iterator[FakeRelease]:
    """Making a release takes a moment, so the tests of one file share it."""
    with fake_release(postgres, tmp_path_factory.mktemp("data")) as release:
        yield release


@pytest.fixture
def live(one_release: FakeRelease) -> FakeRelease:
    """A live release that nobody has asked about yet."""
    one_release.forget_questions()
    return one_release


@pytest.fixture
def restore_logging() -> Iterator[None]:
    """Undo what ``main`` does to the logging setup."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    root.handlers.clear()
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
