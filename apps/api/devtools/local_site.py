"""Runs the site on this computer: the built page and the edge Worker, in wrangler."""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from typing import IO

from http_client import get
from processes import running
from wrangler import EDGE, wrangler_command, wrangler_environment

REPOSITORY = Path(__file__).resolve().parents[3]
CACHE = REPOSITORY / ".cache" / "wrangler"


@contextmanager
def running_worker(*, port: int, api_port: int, key: str, log: IO[str]) -> Iterator[None]:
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


@dataclass
class Recorder:
    """Stands between the Worker and the real API, and notes what the Worker sent."""

    port: int
    received: list[Received] = field(default_factory=list)


@contextmanager
def recording(*, port: int, api_port: int) -> Iterator[Recorder]:
    """Listen on ``port``, and pass every request on to the API without changing it."""
    recorder = Recorder(port)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            headers = {name.lower(): value for name, value in self.headers.items()}
            recorder.received.append(Received(self.command, self.path, headers))
            reply = get(api_port, self.path, headers, method=self.command)
            body = reply.body.encode()
            self.send_response_only(reply.status)
            for name, value in reply.headers.items():
                if name not in {"content-length", "connection", "transfer-encoding"}:
                    self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        # The Worker should only ever send GET. Anything else must be noted too.
        do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_GET

        def log_message(self, *_: object) -> None:
            """Print nothing: the demo prints what was received."""

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        yield recorder
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
