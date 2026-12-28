"""Tests for migration 0004: the API's rights, and what the tables refuse (SEC-19, ANS-14)."""

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.pool import NullPool

from local_postgres import DatabaseUrls

RELEASE = (
    "INSERT INTO releases (release_id, state, created_at) VALUES ('2027.01', 'building', now())"
)
ANSWER = """
INSERT INTO answers (answer_id, idempotency_key, request_hmac, entity, as_of, release_id,
    created_at, neurons_reserved, state, reason, finished_at)
VALUES ('{id}', gen_random_uuid(), repeat('a', 64), 'nbfc', '2027-01-05', '2027.01',
    now(), 1, {state})
"""
ID = "ans_" + "1" * 32


@pytest.fixture
def filled(database: DatabaseUrls) -> DatabaseUrls:
    run(database, RELEASE)
    run(database, ANSWER.format(id=ID, state="'queued', NULL, NULL"))
    return database


def run(database: DatabaseUrls, statement: str, *, as_api: bool = False) -> None:
    engine = create_engine(database.api if as_api else database.owner, poolclass=NullPool)
    with engine.begin() as connection:
        connection.execute(text(statement))


@pytest.mark.parametrize(
    "statement",
    [
        ANSWER.format(id="ans_" + "2" * 32, state="'queued', NULL, NULL"),
        "SELECT * FROM answers",
        "UPDATE answers SET state = 'checking'",
        "DELETE FROM answers WHERE created_at < now()",
        "INSERT INTO recent_visitors VALUES (repeat('a', 64), now())",
        "DELETE FROM recent_visitors WHERE asked_at < now()",
        "INSERT INTO used_tokens VALUES (repeat('a', 64), now()) ON CONFLICT DO NOTHING",
        "DELETE FROM used_tokens WHERE used_at < now()",
        "INSERT INTO daily_use VALUES ('2027-01-05', 1, 1) ON CONFLICT DO NOTHING",
        "UPDATE daily_use SET questions = questions + 1, neurons = neurons + 1",
        "SELECT * FROM switches",
    ],
)
def test_the_api_can_do_its_job(filled: DatabaseUrls, statement: str) -> None:
    run(filled, statement, as_api=True)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE switches SET is_on = true",
        "INSERT INTO switches VALUES ('rule_text', true)",
        "DELETE FROM switches",
        "DELETE FROM daily_use",
        "UPDATE daily_use SET day = '2020-01-01'",
        "SELECT token_sha256 FROM used_tokens",
        "UPDATE used_tokens SET used_at = now()",
        "UPDATE recent_visitors SET asked_at = now()",
        "UPDATE answers SET entity = 'x'",
        "UPDATE answers SET created_at = now()",
        "UPDATE answers SET neurons_reserved = 0",
        "TRUNCATE answers",
    ],
)
def test_the_api_is_refused_everything_else(filled: DatabaseUrls, statement: str) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        run(filled, statement, as_api=True)


@pytest.mark.parametrize(
    "state",
    [
        "'waiting', NULL, NULL",
        "'queued', NULL, now()",
        "'answered', NULL, now()",
        "'refused', NULL, now()",
        "'failed', 'stopped', NULL",
    ],
)
def test_an_answer_that_contradicts_itself_is_refused(filled: DatabaseUrls, state: str) -> None:
    with pytest.raises(IntegrityError):
        run(filled, ANSWER.format(id="ans_" + "2" * 32, state=state))


def test_no_column_can_hold_a_question(filled: DatabaseUrls) -> None:
    engine = create_engine(filled.owner, poolclass=NullPool)
    with engine.connect() as connection:
        columns = {one["name"] for one in inspect(connection).get_columns("answers")}

    assert columns == {
        *("answer_id", "idempotency_key", "request_hmac", "entity", "as_of", "release_id"),
        *("created_at", "neurons_reserved", "state", "reason", "finished_at", "shown", "evidence"),
        *("checks", "models", "prompts", "tokens_in", "tokens_out", "neurons", "ms"),
    }


def test_both_switches_start_on(filled: DatabaseUrls) -> None:
    engine = create_engine(filled.owner, poolclass=NullPool)
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT name, is_on FROM switches ORDER BY name")).all()

    assert [tuple(row) for row in rows] == [("model_calls", True), ("rule_text", True)]
