"""Tests for migrations and the API role's rights (SEC-19)."""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from sqlalchemy import URL, Connection, create_engine, inspect, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.pool import NullPool

from local_postgres import DatabaseUrls
from niyam_api.migrate import downgrade, main, upgrade


@contextmanager
def connect(url: URL) -> Iterator[Connection]:
    engine = create_engine(url, poolclass=NullPool)
    with engine.connect() as connection:
        yield connection


def tables(url: URL) -> set[str]:
    with connect(url) as connection:
        return set(inspect(connection).get_table_names())


def test_upgrade_creates_the_nonce_table(empty_database: DatabaseUrls) -> None:
    upgrade(empty_database.owner)

    with connect(empty_database.owner) as connection:
        found = inspect(connection)
        assert found.get_pk_constraint("request_nonces")["constrained_columns"] == ["nonce"]
        columns = {column["name"]: column for column in found.get_columns("request_nonces")}
        assert set(columns) == {"nonce", "expires_at"}
        assert columns["expires_at"]["type"].timezone is True  # type: ignore[attr-defined]
        assert columns["expires_at"]["nullable"] is False
        indexed = [index["column_names"] for index in found.get_indexes("request_nonces")]
        assert indexed == [["expires_at"]]


def test_downgrade_and_a_second_upgrade_work(empty_database: DatabaseUrls) -> None:
    upgrade(empty_database.owner)
    downgrade(empty_database.owner)
    assert tables(empty_database.owner) == {"alembic_version"}

    upgrade(empty_database.owner)
    assert "request_nonces" in tables(empty_database.owner)


def test_migrations_do_not_need_a_superuser(empty_database: DatabaseUrls) -> None:
    with connect(empty_database.owner) as connection:
        assert (
            connection.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname = user")) is False
        )


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO request_nonces VALUES ('n', now()) ON CONFLICT DO NOTHING",
        "DELETE FROM request_nonces WHERE expires_at < now()",
    ],
    ids=["insert", "delete expired"],
)
def test_the_api_role_can_do_its_job(database: DatabaseUrls, statement: str) -> None:
    with connect(database.api) as connection:
        connection.execute(text(statement))


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE extra (id int)",
        "CREATE TEMPORARY TABLE extra (id int)",
        "CREATE SCHEMA extra",
        "ALTER TABLE request_nonces ADD COLUMN extra int",
        "DROP TABLE request_nonces",
        "TRUNCATE request_nonces",
        "UPDATE request_nonces SET expires_at = now()",
        "SELECT nonce FROM request_nonces",
        "SELECT * FROM alembic_version",
        "CREATE ROLE extra",
    ],
)
def test_the_api_role_is_refused_everything_else(database: DatabaseUrls, statement: str) -> None:
    with (
        connect(database.api) as connection,
        pytest.raises(ProgrammingError, match=r"permission denied|must be owner"),
    ):
        connection.execute(text(statement))


def test_the_command_reads_the_owner_url(
    empty_database: DatabaseUrls, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = empty_database.owner.render_as_string(hide_password=False)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", url)

    main()

    assert "request_nonces" in tables(empty_database.owner)


def test_the_command_needs_the_owner_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MIGRATION_DATABASE_URL", raising=False)

    with pytest.raises(SystemExit, match="MIGRATION_DATABASE_URL"):
        main()
