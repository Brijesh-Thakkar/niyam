"""Tests for asking the served models. A fake server stands in for vLLM (SRV-02, SRV-03)."""

import itertools
import json
import os
import socket
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import serve_and_check
from serve_and_check import ServingError, adapter_proof, server_command

import fake_vllm
from niyam_training.answer_format import ANSWER_SCHEMA


@pytest.fixture
def port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return int(free.getsockname()[1])


class Served:
    """Runs the check against the fake server, and reads what both wrote."""

    def __init__(self, folder: Path, port: int, monkeypatch: pytest.MonkeyPatch) -> None:
        self.folder, self.port, self.monkeypatch = folder, port, monkeypatch
        self.vllm = folder / "vllm"
        self.vllm.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake_vllm.__file__}" "$@"\n')
        self.vllm.chmod(0o755)
        monkeypatch.setenv("FAKE_VLLM_FOLDER", str(folder))

    def run(self, behaviour: str = "good", start_seconds: float = 20) -> dict[str, Any]:
        self.monkeypatch.setenv("FAKE_VLLM", behaviour)
        result = self.folder / "result.json"
        paths = {"vllm": self.vllm, "model": "model", "adapter": "adapter", "result": result}
        arguments = [part for name, path in paths.items() for part in (f"--{name}", str(path))]
        limits = ["--port", str(self.port), "--start-seconds", str(start_seconds)]
        serve_and_check.main([*arguments, *limits])
        facts: dict[str, Any] = json.loads(result.read_text())
        return facts

    def requests(self) -> list[dict[str, Any]]:
        lines = (self.folder / "requests.jsonl").read_text().splitlines()
        return [json.loads(line) for line in lines]

    def server_is_gone(self) -> bool:
        pid = json.loads((self.folder / "server.json").read_text())["pid"]
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False


@pytest.fixture
def served(tmp_path: Path, port: int, monkeypatch: pytest.MonkeyPatch) -> Served:
    return Served(tmp_path, port, monkeypatch)


def test_both_models_are_asked_with_and_without_the_schema(served: Served) -> None:
    facts = served.run()

    answers = facts["answers"]
    assert {name: len(given) for name, given in answers.items()} == {
        "base_with_schema": 6,
        "adapter_with_schema": 6,
        "base_without_schema": 6,
        "adapter_without_schema": 6,
    }
    for name, given in answers.items():
        assert all(answer["good"] is name.startswith("adapter") for answer in given)
        assert sum(answer["must_refuse"] for answer in given) == 2
        assert facts["tokens_per_second"][name] > 0
    assert facts["adapter_proof"]["used"]
    assert facts["adapter_proof"]["largest_gap_between_two_base_rounds"] == 0
    assert facts["start_seconds"] > 0
    assert served.server_is_gone()


def test_every_request_is_repeatable_and_without_thinking(served: Served) -> None:
    served.run()

    requests = served.requests()
    for body in requests:
        assert body["temperature"] == 0
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["max_tokens"] == 512
    schemas = [body["response_format"] for body in requests if "response_format" in body]
    assert len(schemas) == 2 + 12  # two to warm up
    assert all(schema["json_schema"]["schema"] == ANSWER_SCHEMA for schema in schemas)
    # The rounds with the schema come first.
    asked = ["response_format" in body for body in requests]
    assert asked == sorted(asked, reverse=True)


def test_an_adapter_that_changes_nothing_is_noticed(served: Served) -> None:
    proof = served.run("adapter-ignored")["adapter_proof"]

    assert proof["listed"]
    assert proof["answers_that_differ"] == 0
    assert not proof["used"]


def test_answers_that_take_less_than_a_millisecond_have_a_speed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def call(_url: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return LISTED if body is None else fake_vllm.reply(body, adapter_works=True)

    ticks = itertools.count()
    clock = SimpleNamespace(monotonic=lambda: next(ticks) * 0.0003)
    monkeypatch.setattr(serve_and_check, "call", call)
    monkeypatch.setattr(serve_and_check, "time", clock)

    facts = serve_and_check.ask_everything("http://nowhere")

    # The base model always answers with 3 tokens, in 0.3 milliseconds.
    assert facts["tokens_per_second"]["base_with_schema"] == pytest.approx(10_000)


def test_a_server_that_crashes_is_reported(served: Served) -> None:
    with pytest.raises(ServingError, match="exit code 1"):
        served.run("crash")


def test_a_server_that_never_gets_ready_is_stopped(served: Served) -> None:
    with pytest.raises(ServingError, match="wasn't ready"):
        served.run("deaf", start_seconds=2)

    assert served.server_is_gone()


def test_a_refused_request_says_why(served: Served) -> None:
    with pytest.raises(ServingError, match=r"400: .*too long"):
        served.run("refuses")

    assert served.server_is_gone()


def test_the_server_only_listens_here_and_loads_nothing_later() -> None:
    command = server_command(Path("vllm"), Path("m"), Path("a"), 8000)

    def after(option: str) -> str:
        return command[command.index(option) + 1]

    assert after("--host") == "127.0.0.1"
    assert after("--lora-modules") == "adapter=a"
    assert after("--max-lora-rank") == "16"
    assert after("--dtype") == "half"
    assert after("--max-model-len") == "4096"
    assert "--enable-lora" in command
    assert not [part for part in command if "remote" in part or "runtime" in part]


def rounds(
    adapter: float,
    again: float = -0.5,
    text: str = "same",
    *,
    base: float = -0.5,
    again_text: str = "same",
) -> dict[str, Any]:
    def one(value: float, words: str) -> list[dict[str, Any]]:
        return [{"text": words, "logprobs": [[words, value]]}]

    return {
        "base_without_schema": one(base, "same"),
        "base_again": one(again, again_text),
        "adapter_without_schema": one(adapter, text),
    }


LISTED = {"data": [{"id": "base", "parent": None}, {"id": "adapter", "parent": "base"}]}


@pytest.mark.parametrize(
    ("models", "answers", "used"),
    [
        (LISTED, rounds(-0.1), True),
        (LISTED, rounds(-0.5), False),
        (LISTED, rounds(-0.1, again=-0.4), False),  # the base model moves almost as much
        (LISTED, rounds(-0.1, text="other"), True),
        # Both are nearly certain, but of another token (Kaggle version 3).
        (LISTED, rounds(0.0, again=-0.0001, text="other", base=-0.0001), True),
        # The base model's own answer changes, so another answer proves nothing.
        (LISTED, rounds(-0.1, text="other", again_text="changed"), False),
        ({"data": LISTED["data"][:1]}, rounds(-0.1), False),
    ],
)
def test_the_proof_needs_more_than_noise(
    models: dict[str, Any], answers: dict[str, Any], used: bool
) -> None:
    assert adapter_proof(models, answers)["used"] is used


def test_base_answers_that_change_are_counted() -> None:
    steady = adapter_proof(LISTED, rounds(-0.1))
    changing = adapter_proof(LISTED, rounds(-0.1, again_text="changed"))

    assert steady["base_answers_that_differ_when_repeated"] == 0
    assert changing["base_answers_that_differ_when_repeated"] == 1


def test_only_equal_tokens_before_the_first_difference_are_compared() -> None:
    first = [{"logprobs": [["a", -0.1], ["b", -0.2], ["c", -0.1]]}]
    second = [{"logprobs": [["a", -0.3], ["x", -0.9], ["c", -9.0]]}]

    assert serve_and_check.largest_gap(first, second) == pytest.approx(0.2)
