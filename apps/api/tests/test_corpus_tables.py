"""Tests for migrations 0002 and 0003: the API only reads, and a finished release never changes."""

import pytest
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.pool import NullPool

from local_postgres import DatabaseUrls

TABLES = (
    "instruments",
    "paragraphs",
    "paragraph_versions",
    "footnotes",
    "releases",
    "release_items",
    "live_release",
    "pieces",
    "vectors",
    "release_pieces",
    "release_links",
)
SHA = "a" * 64
RELEASE = (
    "INSERT INTO releases (release_id, state, created_at) VALUES ('2027.01', 'building', now())"
)
FILL = f"""
INSERT INTO instruments VALUES
    ('lib', '{SHA}', 'Libraries', 'Books', 'Title', 'LIB/1', 'https://x', NULL, NULL, now());
INSERT INTO paragraphs VALUES ('lib/1', 'lib', NULL), ('lib/1(1)', 'lib', 'lib/1');
INSERT INTO paragraph_versions VALUES
    ('lib/1', 1, 'lib', '{SHA}', 'paragraph', '[]', 'X', 'x', NULL, NULL, NULL, NULL, now(), NULL,
     '{SHA}');
INSERT INTO footnotes VALUES ('lib', '{SHA}', 1, '1', 'A note', NULL, NULL, NULL, NULL, '[]');
{RELEASE};
INSERT INTO release_items VALUES ('2027.01', 'lib/1', 1);
UPDATE releases
    SET state = 'candidate', manifest = '{{}}', manifest_sha256 = '{SHA}', review = '[]';
"""  # noqa: S608 - fixed text


@pytest.fixture
def filled(database: DatabaseUrls) -> DatabaseUrls:
    """A database with one small release that was built."""
    run(database, FILL)
    return database


def run(database: DatabaseUrls, statement: str, *, as_api: bool = False) -> None:
    engine = create_engine(database.api if as_api else database.owner, poolclass=NullPool)
    with engine.begin() as connection:
        _execute(connection, statement)


def _execute(connection: Connection, statements: str) -> None:
    for statement in filter(str.strip, statements.split(";\n")):
        connection.execute(text(statement.replace(":", r"\:")))


@pytest.mark.parametrize("table", TABLES)
def test_the_api_role_can_read_but_not_write(database: DatabaseUrls, table: str) -> None:
    run(database, f"SELECT * FROM {table}", as_api=True)  # noqa: S608 - a name from the list above
    engine = create_engine(database.owner, poolclass=NullPool)
    with engine.connect() as connection:
        column = connection.scalar(
            text("SELECT column_name FROM information_schema.columns WHERE table_name = :table"),
            {"table": table},
        )
    for statement in (
        f"INSERT INTO {table} DEFAULT VALUES",
        f"UPDATE {table} SET {column} = NULL",  # noqa: S608
        f"DELETE FROM {table}",  # noqa: S608
        f"TRUNCATE {table} CASCADE",
        f"DROP TABLE {table} CASCADE",
        f"ALTER TABLE {table} DISABLE TRIGGER ALL",
    ):
        with pytest.raises(ProgrammingError, match=r"permission denied|must be owner"):
            run(database, statement, as_api=True)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE paragraph_versions SET text_exact = 'Y'",
        "UPDATE paragraph_versions SET valid_to = now(), to_basis = '{}'",
        "DELETE FROM paragraph_versions",
        "TRUNCATE paragraph_versions CASCADE",
        "UPDATE paragraphs SET parent_id = NULL",
        "UPDATE instruments SET title = 'Y'",
        "UPDATE footnotes SET text_exact = 'Y'",
        "UPDATE release_items SET version = 1",
        "DELETE FROM release_items",
        "INSERT INTO release_items VALUES ('2027.01', 'lib/1', 1)",
        "UPDATE releases SET manifest = '{\"a\": 1}'",
        "UPDATE releases SET review = '[1]'",
        "DELETE FROM releases",
    ],
)
def test_not_even_the_owner_can_change_a_release_that_was_built(
    filled: DatabaseUrls, statement: str
) -> None:
    with pytest.raises(IntegrityError, match=r"never changes|is not being built"):
        run(filled, statement)


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO releases (release_id, state, created_at) VALUES ('first', 'building', now())",
        "INSERT INTO releases (release_id, state, created_at) VALUES ('2027.02', 'ready', now())",
        "INSERT INTO releases (release_id, state, created_at)"
        " VALUES ('2027.02', 'candidate', now())",
        "UPDATE releases SET state = 'live'",
        "INSERT INTO live_release VALUES (false, '2027.01')",
        "INSERT INTO live_release VALUES (true, '2027.09')",
        "INSERT INTO paragraphs VALUES ('lib/2', 'other', NULL)",
    ],
)
def test_impossible_rows_are_refused(filled: DatabaseUrls, statement: str) -> None:
    with pytest.raises(IntegrityError):
        run(filled, statement)


@pytest.mark.parametrize(
    "dates",
    [
        "'2027-04-01', '{}', '2027-04-01', '{}', now(), NULL",
        "'2027-04-01', NULL, NULL, NULL, now(), NULL",
        "'2027-04-01', '{}', '2028-04-01', NULL, now(), NULL",
        "NULL, NULL, NULL, NULL, now(), now()",
    ],
    ids=["an end that isn't later", "no basis", "an end without a basis", "never known"],
)
def test_impossible_dates_are_refused(filled: DatabaseUrls, dates: str) -> None:
    with pytest.raises(IntegrityError, match="check constraint"):
        run(
            filled,
            "INSERT INTO paragraph_versions VALUES"  # noqa: S608 - fixed text
            f" ('lib/1', 2, 'lib', '{SHA}', 'paragraph', '[]', 'X', 'x', {dates}, '{'b' * 64}')",
        )


def test_no_status_is_stored(database: DatabaseUrls) -> None:
    engine = create_engine(database.owner, poolclass=NullPool)
    with engine.connect() as connection:
        found = connection.scalars(
            text(
                "SELECT table_name FROM information_schema.columns"
                " WHERE table_schema = 'public' AND column_name LIKE '%status%'"
            )
        ).all()
    assert found == []
