"""A local web server that stands in for RBI's hosts. Every page here is invented."""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

from niyam_core.clock import FixedClock
from niyam_corpus.fetch import Fetcher

NOW = datetime(2026, 12, 23, 6, 30, tzinfo=UTC)
HTML = "text/html; charset=utf-8"


@dataclass
class Answer:
    """What the server says at one address."""

    body: bytes = b"<title>Library</title><p>Two books at a time.</p>"
    status: int = 200
    content_type: str | None = HTML
    headers: dict[str, str] = field(default_factory=dict)
    has_length: bool = True


ROBOTS = Answer(b"User-agent: *\nDisallow: /private\n", content_type="text/plain")


class Server:
    """Keeps the answers by host and path, and everything that was asked."""

    def __init__(self) -> None:
        self.answers: dict[str, Answer] = {
            "rbi.org.in/robots.txt": ROBOTS,
            "www.rbi.org.in/robots.txt": ROBOTS,
        }
        self.asked: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.sent_bytes = 0
        self.on_request: Callable[[], None] = lambda: None

    def pages(self) -> list[str]:
        """What was asked, without robots.txt."""
        return [address for address in self.asked if not address.endswith("/robots.txt")]


def _handler(server: Server) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            address = f"{self.headers['Host']}{self.path}"
            server.asked.append(address)
            server.headers.append({name.lower(): value for name, value in self.headers.items()})
            server.on_request()
            answer = server.answers.get(address, Answer(b"nothing", 404))
            self.send_response(answer.status)
            if answer.content_type:
                self.send_header("Content-Type", answer.content_type)
            if answer.has_length:
                self.send_header("Content-Length", str(len(answer.body)))
            for name, value in answer.headers.items():
                self.send_header(name, value)
            self.end_headers()
            try:
                for start in range(0, len(answer.body), 65_536):
                    server.sent_bytes += self.wfile.write(answer.body[start : start + 65_536])
            except ConnectionError:
                self.close_connection = True  # the fetcher hung up, which some tests expect

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Handler


class ToLocalServer(httpx.BaseTransport):
    """Sends each request to the local server. It replaces only DNS and TLS."""

    def __init__(self, port: int) -> None:
        self._port = port
        self._inner = httpx.HTTPTransport(trust_env=False)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        # The Host header is already set, so the server still sees the name that was asked for.
        url = request.url.copy_with(scheme="http", host="127.0.0.1", port=self._port)
        return self._inner.handle_request(
            httpx.Request(
                request.method,
                url,
                headers=request.headers,
                stream=request.stream,
                extensions=request.extensions,
            )
        )

    def close(self) -> None:
        self._inner.close()


class FakeTime:
    """A timer that moves only when someone sleeps, or when a test moves it."""

    def __init__(self) -> None:
        self.seconds = 1_000.0
        self.sleeps: list[float] = []

    def timer(self) -> float:
        return self.seconds

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.seconds += seconds


@contextmanager
def fetcher_for(server: Server, fake_time: FakeTime) -> Iterator[Fetcher]:
    """The real fetcher, with a fake clock, talking to the local server."""
    http = ThreadingHTTPServer(("127.0.0.1", 0), _handler(server))
    thread = threading.Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield Fetcher(
            clock=FixedClock(NOW),
            sleep=fake_time.sleep,
            timer=fake_time.timer,
            new_transport=lambda: ToLocalServer(http.server_port),
        )
    finally:
        http.shutdown()
        http.server_close()
        thread.join()
