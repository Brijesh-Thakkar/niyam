"""Tests for the background answers, with real Postgres and a fake Cloudflare."""

import json
import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest

from fake_answering import ACCOUNT, ASKED, NOW, TOKEN, quoting_chat
from fake_release import FakeRelease
from fake_workers_ai import FakeAnswer, FakeCloudflare
from niyam_answers.chat import CHECKER_MODEL, WRITER_MODEL
from niyam_answers.exact import Span
from niyam_answers.question import Problem, Stop
from niyam_api.answer_store import Accepted, AnswerStore, Ask, Switch
from niyam_api.answer_view import pieces
from niyam_api.asking import Asking, AskingOffError, GuardedService, TooLateError
from niyam_api.database import Database
from niyam_api.private_hashes import PrivateHashes
from niyam_api.schemas import AnswerOut, Kind
from niyam_api.states import State
from niyam_api.workers_ai import WorkersAi
from niyam_core.clock import FixedClock
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_core.entities import Entity

KEY = bytes([1, 2] * 16)
FEE = "2. The fee for a late book is cb coins."
type Chat = Callable[[str, Mapping[str, Any]], str]
type Make = Callable[..., Asking]


@pytest.fixture
def make(live: FakeRelease) -> Iterator[Make]:
    opened: list[tuple[Asking, Database]] = []

    def make(
        cloudflare: FakeCloudflare | None = None,
        later: timedelta = timedelta(),
        **changes: Any,  # noqa: ANN401
    ) -> Asking:
        used = cloudflare or FakeCloudflare(chat=quoting_chat)
        database = Database(live.urls.api.render_as_string(hide_password=False))
        clock = FixedClock(NOW + later)
        asking = Asking(
            AnswerStore(database, clock, PrivateHashes([KEY])),
            database,
            clock,
            lambda limit: WorkersAi(ACCOUNT, TOKEN, used.connect, limit),
            changes.get("floor", live.floor),
        )
        opened.append((asking, database))
        return asking

    yield make
    for asking, database in opened:
        asking.close(wait=True)
        database.close()


def new(question: str = ASKED, **changes: Any) -> Ask:  # noqa: ANN401
    ask = Ask(
        idempotency_key=uuid4(),
        token=uuid4().hex,
        client_ip="203.0.113.7",
        question=question,
        entity=Entity.COMMERCIAL_BANK,
        as_of=NOW.date(),
        is_confirmed=False,
    )
    return replace(ask, **changes)


def finish(asking: Asking, ask: Ask | None = None) -> AnswerOut:
    """Ask, wait for the end, and look."""
    accepted = asking.ask(ask or new())
    assert isinstance(accepted, Accepted)
    asking.close(wait=True)
    shown = asking.show(accepted.answer_id)
    assert shown
    return shown


def words(answer: AnswerOut) -> str:
    return answer.model_dump_json()


# A question from start to end


def test_an_answer_has_its_claim_and_the_exact_paragraph(make: Make, live: FakeRelease) -> None:
    shown = finish(make())
    (paragraph,) = shown.paragraphs

    assert (shown.state, shown.reason, shown.release_id) == (State.ANSWERED, None, live.name)
    assert [(one.text, one.paragraphs) for one in shown.claims] == [(FEE[3:], (0,))]
    assert (paragraph.paragraph_id, paragraph.number) == ("cb-kyc-2025/2", "2")
    assert paragraph.pieces
    assert "".join(one.text for one in paragraph.pieces) == FEE
    assert [one.kind for one in paragraph.pieces] == [Kind.RULE, Kind.QUOTE]
    assert len(shown.checks_passed) == 8


def test_what_is_kept_has_no_question_and_no_rule(make: Make, live: FakeRelease) -> None:
    finish(make(), new("What is the fee for a late book at the Zanzibar branch?"))
    (kept,) = live.run("SELECT * FROM answers")

    assert "Zanzibar" not in str(kept)
    stored = {name: value for name, value in kept.items() if name != "shown"}
    assert "coins" not in str(stored)
    assert set(kept["shown"]) == {"claims", "conditions", "is_partial", "paragraphs"}  # type: ignore[call-overload]
    assert "text" not in kept["shown"]["paragraphs"][0]  # type: ignore[index]
    assert set(kept["models"]) == {"writer", "checker", "embedding", "reranker"}  # type: ignore[call-overload]
    assert (kept["tokens_in"], kept["tokens_out"]) == (2_000, 200)
    assert kept["evidence"]
    assert kept["prompts"]
    (used,) = live.run("SELECT * FROM daily_use")
    assert 0 < float(str(kept["neurons"])) <= int(str(used["neurons"])) < 100


def test_a_refusal_shows_the_closest_paragraphs(make: Make) -> None:
    shown = finish(make(), new("Should I pay the fee for a late book?"))

    assert (shown.state, shown.reason) == (State.REFUSED, "legal_advice")
    assert (shown.claims, shown.checks_passed) == ((), ())
    assert "cb-kyc-2025/2" in [one.paragraph_id for one in shown.paragraphs]


def test_below_the_floor_no_language_model_is_asked(make: Make, live: FakeRelease) -> None:
    cloudflare = FakeCloudflare(chat=quoting_chat)
    shown = finish(make(cloudflare, floor=replace(live.floor, value=99.0)))

    assert (shown.state, shown.reason) == (State.REFUSED, "not_covered")
    assert WRITER_MODEL not in cloudflare.asked


# What a model says never reaches the page unchecked (SEC-08)


def changed(quote: str, claim: str) -> Chat:
    def chat(model: str, body: Mapping[str, Any]) -> str:
        found = json.loads(quoting_chat(model, body))
        if model == WRITER_MODEL:
            found["quotes"][0]["text"] = quote
            found["claims"][0]["text"] = claim
        return json.dumps(found)

    return chat


def test_a_changed_quote_never_reaches_the_page(make: Make, live: FakeRelease) -> None:
    chat = changed("The fee for a late book is zz coins.", "The fee for a late book is zz coins.")
    shown = finish(make(FakeCloudflare(chat=chat)))

    assert (shown.state, shown.reason) == (State.REFUSED, "weak_evidence")
    assert "zz" not in words(shown)
    assert "zz" not in str(live.run("SELECT * FROM answers"))


def test_the_shown_quote_is_the_text_of_the_database(make: Make) -> None:
    """The model's own spaces are never shown."""
    chat = changed("The  fee for a late   book is cb coins.", FEE[3:])
    shown = finish(make(FakeCloudflare(chat=chat)))

    assert shown.paragraphs[0].pieces
    assert shown.paragraphs[0].pieces[1].text == FEE[3:]


def test_html_from_a_model_stays_plain_text(make: Make) -> None:
    claim = "The fee for a late book is <img src=x onerror=alert()> cb coins."
    shown = finish(
        make(FakeCloudflare(chat=changed(FEE[3:], claim))), new(f"<script>x</script> {ASKED}")
    )

    # Nothing is escaped or removed here. The page only ever writes text.
    assert [one.text for one in shown.claims] == [claim]
    assert "<script>" not in words(shown)


# The two switches


def test_model_calls_stop_in_the_middle_of_an_answer(make: Make, live: FakeRelease) -> None:
    def chat(model: str, body: Mapping[str, Any]) -> str:
        live.run("UPDATE switches SET is_on = false WHERE name = 'model_calls'")
        return quoting_chat(model, body)

    cloudflare = FakeCloudflare(chat=chat)
    asking = make(cloudflare)
    shown = finish(asking)

    assert (shown.state, shown.reason, shown.claims) == (State.FAILED, "switched_off", ())
    assert CHECKER_MODEL not in cloudflare.asked
    with pytest.raises(AskingOffError):
        asking.ask(new())
    assert not asking.today().takes_questions


def test_rule_text_can_be_taken_from_every_answer(make: Make, live: FakeRelease) -> None:
    asking = make()
    before = finish(asking)
    live.run("UPDATE switches SET is_on = false WHERE name = 'rule_text'")
    after = asking.show(before.answer_id)

    assert after
    assert not after.has_rule_text
    assert "coins" not in words(after)
    assert (after.claims, after.conditions) == ((), ())
    assert [(one.number, one.pieces, one.headings) for one in after.paragraphs] == [("2", None, ())]
    with pytest.raises(AskingOffError):
        asking.ask(new())

    live.run("UPDATE switches SET is_on = true")
    assert asking.show(before.answer_id) == before


# When something is missing or goes wrong


def test_nothing_is_asked_without_a_floor_that_fits(make: Make, live: FakeRelease) -> None:
    for floor in (None, replace(live.floor, pieces_sha256="0" * 64)):
        asking = make(floor=floor)
        assert not asking.today().takes_questions
        with pytest.raises(AskingOffError):
            asking.ask(new())
    assert live.run("SELECT * FROM answers") == []


def test_without_a_release_the_rest_still_works(
    make: Make, live: FakeRelease, monkeypatch: pytest.MonkeyPatch
) -> None:
    asking = make()
    monkeypatch.setattr(Database, "live_release_model", lambda _: None)
    today = asking.today()

    assert (today.release, today.takes_questions, today.questions_left) == (None, False, 16)


def test_what_the_page_shows_before_a_question(make: Make, live: FakeRelease) -> None:
    today = make().today()

    assert today.takes_questions
    assert today.release
    assert (today.release.release_id, today.release.corpus_date) == (live.name, NOW.date())
    assert set(today.release.entity_types) == set(Entity)
    assert "Know Your Customer" in today.release.topics


def test_a_question_that_must_stop_leaves_nothing_behind(make: Make, live: FakeRelease) -> None:
    stop = make().ask(new("My PAN is ABCPE1234F. What is the fee for a late book?"))

    assert isinstance(stop, Stop)
    assert stop.problem is Problem.PERSONAL_DATA
    assert live.run("SELECT * FROM answers") == []
    assert live.run("SELECT * FROM used_tokens") == []


def test_the_same_request_again_does_not_run_twice(make: Make, live: FakeRelease) -> None:
    cloudflare = FakeCloudflare(chat=quoting_chat)
    asking, ask = make(cloudflare), new()
    first, second = asking.ask(ask), asking.ask(ask)
    asking.close(wait=True)

    assert isinstance(first, Accepted)
    assert isinstance(second, Accepted)
    assert first.answer_id == second.answer_id
    assert cloudflare.asked.count(WRITER_MODEL) == 1


@pytest.mark.parametrize("works_for", [0, 1, 2, 3])
def test_a_model_that_fails_gives_a_failure(make: Make, works_for: int) -> None:
    shown = finish(make(FakeCloudflare(works_for, quoting_chat)))

    assert (shown.state, shown.reason, shown.claims) == (State.FAILED, "models", ())


@pytest.mark.parametrize(
    ("status", "code", "state", "reason"),
    [
        (429, 3036, State.LIMIT_REACHED, "neurons_day"),
        (401, 10000, State.FAILED, "models"),
    ],
)
def test_what_cloudflare_refuses(
    make: Make, status: int, code: int, state: State, reason: str
) -> None:
    class Refusing(FakeCloudflare):
        def getresponse(self) -> FakeAnswer:
            body = {"success": False, "errors": [{"code": code}], "result": None}
            return FakeAnswer(status, json.dumps(body).encode())

    shown = finish(make(Refusing()))

    assert (shown.state, shown.reason) == (state, reason)


def test_an_unexpected_error_ends_the_answer_and_is_logged_without_its_text(
    make: Make, live: FakeRelease, caplog: pytest.LogCaptureFixture
) -> None:
    def chat(*_: object) -> str:
        raise RuntimeError("a private detail")

    with caplog.at_level(logging.INFO, "niyam.answers"):
        shown = finish(make(FakeCloudflare(chat=chat)))

    assert (shown.state, shown.reason) == (State.FAILED, "error")
    (line,) = [vars(one)["fields"] for one in caplog.records if one.name == "niyam.answers"]
    assert line["error"] == "RuntimeError"
    assert "private detail" not in str(line)
    # Nobody knows what was used, so the highest estimate stays.
    assert live.run("SELECT neurons FROM daily_use") == [{"neurons": 495}]


def test_the_log_has_no_question_and_no_address(
    make: Make, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        shown = finish(make())
    (line,) = [vars(one)["fields"] for one in caplog.records if one.name == "niyam.answers"]

    assert set(line) == {"answer_id", "release", "state", "reason", "ms"}
    assert line["answer_id"] == shown.answer_id
    everything = str([vars(one) for one in caplog.records])
    assert ASKED not in everything
    assert "203.0.113.7" not in everything


def test_a_stopped_process_leaves_a_failure(make: Make, live: FakeRelease) -> None:
    asking = make()
    asking._pool.shutdown()  # so nothing runs, as if Render had stopped the process
    with pytest.raises(RuntimeError):
        asking.ask(new())
    (kept,) = live.run("SELECT answer_id FROM answers")
    answer_id = str(kept["answer_id"])

    waiting = asking.show(answer_id)
    late = make(later=timedelta(minutes=3)).show(answer_id)
    assert waiting
    assert late
    assert waiting.state is State.QUEUED
    assert (late.state, late.reason) == (State.FAILED, "stopped")


def test_no_call_starts_after_two_minutes(make: Make) -> None:
    asking = make(later=timedelta(seconds=121))
    cloudflare = FakeCloudflare()
    service = WorkersAi(ACCOUNT, TOKEN, cloudflare.connect)
    guarded = GuardedService(service, asking.store, asking._clock, NOW)

    assert asking.store.is_on(Switch.MODEL_CALLS)
    with pytest.raises(TooLateError):
        guarded.run(EMBEDDING_MODEL, {"text": ["x"]})
    assert cloudflare.asked == []


def test_an_unknown_answer_is_nothing(make: Make) -> None:
    assert make().show("ans_" + "0" * 32) is None


# The pieces of a paragraph


def test_a_text_is_cut_at_quotes_and_never_changed() -> None:
    text = "One two three four five."
    cut = list(pieces(text, [Span(4, 13), Span(8, 18)], []))

    assert [(one.kind, one.text) for one in cut] == [
        (Kind.RULE, "One "),
        (Kind.QUOTE, "two three four"),
        (Kind.RULE, " five."),
    ]
    assert [(one.kind, one.text) for one in pieces(text, [], [])] == [(Kind.RULE, text)]


def test_what_does_not_apply_is_left_out_even_inside_a_quote() -> None:
    cut = list(pieces("abc def ghi", [Span(0, 11)], [Span(4, 7)]))

    assert [(one.kind, one.text) for one in cut] == [
        (Kind.QUOTE, "abc "),
        (Kind.LEFT_OUT, ""),
        (Kind.QUOTE, " ghi"),
    ]
