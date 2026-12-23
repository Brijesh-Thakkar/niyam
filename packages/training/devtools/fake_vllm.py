"""A stand-in for ``vllm serve``: the same command line and answers, but no model.

``FAKE_VLLM`` chooses how it behaves: ``good``, ``adapter-ignored``, ``crash``, ``refuses`` or
``deaf``, which never becomes ready.
"""

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from niyam_training.invented_rules import check_questions

ANSWERS = {question.messages()[1]["content"]: question.answer for question in check_questions()}
NO_ANSWER = "I'm not sure."


def reply(body: dict[str, Any], *, adapter_works: bool) -> dict[str, Any]:
    """Answer rightly as the adapter, and badly as the base model."""
    right = body["model"] == "adapter" and adapter_works
    text = ANSWERS[body["messages"][1]["content"]] if right else NO_ANSWER
    tokens = text.split(" ")
    logprob = -0.1 if right else -0.5
    return {
        "choices": [
            {
                "message": {"content": text},
                "finish_reason": "stop",
                "logprobs": {"content": [{"token": t, "logprob": logprob} for t in tokens]},
            }
        ],
        "usage": {"completion_tokens": len(tokens)},
    }


class Handler(BaseHTTPRequestHandler):
    """Answers the three routes that the check uses, and keeps each question."""

    behaviour = "good"
    kept: Path

    def _send(self, status: int, value: object) -> None:
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        """Say whether it is ready, and which models there are."""
        if self.path == "/health":
            self._send(503 if self.behaviour == "deaf" else 200, {})
        else:
            models = [{"id": "base", "parent": None}, {"id": "adapter", "parent": "base"}]
            self._send(200, {"data": models})

    def do_POST(self) -> None:
        """Answer a question."""
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with self.kept.open("a") as file:
            file.write(json.dumps(body) + "\n")
        if self.behaviour == "refuses":
            self._send(400, {"error": "The prompt is too long."})
            return
        self._send(200, reply(body, adapter_works=self.behaviour != "adapter-ignored"))


def main() -> None:
    """Listen on the address and port of the command line."""
    options = sys.argv[1:]
    folder = Path(os.environ["FAKE_VLLM_FOLDER"])
    (folder / "server.json").write_text(json.dumps({"pid": os.getpid(), "arguments": options}))
    Handler.behaviour = os.environ.get("FAKE_VLLM", "good")
    Handler.kept = folder / "requests.jsonl"
    if Handler.behaviour == "crash":
        time.sleep(0.1)
        sys.exit("CUDA out of memory")
    address = options[options.index("--host") + 1], int(options[options.index("--port") + 1])
    ThreadingHTTPServer(address, Handler).serve_forever()


if __name__ == "__main__":
    main()
