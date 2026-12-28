"""Tests for the demo: it answers from invented rules, says so, and can't run in production."""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import URL

import demo_api
from demo_api import NotLocalError, demo_asking, demo_release, require_local
from fake_edge import signed_headers
from fake_release import FakeRelease
from http_client import get
from image_files import problems
from niyam_api.answer_store import Accepted, Ask
from niyam_api.database import Database
from niyam_api.schemas import AnswerOut
from niyam_api.signing import RequestParts
from niyam_api.states import State
from niyam_core.clock import SystemClock
from niyam_core.entities import Entity
from processes import running_api

KEY = bytes([1, 2] * 16)
META = RequestParts("GET", b"/api/v1/meta", b"", b"")


@pytest.fixture(scope="module")
def release(postgres: URL, tmp_path_factory: pytest.TempPathFactory) -> Iterator[FakeRelease]:
    with demo_release(postgres, tmp_path_factory.mktemp("demo")) as release:
        yield release


def answer(release: FakeRelease, question: str) -> AnswerOut:
    release.forget_questions()
    database = Database(release.urls.api.render_as_string(hide_password=False))
    asking = demo_asking(database, KEY)
    ask = Ask(uuid4(), uuid4().hex, "127.0.0.1", question, Entity.NBFC, date(2027, 1, 5), False)
    accepted = asking.ask(ask)
    assert isinstance(accepted, Accepted)
    asking.close(wait=True)
    shown = asking.show(accepted.answer_id)
    database.close()
    assert shown
    return shown


@pytest.mark.parametrize(
    ("question", "number"),
    [
        ("What is the fee for a late book?", "2"),
        ("How long must a library keep the record of a loan?", "3"),
        ("May a visitor borrow a map?", "5"),
    ],
)
def test_it_answers_from_the_invented_rules(
    release: FakeRelease, monkeypatch: pytest.MonkeyPatch, question: str, number: str
) -> None:
    monkeypatch.setattr(demo_api, "THINKING_SECONDS", 0)
    shown = answer(release, question)

    assert (shown.state, shown.reason) == (State.ANSWERED, None)
    assert shown.paragraphs[0].number == number


def test_it_refuses_what_the_rules_do_not_cover(
    release: FakeRelease, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(demo_api, "THINKING_SECONDS", 0)
    shown = answer(release, "When do elephants sleep?")

    assert (shown.state, shown.reason) == (State.REFUSED, "not_covered")
    assert shown.paragraphs


def test_the_program_says_that_it_is_a_demo(release: FakeRelease, tmp_path: Path) -> None:
    release.forget_questions()
    with (
        (tmp_path / "log").open("w") as log,
        running_api(release.urls.api, KEY.hex(), log, is_demo=True) as port,
    ):
        signed = signed_headers(KEY, META, at=SystemClock().now())
        reply = get(port, "/api/v1/meta", {name.decode(): one.decode() for name, one in signed})

    meta = json.loads(reply.body)
    assert (meta["is_demo"], meta["takes_questions"]) == (True, True)
    assert "DEMO: invented rules" in (tmp_path / "log").read_text()


@pytest.mark.parametrize(
    "address",
    [
        "postgresql://niyam_api:x@db.example/niyam",
        "postgresql://niyam_api@localhost/niyam",
        "postgresql://niyam_api@/niyam?host=db.example",
        "postgresql://niyam_api@/niyam?host=/tmp&service=other",
        "postgresql://niyam_api@/niyam",
    ],
)
def test_it_refuses_any_other_database(address: str) -> None:
    with pytest.raises(NotLocalError):
        require_local(address)


def test_the_image_has_none_of_it() -> None:
    app = "opt/niyam/niyam_api/app.py"
    assert problems([app]) == []
    for name in ("demo_api", "fake_release", "fake_workers_ai"):
        assert Path(demo_api.__file__).with_name(f"{name}.py").is_file()
        assert problems([app, f"app/devtools/{name}.py"])
