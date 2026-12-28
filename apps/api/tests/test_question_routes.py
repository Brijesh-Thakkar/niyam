"""Tests for asking and reading an answer over HTTP, as the Worker does it."""

import asyncio
import json
import logging
from collections.abc import Callable, Iterator
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI

from fake_answering import ASKED, NOW
from fake_edge import CLIENT_IP, Response, call, signed_headers
from fake_release import FakeRelease, fake_asking
from niyam_api.app import create_app
from niyam_api.asking import Asking
from niyam_api.database import Database
from niyam_api.signing import RequestParts
from niyam_core.clock import FixedClock

KEY = bytes([1, 2] * 16)
PATH = b"/api/v1/questions"
type Send = Callable[..., Response]


@pytest.fixture
def asking(live: FakeRelease) -> Iterator[Asking]:
    database = Database(live.urls.api.render_as_string(hide_password=False))
    asking = fake_asking(database, FixedClock(NOW), KEY, live.floor)
    yield asking
    asking.close(wait=True)
    database.close()


@pytest.fixture
def app(asking: Asking) -> FastAPI:
    return create_app(
        signing_keys=[KEY], database=asking._database, clock=FixedClock(NOW), asking=asking
    )


def body(**changes: object) -> dict[str, object]:
    return {
        "question": ASKED,
        "entity_type": "commercial_bank",
        "as_of": "2027-01-05",
        "is_confirmed": False,
        "turnstile_token": uuid4().hex,
        "idempotency_key": str(uuid4()),
        **changes,
    }


def post(app: FastAPI, sent: object, content_type: bytes = b"application/json") -> Response:
    content = sent if isinstance(sent, bytes) else json.dumps(sent).encode()
    parts = RequestParts("POST", PATH, b"", content)
    headers = [*signed_headers(KEY, parts, at=NOW), (b"content-type", content_type)]
    return asyncio.run(call(app, parts, headers))


def get(app: FastAPI, path: str) -> Response:
    parts = RequestParts("GET", path.encode(), b"", b"")
    return asyncio.run(call(app, parts, signed_headers(KEY, parts, at=NOW)))


def code_of(response: Response) -> tuple[int, str]:
    return response.status, response.json()["error"]["code"]


def test_a_question_is_accepted_and_then_answered(app: FastAPI, asking: Asking) -> None:
    accepted = post(app, body())
    assert accepted.status == 202
    assert set(accepted.json()) == {"answer_id", "state"}
    asking.close(wait=True)

    answer = get(app, f"/api/v1/answers/{accepted.json()['answer_id']}")
    assert answer.status == 200
    shown = answer.json()
    assert shown["state"] == "answered"
    assert shown["claims"][0]["text"] == "The fee for a late book is cb coins."
    assert shown["paragraphs"][0]["paragraph_id"] == "cb-kyc-2025/2"
    assert shown["paragraphs"][0]["status"] == "in_force"


def test_meta_shows_the_live_release(app: FastAPI, live: FakeRelease) -> None:
    before = get(app, "/api/v1/meta").json()
    post(app, body())
    after = get(app, "/api/v1/meta").json()

    assert before["release"]["release_id"] == live.name
    assert before["release"]["corpus_date"] == "2027-01-05"
    assert "commercial_bank" in before["release"]["entity_types"]
    assert (before["takes_questions"], before["is_demo"]) == (True, False)
    assert after["questions_left_today"] < before["questions_left_today"] <= 16


@pytest.mark.parametrize(
    "change",
    [
        {"entity_type": None},
        {"entity_type": "bank"},
        {"entity_type": "Commercial Banks"},
        {"as_of": "05-01-2027"},
        {"as_of": "2027-02-30"},
        {"as_of": 1},
        {"as_of": "1999-12-31"},
        {"is_confirmed": "false"},
        {"turnstile_token": ""},
        {"turnstile_token": "x" * 2_049},
        {"idempotency_key": "1"},
        {"question": 5},
        {"question": "x" * 4_001},
        {"surprise": "my-private-value"},
    ],
)
def test_a_body_that_does_not_match_is_refused(app: FastAPI, change: dict[str, object]) -> None:
    response = post(app, body(**change))

    assert code_of(response) == (422, "invalid_request")
    assert b"my-private-value" not in response.body


def test_a_missing_token_is_refused(app: FastAPI, live: FakeRelease) -> None:
    sent = body()
    del sent["turnstile_token"]

    assert post(app, sent).status == 422
    assert live.run("SELECT * FROM answers") == []


@pytest.mark.parametrize("sent", [b"", b"{", b"[]", b'{"question": "\\ud800"}', b"\xff"])
def test_a_body_that_is_not_json_is_refused(app: FastAPI, sent: bytes) -> None:
    assert post(app, sent).status == 422


def test_another_content_type_is_refused(app: FastAPI) -> None:
    assert post(app, body(), b"text/plain").status == 422


def test_a_reused_token_and_a_reused_key(app: FastAPI) -> None:
    first = body()
    accepted = post(app, first)

    again = post(app, first)
    same_token = post(app, body(turnstile_token=first["turnstile_token"]))
    same_key = post(app, {**first, "question": "What is the fee for a day?"})

    assert again.json()["answer_id"] == accepted.json()["answer_id"]
    assert code_of(same_token) == (403, "bot_check_failed")
    assert code_of(same_key) == (409, "key_reused")


def test_the_sixth_question_in_an_hour_says_which_limit(app: FastAPI) -> None:
    states = [post(app, body()).json()["state"] for _ in range(5)]
    sixth = post(app, body())

    assert "limit_reached" not in states
    assert (sixth.status, sixth.json()["state"]) == (202, "limit_reached")
    shown = get(app, f"/api/v1/answers/{sixth.json()['answer_id']}").json()
    assert (shown["reason"], shown["claims"]) == ("visitor_hour", [])


def test_a_question_that_must_stop_says_why(app: FastAPI) -> None:
    response = post(app, body(question="My PAN is ABCPE1234F. What is the fee?"))
    stop = response.json()["stop"]

    assert (response.status, stop["problem"], stop["named"]) == (422, "personal_data", [])
    assert "ABCPE1234F" not in response.body.decode()


@pytest.mark.parametrize("switch", ["model_calls", "rule_text"])
def test_each_switch_closes_the_questions_and_nothing_else(
    app: FastAPI, live: FakeRelease, switch: str
) -> None:
    live.run("UPDATE switches SET is_on = false WHERE name = :name", name=switch)
    meta = get(app, "/api/v1/meta")

    assert code_of(post(app, body())) == (503, "asking_is_off")
    assert (meta.status, meta.json()["takes_questions"]) == (200, False)
    assert meta.json()["release"]["release_id"] == live.name


@pytest.mark.parametrize(
    "name", ["ans_" + "0" * 32, "ans_1", "ans_" + "0" * 32 + "%0A", "%00", "ans_" + "A" * 32]
)
def test_an_unknown_answer_is_not_found(app: FastAPI, name: str) -> None:
    assert code_of(get(app, f"/api/v1/answers/{name}")) == (404, "not_found")


def test_meta_deletes_old_visitors(app: FastAPI, live: FakeRelease) -> None:
    old = NOW - timedelta(hours=24)
    live.run("INSERT INTO recent_visitors VALUES (repeat('a', 64), :old)", old=old)
    get(app, "/api/v1/meta")

    assert live.run("SELECT * FROM recent_visitors") == []


def test_nothing_private_is_logged(
    app: FastAPI, asking: Asking, caplog: pytest.LogCaptureFixture
) -> None:
    sent = body(question="What does the zanzibar rule say?", turnstile_token="my-secret")  # noqa: S106
    with caplog.at_level(logging.DEBUG):
        post(app, sent)
        post(app, sent | {"question": "Another zanzibar?"})
        post(app, sent | {"surprise": 1})
        asking.close(wait=True)

    everything = str([vars(one) for one in caplog.records]) + caplog.text
    for private in ("zanzibar", "my-secret", CLIENT_IP, str(sent["idempotency_key"])):
        assert private not in everything
