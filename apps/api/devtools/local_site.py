"""Runs the site on this computer: the built page and the edge Worker, in wrangler."""

import json
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from typing import IO

from http_client import Reply, get
from processes import running
from wrangler import EDGE, wrangler_command, wrangler_environment

REPOSITORY = Path(__file__).resolve().parents[3]
CACHE = REPOSITORY / ".cache" / "wrangler"
# https://developers.cloudflare.com/turnstile/troubleshooting/testing/ They pass every visitor, and
# the Worker refuses them unless it runs locally.
TURNSTILE_TEST_KEYS = {
    "TURNSTILE_SITE_KEY": "1x00000000000000000000AA",
    "TURNSTILE_SECRET_KEY": "1x0000000000000000000000000000000AA",
}


@contextmanager
def running_worker(
    *,
    port: int,
    api_port: int,
    key: str,
    log: IO[str],
    turnstile: Mapping[str, str] = TURNSTILE_TEST_KEYS,
) -> Iterator[None]:
    """Serve the built page and the Worker at http://127.0.0.1:<port>."""
    if not (REPOSITORY / "apps" / "web" / "dist" / "index.html").is_file():
        raise RuntimeError("The page isn't built. Run this through the Makefile.")
    CACHE.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=CACHE, prefix="run-") as folder:
        home = Path(folder)
        # wrangler takes only the secrets that wrangler.jsonc names. The key is never in a file
        # or in the list of running commands.
        environment = {**wrangler_environment(home), "EDGE_SIGNING_KEY": key}
        command = [
            *wrangler_command(),
            "dev",
            "--local",
            "--ip=127.0.0.1",
            f"--port={port}",
            f"--persist-to={home / 'state'}",
            f"--var=API_ORIGIN:http://127.0.0.1:{api_port}",
            "--var=LOCAL_DEVELOPMENT:true",
            # These are published or invented, so they may be in the list of running commands.
            *(f"--var={name}:{value}" for name, value in turnstile.items()),
            # Ignores any .dev.vars file, which could hold another key.
            "--env-file=/dev/null",
            "--show-interactive-dev-session=false",
        ]
        with running(
            "the Worker",
            command,
            environment=environment,
            folder=EDGE,
            log=log,
            is_up=lambda: _serves_the_page(port),
        ):
            yield


def _serves_the_page(port: int) -> bool:
    try:
        return get(port, "/").status == 200
    except OSError:
        return False


@dataclass(frozen=True)
class Received:
    """A request that the Worker sent to the API. Header names are in lower case."""

    method: str
    target: str
    headers: Mapping[str, str]
    body: bytes = b""


@dataclass
class Recorder:
    """Stands between the Worker and the real API, and notes what the Worker sent."""

    port: int
    received: list[Received] = field(default_factory=list)


@contextmanager
def recording(*, port: int, api_port: int) -> Iterator[Recorder]:
    """Listen on ``port``, and pass every request on to the API without changing it."""
    recorder = Recorder(port)

    def answer(received: Received) -> Reply:
        recorder.received.append(received)
        return get(
            api_port,
            received.target,
            received.headers,
            method=received.method,
            body=received.body or None,
        )

    with _listening(port, answer):
        yield recorder


@contextmanager
def fake_siteverify(port: int) -> Iterator[Recorder]:
    """Stand in for Cloudflare's check. A token that starts with "good" passes, and no other."""
    recorder = Recorder(port)

    def answer(received: Received) -> Reply:
        recorder.received.append(received)
        passes = json.loads(received.body)["response"].startswith("good")
        body = {"success": passes, "hostname": "127.0.0.1", "action": "ask"}
        return Reply(200, {"content-type": "application/json"}, json.dumps(body))

    with _listening(port, answer):
        yield recorder


@contextmanager
def _listening(port: int, answer: Callable[[Received], Reply]) -> Iterator[None]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            headers = {name.lower(): value for name, value in self.headers.items()}
            content = self.rfile.read(int(headers.get("content-length", "0")))
            reply = answer(Received(self.command, self.path, headers, content))
            body = reply.body.encode()
            self.send_response_only(reply.status)
            for name, value in reply.headers.items():
                if name not in {"content-length", "connection", "transfer-encoding"}:
                    self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        # The Worker should only ever send GET and POST. Anything else must be noted too.
        do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_GET

        def log_message(self, *_: object) -> None:
            """Print nothing: the demo prints what was received."""

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
