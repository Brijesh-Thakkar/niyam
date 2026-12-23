"""Fetches pages from RBI's site, slowly and honestly (COR-01, COR-03, COR-04).

There is no retry, no cookie, no proxy and no disguise. The first sign that we aren't welcome ends
the whole run. Addresses come from our own code, never from a visitor or a model (SEC-13). The only
ones that come from outside are redirects, and they pass the same checks.
"""

import hashlib
import re
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from enum import StrEnum
from threading import Lock

import httpx

from niyam_core.clock import Clock, SystemClock
from niyam_corpus.page_text import looks_like_a_block
from niyam_corpus.robots import RobotsRules

HOSTS = frozenset({"www.rbi.org.in", "rbi.org.in"})
USER_AGENT = "NiyamBot/0.1 (student project; +https://github.com/Brijesh-Thakkar/niyam)"
SECONDS_BETWEEN_REQUESTS = 10
MAX_REDIRECTS = 3
MAX_BYTES = 25 * 1024 * 1024
TOTAL_SECONDS = 120
"""For one answer. The timeouts of httpx only limit the wait for its next piece."""
LONGEST_WAIT_SECONDS = 120
"""If the site asks for a longer break than this, the run ends."""

HTML_PAGE = frozenset({"text/html", "application/xhtml+xml"})
RSS = frozenset({"application/rss+xml", "application/xml", "text/xml"})
PDF = frozenset({"application/pdf"})
_TEXT = frozenset({"text/plain"})


class Reason(StrEnum):
    """Why there is no page. Fixed words, so they can be shown and logged."""

    ADDRESS = "address not allowed"
    REDIRECT = "redirect not allowed"
    ROBOTS = "robots.txt refuses it"
    NETWORK = "no complete answer"
    TOO_LARGE = "larger than 25 MB"
    TOO_SLOW = "took too long"
    CONTENT_TYPE = "unexpected content type"
    ENCODING = "compressed, although we asked for none"


class FetchError(Exception):
    """This page can't be had. The next one may be tried."""

    def __init__(self, reason: Reason) -> None:
        """Keep the reason."""
        super().__init__(reason.value)
        self.reason = reason


class RunStoppedError(Exception):
    """The site doesn't want us now. Nothing more may be asked in this run."""

    def __init__(self, why: str, retry_at: datetime | None) -> None:
        """``retry_at`` is when the site said that we may come back, if it did."""
        super().__init__(why)
        self.retry_at = retry_at


@dataclass(frozen=True)
class Download:
    """One answer, exactly as it arrived (COR-03)."""

    status: int
    address: str
    """The final address, after any redirects."""
    content_type: str
    charset: str
    size: int
    sha256: str
    fetched_at: datetime
    seconds: float
    body: bytes = field(repr=False)


@dataclass(frozen=True)
class _Robots:
    rules: RobotsRules
    note: str


def tls_context() -> ssl.SSLContext:
    """Return settings that check certificates, whatever the environment says."""
    return httpx.create_ssl_context(trust_env=False)


def _transport() -> httpx.BaseTransport:
    return httpx.HTTPTransport(verify=tls_context(), trust_env=False)


class Fetcher:
    """One run. It asks for one thing at a time, and remembers when the last answer ended."""

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        sleep: Callable[[float], None] = time.sleep,
        timer: Callable[[], float] = time.monotonic,
        new_transport: Callable[[], httpx.BaseTransport] = _transport,
    ) -> None:
        """``clock`` dates each page. ``timer`` measures the gaps, and never jumps."""
        self._clock = clock or SystemClock()
        self._sleep = sleep
        self._timer = timer
        self._new_transport = new_transport
        self._lock = Lock()
        self._robots: dict[str, _Robots] = {}
        self._ended: float | None = None
        self._retry_after: float = 0
        self._stopped: RunStoppedError | None = None

    @property
    def robots(self) -> dict[str, str]:
        """For each host asked so far, whether its robots.txt could be read, or why not."""
        return {host: robots.note for host, robots in self._robots.items()}

    def get(self, address: str, accept: frozenset[str]) -> Download:
        """Fetch one page. Only an answer with status 200 must have an accepted content type."""
        with self._lock:
            return self._follow(_checked(address, Reason.ADDRESS), accept)

    def _follow(
        self, url: httpx.URL, accept: frozenset[str], *, is_robots: bool = False
    ) -> Download:
        for _ in range(MAX_REDIRECTS + 1):
            if not is_robots:
                self._check_robots(url)
            answer = self._ask(url, accept, is_robots=is_robots)
            if isinstance(answer, Download):
                return answer
            url = answer
        raise FetchError(Reason.REDIRECT)

    def _check_robots(self, url: httpx.URL) -> None:
        if self._stopped:
            raise self._stopped
        if url.host not in self._robots:
            self._robots[url.host] = self._read_robots(url.host)
        if not self._robots[url.host].rules.allows(url.raw_path.decode("ascii")):
            raise FetchError(Reason.ROBOTS)

    def _read_robots(self, host: str) -> _Robots:
        """Read the rules. If there are none to read, record why and keep to the slow pace."""
        try:
            file = self._follow(httpx.URL(f"https://{host}/robots.txt"), _TEXT, is_robots=True)
        except FetchError as error:
            return _Robots(RobotsRules(), str(error))
        if file.status != 200:
            return _Robots(RobotsRules(), f"status {file.status}")
        text = file.body.decode(errors="replace")
        if text.lstrip().startswith("<"):
            return _Robots(RobotsRules(), "not a robots.txt file")
        return _Robots(RobotsRules.parse(text), "read")

    def _ask(
        self, url: httpx.URL, accept: frozenset[str], *, is_robots: bool
    ) -> Download | httpx.URL:
        """Send one request. Return the page, or the next address if this one redirects."""
        self._wait(url.host)
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": ", ".join(sorted(accept)),
            "Accept-Encoding": "identity",
        }
        started = self._timer()
        try:
            # A new client each time, so that no cookie or connection is kept.
            with (
                httpx.Client(
                    transport=self._new_transport(),
                    headers=headers,
                    timeout=httpx.Timeout(30, connect=15),
                    trust_env=False,
                ) as client,
                client.stream("GET", url, follow_redirects=False) as response,
            ):
                return self._read(url, response, accept, started, is_robots=is_robots)
        except httpx.HTTPError:
            raise FetchError(Reason.NETWORK) from None
        finally:
            self._ended = self._timer()

    def _wait(self, host: str) -> None:
        robots = self._robots.get(host)
        gap = max(
            SECONDS_BETWEEN_REQUESTS, robots.rules.crawl_delay if robots else 0, self._retry_after
        )
        self._retry_after = 0
        if self._ended is not None and (left := self._ended + gap - self._timer()) > 0:
            self._sleep(left)

    def _read(
        self,
        url: httpx.URL,
        response: httpx.Response,
        accept: frozenset[str],
        started: float,
        *,
        is_robots: bool,
    ) -> Download | httpx.URL:
        status = response.status_code
        wait = self._asked_to_wait(response)
        # For robots.txt, 403 only means that there are no rules to read (COR-01, RFC 9309).
        if status == 429 or (status == 403 and not is_robots):
            raise self._stop(f"status {status}", wait)
        if wait is not None:
            if wait > LONGEST_WAIT_SECONDS:
                raise self._stop("the site asked us to wait", wait)
            self._retry_after = wait
        if status in {301, 302, 303, 307, 308}:
            if "Location" not in response.headers:
                raise FetchError(Reason.REDIRECT)
            return _checked(str(url.join(response.headers["Location"])), Reason.REDIRECT)

        content_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
        is_html = content_type in HTML_PAGE
        is_expected = status != 200 or content_type in accept
        # A page in place of a file may say that we are blocked, so read it before refusing it.
        if not is_expected and not is_html:
            raise FetchError(Reason.CONTENT_TYPE)
        body = self._read_body(response, started)
        charset = response.charset_encoding or "utf-8"
        if is_html and not is_robots and looks_like_a_block(body, charset):
            raise self._stop("a block page", wait)
        if not is_expected:
            raise FetchError(Reason.CONTENT_TYPE)
        return Download(
            status=status,
            address=str(url),
            content_type=content_type,
            charset=charset,
            size=len(body),
            sha256=hashlib.sha256(body).hexdigest(),
            fetched_at=self._clock.now(),
            seconds=self._timer() - started,
            body=body,
        )

    def _read_body(self, response: httpx.Response, started: float) -> bytes:
        if response.headers.get("Content-Encoding", "identity").strip().lower() != "identity":
            raise FetchError(Reason.ENCODING)
        length = response.headers.get("Content-Length", "")
        if re.fullmatch(r"[0-9]+", length) and int(length[:20]) > MAX_BYTES:
            raise FetchError(Reason.TOO_LARGE)
        body = bytearray()
        for piece in response.iter_raw():
            body += piece
            if len(body) > MAX_BYTES:
                raise FetchError(Reason.TOO_LARGE)
            if self._timer() - started > TOTAL_SECONDS:
                raise FetchError(Reason.TOO_SLOW)
        return bytes(body)

    def _asked_to_wait(self, response: httpx.Response) -> float | None:
        """Return the seconds in Retry-After, which can also be a date."""
        value = response.headers.get("Retry-After", "").strip()
        if re.fullmatch(r"[0-9]{1,9}", value):
            return float(value)
        try:
            at = parsedate_to_datetime(value)
        except ValueError:
            return None
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        return max(0, (at - self._clock.now()).total_seconds())

    def _stop(self, why: str, wait: float | None) -> RunStoppedError:
        retry_at = None if wait is None else self._clock.now() + timedelta(seconds=wait)
        self._stopped = RunStoppedError(why, retry_at)
        return self._stopped


def _checked(address: str, otherwise: Reason) -> httpx.URL:
    """Return the address if it leads to RBI over https, and nowhere else."""
    try:
        url = httpx.URL(address)
    except httpx.InvalidURL:
        raise FetchError(otherwise) from None
    # httpx leaves out port 443, because it is the usual one.
    if url.scheme != "https" or url.host not in HOSTS or url.userinfo or url.port is not None:
        raise FetchError(otherwise)
    return url.copy_with(fragment=None)
