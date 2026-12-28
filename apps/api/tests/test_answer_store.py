"""Tests for the limits, the states and the clean-up, with real Postgres (SEC-26 to SEC-29)."""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from local_postgres import DatabaseUrls
from niyam_api.answer_store import (
    NEURONS_A_DAY,
    QUESTIONS_A_DAY,
    Accepted,
    AnswerStore,
    Ask,
    KeyReusedError,
    NotRunningError,
    Record,
    Switch,
    TokenUsedError,
)
from niyam_api.database import Database
from niyam_api.private_hashes import PrivateHashes
from niyam_api.states import FINAL, State, before
from niyam_core.clock import FixedClock
from niyam_core.entities import Entity

KEY, OLD_KEY = bytes([1, 2] * 16), bytes([3, 4] * 16)
NOW = datetime(2027, 1, 5, 12, tzinfo=UTC)
RELEASE = "2027.01"
SECRET_QUESTION = "What does the zanzibar rule say?"  # noqa: S105
type At = Callable[..., AnswerStore]


@pytest.fixture
def urls(database: DatabaseUrls) -> DatabaseUrls:
    owner(
        database,
        "INSERT INTO releases (release_id, state, created_at)"
        " VALUES ('2027.01', 'building', now())",
    )
    return database


@pytest.fixture
def at(urls: DatabaseUrls) -> Iterator[At]:
    """The store as the API uses it, after some time."""
    opened = Database(urls.api.render_as_string(hide_password=False))

    def at(later: timedelta = timedelta(), keys: tuple[bytes, ...] = (KEY,)) -> AnswerStore:
        return AnswerStore(opened, FixedClock(NOW + later), PrivateHashes(keys))

    yield at
    opened.close()


def owner(urls: DatabaseUrls, statement: str) -> list[Any]:
    engine = create_engine(urls.owner, poolclass=NullPool)
    with engine.begin() as connection:
        done = connection.execute(text(statement))
        return list(done.mappings()) if done.returns_rows else []


def new(visitor: int = 1, **changes: Any) -> Ask:  # noqa: ANN401
    ask = Ask(
        idempotency_key=uuid4(),
        token=uuid4().hex,
        client_ip=f"203.0.113.{visitor}",
        question=SECRET_QUESTION,
        entity=Entity.NBFC,
        as_of=date(2027, 1, 5),
        is_confirmed=False,
    )
    return replace(ask, **changes)


def accept(store: AnswerStore, ask: Ask | None = None, most: float = 100) -> Accepted:
    return store.accept(ask or new(), RELEASE, most)


def read(urls: DatabaseUrls, answer_id: str) -> dict[str, Any]:
    (row,) = owner(urls, f"SELECT * FROM answers WHERE answer_id = '{answer_id}'")  # noqa: S608
    return dict(row)


def neurons_today(urls: DatabaseUrls) -> int:
    (row,) = owner(urls, "SELECT neurons FROM daily_use")
    return int(row["neurons"])


# The limits


def test_the_sixth_question_in_an_hour_is_refused(at: At, urls: DatabaseUrls) -> None:
    for minute in range(5):
        assert accept(at(timedelta(minutes=minute))).state is State.QUEUED

    sixth = accept(at(timedelta(minutes=59)))
    assert sixth.state is State.LIMIT_REACHED
    assert read(urls, sixth.answer_id)["reason"] == "visitor_hour"
    assert accept(at(timedelta(minutes=59)), new(visitor=2)).state is State.QUEUED
    # The first of the five is an hour old now, and the refused one never counted.
    assert accept(at(timedelta(minutes=60))).state is State.QUEUED
    assert accept(at(timedelta(minutes=60))).state is State.LIMIT_REACHED


def test_the_hour_goes_on_over_midnight_and_a_new_signing_key(at: At) -> None:
    before_midnight = timedelta(hours=11, minutes=50)
    for _ in range(5):
        accept(at(before_midnight, (OLD_KEY,)))

    after = at(before_midnight + timedelta(minutes=20), (KEY, OLD_KEY))
    assert accept(after).state is State.LIMIT_REACHED


def test_one_network_is_one_visitor(at: At) -> None:
    for number in range(5):
        accept(at(), new(client_ip=f"2001:db8:0:1::{number}"))

    assert accept(at(), new(client_ip="2001:db8:0:1:ffff::9")).state is State.LIMIT_REACHED
    assert accept(at(), new(client_ip="2001:db8:0:2::1")).state is State.QUEUED


def test_an_ipv4_address_counts_the_same_inside_ipv6() -> None:
    hashes = PrivateHashes([KEY])

    assert hashes.visitor("::ffff:203.0.113.7", NOW) == hashes.visitor("203.0.113.7", NOW)


def test_the_last_question_of_the_day_and_the_next_day(at: At, urls: DatabaseUrls) -> None:
    for visitor in range(QUESTIONS_A_DAY):
        assert accept(at(), new(visitor)).state is State.QUEUED

    refused = accept(at(), new(200))
    assert read(urls, refused.answer_id)["reason"] == "questions_day"
    assert accept(at(timedelta(hours=11, minutes=59)), new(201)).state is State.LIMIT_REACHED
    assert accept(at(timedelta(hours=12)), new(202)).state is State.QUEUED


def test_neurons_are_counted_at_the_highest_estimate(at: At, urls: DatabaseUrls) -> None:
    accept(at(), new(1), most=NEURONS_A_DAY - 100.5)
    assert neurons_today(urls) == NEURONS_A_DAY - 100

    refused = accept(at(), new(2), most=100.5)
    assert read(urls, refused.answer_id)["reason"] == "neurons_day"
    assert accept(at(), new(3), most=100).state is State.QUEUED
    assert neurons_today(urls) == NEURONS_A_DAY


@pytest.mark.parametrize("limit", ["questions", "neurons", "visitor"])
def test_two_last_questions_at_the_same_moment_give_one(
    at: At, urls: DatabaseUrls, limit: str
) -> None:
    store = at()
    if limit == "visitor":
        for _ in range(4):
            accept(store)
    else:
        used = (QUESTIONS_A_DAY - 1, 0) if limit == "questions" else (0, NEURONS_A_DAY - 100)
        owner(urls, f"INSERT INTO daily_use VALUES ('2027-01-05', {used[0]}, {used[1]})")  # noqa: S608
    start = Barrier(2)

    def race(ask: Ask) -> State:
        start.wait(timeout=10)
        return accept(store, ask).state

    visitors = (1, 1) if limit == "visitor" else (1, 2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        states = list(pool.map(race, [new(one) for one in visitors]))

    assert sorted(states) == [State.LIMIT_REACHED, State.QUEUED]


def test_what_is_left_today(at: At, urls: DatabaseUrls) -> None:
    def left() -> int:
        store = at()
        with store._database.transaction() as connection:
            return store.questions_left(connection, 500)

    assert left() == 16  # 8,000 neurons, if every answer used the most
    owner(urls, "INSERT INTO daily_use VALUES ('2027-01-05', 39, 1000)")
    assert left() == 1
    owner(urls, "UPDATE daily_use SET questions = 3, neurons = 8000")
    assert left() == 0


# The same request twice


def test_the_same_request_gives_the_same_answer_and_counts_once(at: At, urls: DatabaseUrls) -> None:
    ask = new()
    first = accept(at(), ask)
    again = accept(at(), ask)
    with_a_new_token = accept(at(), replace(ask, token="another"))  # noqa: S106

    assert (again.answer_id, again.is_new) == (first.answer_id, False)
    assert with_a_new_token.answer_id == first.answer_id
    assert owner(urls, "SELECT questions FROM daily_use") == [{"questions": 1}]


@pytest.mark.parametrize(
    "change", [{"question": "Another?"}, {"entity": Entity.COMMERCIAL_BANK}, {"is_confirmed": True}]
)
def test_a_key_with_another_question_is_refused(at: At, change: dict[str, Any]) -> None:
    ask = new()
    accept(at(), ask)

    with pytest.raises(KeyReusedError):
        accept(at(), replace(ask, **change))


def test_a_reused_token_is_refused_and_counts_nothing(at: At, urls: DatabaseUrls) -> None:
    first = new()
    accept(at(), first)

    with pytest.raises(TokenUsedError):
        accept(at(), new(2, token=first.token))
    assert owner(urls, "SELECT questions FROM daily_use") == [{"questions": 1}]


def test_one_token_at_the_same_moment_works_once(at: At) -> None:
    store, start = at(), Barrier(2)

    def race(visitor: int) -> bool:
        start.wait(timeout=10)
        try:
            accept(store, new(visitor, token="same"))  # noqa: S106
        except TokenUsedError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(race, [1, 2])) == [False, True]


# The states


def walk(store: AnswerStore, answer_id: str, *states: State) -> None:
    for state in states:
        store.move(answer_id, state)


STEPS = (State.CHECKING, State.SEARCHING, State.WRITING, State.VERIFYING)


def test_a_finished_answer_is_corrected_to_its_real_neurons(at: At, urls: DatabaseUrls) -> None:
    store = at()
    accepted = accept(store, most=500)
    walk(store, accepted.answer_id, *STEPS)
    record = Record(
        RELEASE,
        shown={"claims": []},
        evidence=["a/1@v1"],
        checks={"dropped": []},
        models={"writer": "w"},
        prompts={"p": "0"},
        tokens_in=10,
        tokens_out=5,
        neurons=88.2,
        ms=1200,
    )
    store.finish(accepted.answer_id, State.ANSWERED, None, record)

    kept = read(urls, accepted.answer_id)
    assert neurons_today(urls) == 89
    assert (kept["state"], kept["evidence"], kept["neurons"]) == ("answered", ["a/1@v1"], 88.2)
    with pytest.raises(NotRunningError):
        store.finish(accepted.answer_id, State.FAILED, "error", record)
    assert neurons_today(urls) == 89


@given(st.sampled_from(State), st.sampled_from(State))
def test_no_state_follows_a_final_one_and_none_goes_back(first: State, second: State) -> None:
    if first.value in before(second):
        assert first not in FINAL
        assert second in FINAL or list(State).index(second) == list(State).index(first) + 1


def test_a_step_that_may_not_follow_is_refused(at: At) -> None:
    store = at()
    answer_id = accept(store).answer_id

    with pytest.raises(NotRunningError):
        store.move(answer_id, State.WRITING)
    with pytest.raises(NotRunningError):
        store.finish(answer_id, State.ANSWERED, None, Record(RELEASE, shown={}))


def test_an_answer_that_stopped_halfway_has_failed_after_3_minutes(
    at: At, urls: DatabaseUrls
) -> None:
    answer_id = accept(at(), most=300).answer_id
    walk(at(), answer_id, *STEPS[:2])

    def state(later: timedelta) -> tuple[str, str | None]:
        store = at(later)
        with store._database.transaction() as connection:
            row = store.read(connection, answer_id)
        assert row
        return row["state"], row["reason"]

    assert state(timedelta(seconds=179)) == ("searching", None)
    assert state(timedelta(seconds=180)) == ("failed", "stopped")
    assert neurons_today(urls) == 300  # nobody knows what it really used
    with pytest.raises(NotRunningError):
        at(timedelta(seconds=181)).move(answer_id, State.WRITING)


def test_a_result_that_comes_too_late_is_not_kept(at: At) -> None:
    answer_id = accept(at()).answer_id
    walk(at(), answer_id, *STEPS)

    with pytest.raises(NotRunningError):
        at(timedelta(minutes=3)).finish(answer_id, State.ANSWERED, None, Record(RELEASE, shown={}))


# What is kept, and for how long


def test_old_rows_are_deleted_and_never_read(at: At, urls: DatabaseUrls) -> None:
    ask = new()
    answer_id = accept(at(), ask).answer_id

    def count(table: str) -> int:
        return len(owner(urls, f"SELECT 1 FROM {table}"))  # noqa: S608

    at(timedelta(hours=23)).clean()
    assert (count("recent_visitors"), count("used_tokens")) == (1, 1)
    at(timedelta(hours=24)).clean()
    assert (count("recent_visitors"), count("used_tokens"), count("answers")) == (0, 0, 1)

    month = at(timedelta(days=30))
    with month._database.transaction() as connection:
        assert month.read(connection, answer_id) is None
    month.clean()
    assert count("answers") == 0


def test_nothing_private_is_stored(at: At, urls: DatabaseUrls) -> None:
    ask = new(client_ip="203.0.113.77", token="my-secret-token")  # noqa: S106
    accept(at(), ask)

    tables = ("answers", "recent_visitors", "used_tokens", "daily_use")
    everything = str([owner(urls, f"SELECT * FROM {table}") for table in tables])  # noqa: S608
    for private in ("zanzibar", "203.0.113.77", "my-secret-token"):
        assert private not in everything
        assert private not in repr(ask)


def test_a_visitor_has_another_hash_every_day_and_with_every_key() -> None:
    today = PrivateHashes([KEY]).visitor("203.0.113.7", NOW)
    tomorrow = PrivateHashes([KEY]).visitor("203.0.113.7", NOW + timedelta(days=1))
    other_key = PrivateHashes([OLD_KEY]).visitor("203.0.113.7", NOW)

    assert len({*today, *tomorrow, *other_key}) == 3


# The switches


def test_a_switch_works_at_once(at: At, urls: DatabaseUrls) -> None:
    store = at()
    assert store.is_on(Switch.MODEL_CALLS)
    assert store.is_on(Switch.RULE_TEXT)

    owner(urls, "UPDATE switches SET is_on = false WHERE name = 'model_calls'")
    assert not store.is_on(Switch.MODEL_CALLS)
    owner(urls, "DELETE FROM switches")
    assert not store.is_on(Switch.RULE_TEXT)
