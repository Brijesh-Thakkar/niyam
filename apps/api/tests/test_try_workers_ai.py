"""Tests for `make try-workers-ai` (SEC-21). A local server stands in for Cloudflare."""

import http.client
import json
import os
import pty
import re
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

import private_input
import try_workers_ai
from niyam_api.workers_ai import CallsStoppedError, WorkersAi
from niyam_core.clock import FixedClock
from private_errors import SafeError
from try_workers_ai import ANSWER_SCHEMA, QUESTION, RIGHT_PARAGRAPH, RULE, Answer

ACCOUNT = "0123456789abcdef" * 2
TOKEN = "fake-token-" + "x" * 29
CLOCK = FixedClock(datetime(2026, 12, 23, 6, 30, tzinfo=UTC))
GEMMA = "@cf/google/gemma-4-26b-a4b-it"
GPT = "@cf/openai/gpt-oss-20b"
RERANKER = "@cf/baai/bge-reranker-base"

GOOD = {
    "quotes": [{"paragraph_id": RIGHT_PARAGRAPH, "text": "within 21 days of borrowing it"}],
    "claims": [{"text": "It is due in 21 days.", "quote_indexes": [0], "essential": True}],
    "conditions": [],
    "missing": None,
}
REFUSAL = {"quotes": [], "claims": [], "conditions": [], "missing": "No fee is mentioned."}

type Body = dict[str, Any]
type Reply = tuple[int, object]


def ok(result: object) -> Reply:
    return 200, {"result": result, "success": True, "errors": [], "messages": []}


def error(status: int, code: int) -> Reply:
    # A careless service could repeat the token in its error.
    errors = [{"code": code, "message": f"problem with {TOKEN} of {ACCOUNT}"}]
    return status, {"result": None, "success": False, "errors": errors, "messages": []}


def chat(content: object, tokens: tuple[int, int] = (500, 100)) -> Reply:
    text = content if isinstance(content, str) else json.dumps(content)
    usage = {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}
    choice = {"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
    return ok({"choices": [choice], "usage": usage})


def vector(text: str) -> list[float]:
    """Sentences about bringing books back point one way, and the rest another."""
    return [1.0, 0.1, 0.0] if re.search("back|return", text) else [0.0, 0.1, 1]


class Cloudflare:
    """Answers well, unless a test replaces the answer of a model."""

    def __init__(self) -> None:
        self.answers: dict[str, Callable[[Body], Reply]] = {}
        self.asked: list[tuple[str, Body]] = []
        self.authorization: set[str | None] = set()
        self.port = 0

    def reply(self, model: str, body: Body) -> Reply:
        self.asked.append((model, body))
        if model in self.answers:
            return self.answers[model](body)
        if "messages" in body:
            return chat(GOOD if QUESTION in body["messages"][1]["content"] else REFUSAL)
        if model == RERANKER:
            scores = [(i, vector(c["text"])[0]) for i, c in enumerate(body["contexts"])]
            return ok({"response": [{"id": i, "score": score} for i, score in scores]})
        texts = body.get("text") or body.get("queries") or body["documents"]
        return ok({"shape": [len(texts), 3], "data": [vector(text) for text in texts]})

    def connect(self) -> http.client.HTTPConnection:
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)


@pytest.fixture
def cloudflare() -> Iterator[Cloudflare]:
    fake = Cloudflare()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            fake.authorization.add(self.headers["Authorization"])
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            prefix = f"/client/v4/accounts/{ACCOUNT}/ai/run/"
            assert self.path.startswith(prefix)
            status, answer = fake.reply(self.path.removeprefix(prefix), body)
            content = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    fake.port = server.server_port
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    yield fake
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture
def run(
    cloudflare: Cloudflare,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> Callable[[], tuple[int, Any]]:
    """Run the whole command as the builder would, and check that nothing secret comes out."""
    file = tmp_path / "phase-0" / "workers-ai.json"
    typed = iter([ACCOUNT, TOKEN])
    monkeypatch.setattr(try_workers_ai, "require_terminal", lambda: None)
    monkeypatch.setattr(private_input, "getpass", lambda _: next(typed))
    monkeypatch.setattr(try_workers_ai, "open_connection", lambda _: cloudflare.connect())
    monkeypatch.setattr(try_workers_ai, "RESULTS_FILE", file)
    monkeypatch.setattr(try_workers_ai, "REPOSITORY", tmp_path)

    def run() -> tuple[int, Any]:
        try:
            code = try_workers_ai.main()
        except SystemExit as end:
            code = int(end.code or 0)
        written = file.read_text() if file.exists() else "null"
        shown = "".join(capfd.readouterr())
        for secret in (TOKEN, ACCOUNT):
            assert secret not in shown
            assert secret not in written
        assert "problem with" not in shown + written
        results = json.loads(written)
        if results:
            results["shown"] = shown
        else:
            results = {"shown": shown}
        return code, results

    return run


def test_everything_works(cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]]) -> None:
    code, results = run()

    assert code == 0
    assert results["complete"] is True
    assert "not a benchmark" in results["what_this_is"]
    calls = results["calls"]
    assert len(calls) == 8
    assert all(call["works"] for call in calls)
    assert calls[0]["vector_size"] == 3
    assert calls[0]["matching_is_higher"] is True
    assert calls[3]["right_paragraph_first"] is True
    answers = calls[4:]
    assert [call["model"] for call in answers] == [GEMMA, GEMMA, GPT, GPT]
    assert [call["refused"] for call in answers] == [False, True] * 2
    assert {call["response_format"] for call in answers} == {"followed"}
    # 500 tokens in and 100 out, at Gemma's prices.
    assert answers[0]["neurons_estimated"] == pytest.approx(7.273)
    assert answers[0]["neurons_basis"] == "reported tokens"
    assert results["neurons_estimated_total"] == pytest.approx(
        sum(call["neurons_estimated"] for call in calls), abs=0.01
    )
    assert cloudflare.authorization == {f"Bearer {TOKEN}"}
    # The text of an answer is not kept, only what was measured.
    assert "It is due" not in json.dumps(results)


def test_each_model_gets_the_schema_where_its_docs_put_it(
    cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]]
) -> None:
    run()

    formats = {model: body["response_format"] for model, body in cloudflare.asked[4:]}
    assert formats[GEMMA]["json_schema"]["schema"] == ANSWER_SCHEMA
    assert formats[GPT] == {"type": "json_schema", "json_schema": ANSWER_SCHEMA}


def test_the_schema_and_the_check_name_the_same_fields() -> None:
    assert ANSWER_SCHEMA["required"] == list(Answer.model_fields)


def answer_with(**changes: object) -> str:
    return json.dumps(GOOD | changes)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("not JSON at all", {"json": "invalid", "has_the_right_fields": False}),
        ("{", {"json": "invalid"}),
        (
            f"Here it is:\n```json\n{json.dumps(GOOD)}\n```",
            {"json": "valid, inside other text", "has_the_right_fields": True, "quotes_exact": 1},
        ),
        ('{"answer": "21 days"}', {"json": "valid", "has_the_right_fields": False}),
        (answer_with(extra=1), {"json": "valid", "has_the_right_fields": False}),
        (
            answer_with(quotes=[{"paragraph_id": RIGHT_PARAGRAPH, "text": "within 12 days"}]),
            {"quotes": 1, "quotes_exact": 0},
        ),
        (
            answer_with(quotes=[{"paragraph_id": "invented-library/9", "text": "within 21 days"}]),
            {"quotes": 1, "quotes_exact": 0},
        ),
        (
            answer_with(quotes=[{"paragraph_id": RIGHT_PARAGRAPH, "text": " "}]),
            {"quotes": 1, "quotes_exact": 0},
        ),
        (
            answer_with(claims=[{"text": "x", "quote_indexes": [4], "essential": True}]),
            {"every_claim_has_a_quote": False},
        ),
        (json.dumps(REFUSAL), {"refused": True}),
    ],
)
def test_a_bad_answer_is_recorded_as_one(
    cloudflare: Cloudflare,
    run: Callable[[], tuple[int, Any]],
    content: str,
    expected: dict[str, object],
) -> None:
    cloudflare.answers[GPT] = lambda _: chat(content)

    code, results = run()

    assert code == 0
    call = results["calls"][6]
    assert call["model"] == GPT
    assert call["works"] is False
    assert call.items() >= expected.items()
    if call["json"] != "valid" or not call["has_the_right_fields"]:
        assert call["response_format"] == "accepted, but not followed"


def test_an_answer_to_the_question_without_one_does_not_work(
    cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]]
) -> None:
    cloudflare.answers[GPT] = lambda _: chat(GOOD)

    _, results = run()

    assert [call["works"] for call in results["calls"][6:]] == [True, False]
    assert results["calls"][7]["refused"] is False


@pytest.mark.parametrize(
    "result",
    [
        {"response": GOOD, "usage": {"input_tokens": 5, "output_tokens": 5}},
        {"response": json.dumps(GOOD)},
        {"output_text": json.dumps(GOOD)},
        {
            "output": [
                {"type": "reasoning", "content": [{"text": "hm"}]},
                {"type": "message", "content": [{"type": "output_text", "text": json.dumps(GOOD)}]},
            ]
        },
    ],
)
def test_every_documented_shape_of_an_answer_is_read(result: object) -> None:
    assert try_workers_ai.judge_answer(result, has_answer=True)["works"] is True


@pytest.mark.parametrize("result", [None, "x", [], {}, {"choices": []}, {"response": 4}])
def test_any_other_shape_does_not_work(result: object) -> None:
    assert try_workers_ai.judge_answer(result, has_answer=True)["works"] is False


def test_a_refused_response_format_is_recorded_and_the_model_asked_without_it(
    cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]]
) -> None:
    def answer(body: Body) -> Reply:
        if "response_format" in body:
            return error(400, 5006)
        return chat(GOOD if QUESTION in body["messages"][1]["content"] else REFUSAL)

    cloudflare.answers[GPT] = answer

    code, results = run()

    assert code == 0
    refused, without, *_ = results["calls"][6:]
    assert refused["problem"] == "refused"
    assert refused["http_status"] == 400
    assert refused["error_codes"] == [5006]
    assert refused["response_format"] == "the call failed"
    assert without["response_format"] == "not sent"
    assert without["works"] is True


# Unknown, and retired. The second is what Cloudflare sent for a model in December 2026.
@pytest.mark.parametrize(("status", "code"), [(400, 5007), (410, 5028)])
def test_a_model_that_is_gone_is_recorded_and_the_rest_goes_on(
    cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]], status: int, code: int
) -> None:
    cloudflare.answers[GEMMA] = lambda _: error(status, code)
    cloudflare.answers[RERANKER] = lambda _: (502, b"<html>Bad gateway</html>")

    exit_code, results = run()

    assert exit_code == 0
    assert results["complete"] is True
    # One call for each question, and no second try.
    assert len(results["calls"]) == 8
    gone = [call for call in results["calls"] if call["model"] == GEMMA]
    assert [(call["http_status"], call["error_codes"]) for call in gone] == [(status, [code])] * 2
    assert results["calls"][3]["problem"] == "refused"
    assert results["calls"][-1]["works"] is True


@pytest.mark.parametrize(
    "result",
    [
        {},
        {"response": "text"},
        {"response": [{"id": 0, "score": 1}]},
        {"response": [{"id": [], "score": 1}]},
        {"response": [{"id": index, "score": -index} for index in range(5)]},
    ],
)
def test_a_wrong_ranking_does_not_work(
    cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]], result: object
) -> None:
    cloudflare.answers[RERANKER] = lambda _: ok(result)

    assert run()[1]["calls"][3]["works"] is False


@pytest.mark.parametrize("data", [None, [], [[1], [1, 2], [1]], [["a"]] * 3, [[0.0]] * 3])
def test_wrong_vectors_do_not_work(
    cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]], data: object
) -> None:
    cloudflare.answers["@cf/baai/bge-m3"] = lambda _: ok({"data": data})

    assert run()[1]["calls"][0]["works"] is False


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_ends_the_run_and_writes_nothing(
    cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]], status: int
) -> None:
    cloudflare.answers["@cf/baai/bge-m3"] = lambda _: error(status, 10000)

    code, results = run()

    assert code == 1
    assert len(cloudflare.asked) == 1
    assert "calls" not in results
    assert "refused the account ID or the token" in results["shown"]


def test_used_up_neurons_end_the_run_and_keep_what_was_measured(
    cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]]
) -> None:
    cloudflare.answers[GEMMA] = lambda _: error(429, 3036)

    code, results = run()

    assert code == 1
    assert results["complete"] is False
    assert results["stopped_because"] == "today's free neurons are used up"
    assert len(results["calls"]) == 4


def test_the_run_stops_before_the_limit(
    cloudflare: Cloudflare, run: Callable[[], tuple[int, Any]]
) -> None:
    # Far more than was asked for: about 970 neurons.
    cloudflare.answers[GEMMA] = lambda _: chat(GOOD, tokens=(1_000, 35_200))

    code, results = run()

    assert code == 1
    assert len(results["calls"]) == 5
    assert results["neurons_estimated_total"] <= 1_000
    assert results["stopped_because"] == "the next call could pass 1,000 neurons"
    assert [model for model, _ in cloudflare.asked].count(GEMMA) == 1


def test_a_call_that_could_pass_the_limit_is_never_sent(cloudflare: Cloudflare) -> None:
    service = WorkersAi(ACCOUNT, TOKEN, cloudflare.connect, limit=10)

    with pytest.raises(CallsStoppedError):
        service.run(GPT, {"prompt": "x"}, max_tokens_out=1_000)

    assert cloudflare.asked == []


def test_no_connection_counts_as_the_worst_case(cloudflare: Cloudflare) -> None:
    def fail() -> http.client.HTTPConnection:
        return http.client.HTTPConnection("127.0.0.1", 1, timeout=1)

    service = WorkersAi(ACCOUNT, TOKEN, fail)
    outcome = service.run(GPT, {"prompt": "x"}, max_tokens_out=1_000)

    assert outcome.problem == "no answer"
    assert service.neurons > 27


def test_results_with_a_secret_in_them_are_not_written(tmp_path: Path) -> None:
    file = tmp_path / "results.json"

    with pytest.raises(SafeError):
        try_workers_ai._write(file, {"calls": TOKEN}, [ACCOUNT, TOKEN])

    assert not file.exists()


def test_the_rule_is_invented() -> None:
    assert all(key.startswith("invented-library/") for key in RULE)
    assert not re.search(r"\b(RBI|Reserve Bank|bank)\b", json.dumps(RULE), re.IGNORECASE)


def test_it_refuses_to_run_without_a_terminal() -> None:
    result = subprocess.run(  # noqa: S603
        [sys.executable, try_workers_ai.__file__],
        input=f"{ACCOUNT}\n{TOKEN}\n",
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert "real terminal" in result.stderr
    assert TOKEN not in result.stdout + result.stderr


def test_in_a_terminal_nothing_typed_is_shown() -> None:
    ours, theirs = pty.openpty()
    process = subprocess.Popen(  # noqa: S603
        [sys.executable, try_workers_ai.__file__],
        stdin=theirs,
        stdout=theirs,
        stderr=theirs,
        start_new_session=True,
    )
    os.close(theirs)
    output = b""
    # The second value has a space, so it is refused before anything is sent.
    for prompt, value in ((b"ID (stays hidden): ", ACCOUNT), (b"token (stays hidden): ", "a b")):
        while prompt not in output:
            output += os.read(ours, 1024)
        os.write(ours, value.encode() + b"\n")
    try:
        while chunk := os.read(ours, 1024):
            output += chunk
    except OSError:  # Linux reports the end of a terminal like this
        pass
    os.close(ours)

    assert process.wait(timeout=30) == 1
    assert "doesn't look like an API token" in output.decode()
    assert ACCOUNT not in output.decode()
    assert "a b" not in output.decode()
