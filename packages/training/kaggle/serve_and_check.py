"""Serve the base model and the adapter with vLLM, and ask both the check questions.

It needs only Python, so it is tested against a small fake server.
"""

import argparse
import json
import signal
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from niyam_training.answer_format import ANSWER_SCHEMA, check
from niyam_training.invented_rules import Example, check_questions

HOST = "127.0.0.1"
BASE, ADAPTER = "base", "adapter"
MAX_LORA_RANK = 16
MAX_MODEL_TOKENS = 4096
MAX_ANSWER_TOKENS = 512
# A proxy of the computer must never see requests to its own server.
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


class ServingError(Exception):
    """The server didn't start, or gave an answer that can't be used."""


def server_command(vllm: Path, model: Path, adapter: Path, port: int) -> list[str]:
    """Return the command. The adapter is given at start, and none can be loaded later (SRV-03)."""
    return [
        str(vllm),
        "serve",
        str(model),
        *("--host", HOST, "--port", str(port)),
        *("--served-model-name", BASE),
        "--enable-lora",
        *("--lora-modules", f"{ADAPTER}={adapter}"),
        *("--max-lora-rank", str(MAX_LORA_RANK)),
        *("--dtype", "half"),
        *("--max-model-len", str(MAX_MODEL_TOKENS)),
        # Without this, the model's own settings would add sampling.
        *("--generation-config", "vllm"),
        *("--seed", "0"),
        "--enable-prefix-caching",
        # One request at a time is enough here. Both save time and memory at the start.
        *("--max-num-seqs", "4"),
        "--enforce-eager",
    ]


def call(url: str, body: dict[str, Any] | None = None, seconds: float = 180) -> Any:  # noqa: ANN401
    """Send one request, and return the JSON of the answer."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})  # noqa: S310 - always our own server
    try:
        with OPEN(request, timeout=seconds) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        with error:
            shown = error.read(2000).decode(errors="replace")
        raise ServingError(f"{error.code}: {shown}") from error


def wait_until_ready(process: subprocess.Popen[bytes], url: str, seconds: float) -> None:
    """Wait for the server. Stop at once if it ends."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ServingError(f"vLLM stopped while starting, with exit code {process.returncode}.")
        try:
            with OPEN(f"{url}/health", timeout=5) as response:
                if response.status == 200:
                    return
        except urllib.error.HTTPError as error:
            error.close()
        except OSError:
            pass
        time.sleep(0.5)
    raise ServingError(f"vLLM wasn't ready after {seconds:.0f} seconds.")


@contextmanager
def running_server(command: list[str], url: str, seconds: float) -> Iterator[float]:
    """Start the server, give the seconds that it took, and always stop it."""
    start = time.monotonic()
    # Its output goes to the log of this step. The runner stops anything that is left.
    process = subprocess.Popen(command)  # noqa: S603 - a fixed command
    try:
        wait_until_ready(process, url, seconds)
        yield round(time.monotonic() - start, 1)
    finally:
        process.terminate()
        try:
            process.wait(60)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def ask(url: str, model: str, question: Example, *, with_schema: bool) -> dict[str, Any]:
    """Ask one question, and check the answer."""
    body: dict[str, Any] = {
        "model": model,
        "messages": question.messages(),
        "temperature": 0,
        "max_tokens": MAX_ANSWER_TOKENS,
        "logprobs": True,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if with_schema:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": ANSWER_SCHEMA, "strict": True},
        }
    start = time.monotonic()
    answer = call(f"{url}/v1/chat/completions", body)
    seconds = time.monotonic() - start
    choice = answer["choices"][0]
    text = choice["message"]["content"] or ""
    tokens = answer["usage"]["completion_tokens"]
    return {
        "question": question.example_id,
        "must_refuse": question.must_refuse,
        **check(text, question.paragraphs, must_refuse=question.must_refuse).as_dict(),
        "finish_reason": choice["finish_reason"],
        "tokens": tokens,
        "seconds": seconds,
        "tokens_per_second": round(tokens / seconds, 2),
        "text": text,
        "logprobs": [[part["token"], part["logprob"]] for part in choice["logprobs"]["content"]],
    }


def largest_gap(first: list[dict[str, Any]], second: list[dict[str, Any]]) -> float:
    """Return the largest difference between two log-probabilities of the same token.

    Two answers are compared up to their first different token, without that token. Its two numbers
    belong to different tokens, and two models that are each nearly certain would look equal. After
    it, the models have read different words, so a difference would say nothing.
    """
    largest = 0.0
    for one, other in zip(first, second, strict=True):
        for (token, value), (other_token, other_value) in zip(  # noqa: B905 - lengths may differ
            one["logprobs"], other["logprobs"]
        ):
            if token != other_token:
                break
            largest = max(largest, abs(value - other_value))
    return largest


def texts_that_differ(first: list[dict[str, Any]], second: list[dict[str, Any]]) -> int:
    """Count the questions that got another text."""
    return sum(one["text"] != other["text"] for one, other in zip(first, second, strict=True))


def adapter_proof(models: Any, answers: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:  # noqa: ANN401
    """Say whether the adapter is really used.

    The base model is asked twice. If its own texts change, nothing is proven. If they don't, the
    adapter must give another text, or move the numbers clearly more than they move by themselves.
    """
    listed = any(model["id"] == ADAPTER and model.get("parent") == BASE for model in models["data"])
    base, adapter = answers["base_without_schema"], answers["adapter_without_schema"]
    again = answers["base_again"]
    noise = largest_gap(base, again)
    gap = largest_gap(base, adapter)
    changed = texts_that_differ(base, adapter)
    unsteady = texts_that_differ(base, again)
    return {
        "listed": listed,
        "answers_that_differ": changed,
        "base_answers_that_differ_when_repeated": unsteady,
        "largest_logprob_gap": gap,
        "largest_gap_between_two_base_rounds": noise,
        "used": listed and unsteady == 0 and (changed > 0 or gap > max(0.01, 10 * noise)),
    }


def gpu_memory_mib() -> int | None:
    """Return the memory in use on the first GPU, or None if nvidia-smi can't say."""
    command = ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits", "--id=0"]
    try:
        shown = subprocess.run(command, capture_output=True, text=True, check=True, timeout=30)  # noqa: S603
        return int(shown.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def ask_everything(url: str) -> dict[str, Any]:
    """Ask both models all the questions, first with the schema and then without it."""
    models = call(f"{url}/v1/models")
    questions = check_questions()
    for model in (BASE, ADAPTER):  # so that the first timed answer isn't slower than the rest
        ask(url, model, questions[0], with_schema=True)
    rounds = {
        "base_with_schema": (BASE, True),
        "adapter_with_schema": (ADAPTER, True),
        "base_without_schema": (BASE, False),
        "adapter_without_schema": (ADAPTER, False),
        "base_again": (BASE, False),
    }
    answers = {
        name: [ask(url, model, question, with_schema=schema) for question in questions]
        for name, (model, schema) in rounds.items()
    }
    proof = adapter_proof(models, answers)
    del answers["base_again"]
    speeds = {
        name: round(sum(a["tokens"] for a in given) / sum(a["seconds"] for a in given), 2)
        for name, given in answers.items()
    }
    for answer in (answer for answers_of in answers.values() for answer in answers_of):
        del answer["logprobs"]
        # Only now, because a fast answer rounds to 0, and nothing can be divided by that.
        answer["seconds"] = round(answer["seconds"], 3)
    return {
        "adapter_proof": proof,
        "tokens_per_second": speeds,
        "gpu_memory_mib": gpu_memory_mib(),
        "answers": answers,
    }


def stop_politely(*_: object) -> None:
    """Turn a request to stop into an exception, so that the server is stopped as well."""
    raise SystemExit("Asked to stop.")


def main(arguments: list[str] | None = None) -> None:
    """Start the server, ask, stop it, and save what was learned."""
    parser = argparse.ArgumentParser()
    for name in ("vllm", "model", "adapter", "result"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--start-seconds", type=float, default=1200)
    options = parser.parse_args(arguments)

    command = server_command(options.vllm, options.model, options.adapter, options.port)
    url = f"http://{HOST}:{options.port}"
    with running_server(command, url, options.start_seconds) as seconds:
        facts = {"start_seconds": seconds, "command": command[1:], **ask_everything(url)}
    options.result.write_text(json.dumps(facts, allow_nan=False))
    print(json.dumps(facts["adapter_proof"], indent=2))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop_politely)
    main()
