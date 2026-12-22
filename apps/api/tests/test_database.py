"""Tests for database access: certificates, time limits and nonces (SEC-05, SEC-19)."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import create_engine, text

from local_postgres import DatabaseUrls
from niyam_api.database import Database, DatabaseUnavailableError, connection_url

NOW = datetime(2027, 3, 31, 18, 30, tzinfo=UTC)
LATER = NOW + timedelta(minutes=3)


@pytest.fixture
def api_database(database: DatabaseUrls) -> Iterator[Database]:
    """The database as the API uses it."""
    opened = Database(database.api.render_as_string(hide_password=False))
    yield opened
    opened.close()


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u@db.example.com/n",
        "postgresql://u@db.example.com/n?sslmode=disable",
        "postgresql://u@db.example.com/n?sslmode=require",
        "postgresql://u@localhost.example.com/n",
        "postgresql://u@10.0.0.5/n",
        "postgresql://u@localhost/n?host=db.example.com",
        "postgresql://u@localhost/n?hostaddr=203.0.113.7",
        "postgresql://u@localhost/n?service=remote",
        "postgresql://u@/n?host=/run/postgres&host=db.example.com",
        "postgresql://u@/n?host=localhost,db.example.com",
        "postgresql://u@/n",
    ],
)
def test_other_hosts_need_a_verified_certificate(url: str) -> None:
    query = connection_url(url).query

    assert query["sslmode"] == "verify-full"
    assert query["sslrootcert"] == "system"


def test_a_given_root_certificate_is_kept() -> None:
    query = connection_url("postgresql://u@db.example.com/n?sslrootcert=/ca.pem").query

    assert query["sslmode"] == "verify-full"
    assert query["sslrootcert"] == "/ca.pem"


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u@localhost/n",
        "postgresql://u@127.0.0.1:5433/n",
        "postgresql://u@[::1]/n",
        "postgresql://u@/n?host=/run/postgres",
    ],
)
def test_local_hosts_do_not_need_a_certificate(url: str) -> None:
    assert "sslmode" not in connection_url(url).query


@pytest.mark.parametrize("url", ["not a url", "mysql://u:hunter2@localhost/n", "sqlite://"])
def test_only_postgres_urls_are_accepted(url: str) -> None:
    with pytest.raises(ValueError, match="PostgreSQL") as caught:
        connection_url(url)

    assert "hunter2" not in str(caught.value)


def test_ping_answers(api_database: Database) -> None:
    api_database.ping()


def test_slow_statements_are_stopped(api_database: Database) -> None:
    with api_database.transaction() as connection:
        assert connection.scalar(text("SHOW statement_timeout")) == "3s"

    with (  # noqa: PT012 - the error leaves through the transaction
        pytest.raises(DatabaseUnavailableError),
        api_database.transaction() as connection,
    ):
        connection.execute(text("SET LOCAL statement_timeout = '50ms'"))
        connection.execute(text("SELECT pg_sleep(5)"))


def test_statements_are_never_prepared(api_database: Database) -> None:
    # Neon's pooler can give each transaction another server connection, where a statement that
    # was prepared earlier doesn't exist. By default psycopg prepares one after five uses.
    with api_database.transaction() as connection:
        for _ in range(20):
            connection.execute(text("SELECT 1"))
        prepared = connection.scalar(text("SELECT count(*) FROM pg_prepared_statements"))

    assert prepared == 0


def test_an_unreachable_database_is_reported() -> None:
    stopped = Database("postgresql://niyam_api@/n?host=/nonexistent")

    with pytest.raises(DatabaseUnavailableError):
        stopped.ping()


def test_a_nonce_works_once(api_database: Database) -> None:
    assert api_database.use_nonce("a" * 32, expires_at=LATER, now=NOW) is True
    assert api_database.use_nonce("a" * 32, expires_at=LATER, now=NOW) is False
    assert api_database.use_nonce("b" * 32, expires_at=LATER, now=NOW) is True


def test_two_simultaneous_uses_of_a_nonce_give_one_success(api_database: Database) -> None:
    for attempt in range(20):
        start = Barrier(2)

        def use(nonce: str = f"{attempt:032x}", start: Barrier = start) -> bool:
            start.wait(timeout=10)
            return api_database.use_nonce(nonce, expires_at=LATER, now=NOW)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [future.result() for future in [pool.submit(use), pool.submit(use)]]

        assert sorted(results) == [False, True]


def test_only_expired_nonces_are_deleted(api_database: Database, database: DatabaseUrls) -> None:
    api_database.use_nonce("a" * 32, expires_at=NOW, now=NOW)
    api_database.use_nonce("b" * 32, expires_at=LATER, now=NOW)

    api_database.use_nonce("c" * 32, expires_at=LATER, now=NOW + timedelta(seconds=1))

    owner = create_engine(database.owner)
    with owner.connect() as connection:
        left = connection.scalars(text("SELECT nonce FROM request_nonces ORDER BY nonce")).all()
    owner.dispose()
    assert left == ["b" * 32, "c" * 32]
