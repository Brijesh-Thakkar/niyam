"""Tests for the polite fetcher (COR-01, COR-03, COR-04, SEC-13)."""

import hashlib
import ssl
from collections.abc import Iterator
from datetime import timedelta

import httpx
import pytest

from local_rbi import NOW, Answer, FakeTime, Server, fetcher_for
from niyam_corpus import fetch
from niyam_corpus.fetch import (
    HTML_PAGE,
    MAX_BYTES,
    PDF,
    RSS,
    Fetcher,
    FetchError,
    Reason,
    RunStoppedError,
)

PAGE = "https://www.rbi.org.in/page"
OTHER = "https://www.rbi.org.in/other"


@pytest.fixture
def server() -> Server:
    return Server()


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


@pytest.fixture
def fetcher(server: Server, fake_time: FakeTime) -> Iterator[Fetcher]:
    with fetcher_for(server, fake_time) as fetcher:
        yield fetcher


def refusal(fetcher: Fetcher, address: str, accept: frozenset[str] = HTML_PAGE) -> Reason:
    with pytest.raises(FetchError) as caught:
        fetcher.get(address, accept)
    return caught.value.reason


def redirect(to: str, status: int = 302) -> Answer:
    return Answer(b"", status, headers={"Location": to})


class TestAGoodPage:
    def test_everything_about_it_is_returned(self, fetcher: Fetcher, server: Server) -> None:
        answer = server.answers["www.rbi.org.in/page?id=1&Mode=0"] = Answer()

        page = fetcher.get(f"{PAGE}?id=1&Mode=0", HTML_PAGE)

        assert page.status == 200
        assert page.address == f"{PAGE}?id=1&Mode=0"
        assert page.content_type == "text/html"
        assert page.charset == "utf-8"
        assert page.body == answer.body
        assert page.size == len(answer.body)
        assert page.sha256 == hashlib.sha256(answer.body).hexdigest()
        assert page.fetched_at == NOW
        assert "books" not in repr(page)

    def test_the_fetcher_says_who_it_is(self, fetcher: Fetcher, server: Server) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(headers={"Set-Cookie": "a=b"})

        fetcher.get(PAGE, HTML_PAGE)
        fetcher.get(PAGE, HTML_PAGE)

        assert len(server.headers) == 3
        for headers in server.headers:
            assert headers["user-agent"] == (
                "NiyamBot/0.1 (student project; +https://github.com/Brijesh-Thakkar/niyam)"
            )
            assert "cookie" not in headers
            assert headers["accept-encoding"] == "identity"

    def test_a_missing_page_is_returned_with_its_status(self, fetcher: Fetcher) -> None:
        assert fetcher.get(PAGE, HTML_PAGE).status == 404


class TestAddresses:
    @pytest.mark.parametrize(
        "address",
        [
            "http://www.rbi.org.in/page",
            "https://example.com/page",
            "https://rbi.org.in.example.com/page",
            "https://notrbi.org.in/page",
            "https://m.rbi.org.in/page",
            "https://rbi.org.in./page",
            "https://user@rbi.org.in/page",
            "https://rbi.org.in@example.com/page",
            "https://rbi.org.in:8443/page",
            "https://127.0.0.1/page",
            "file:///etc/passwd",
            "//rbi.org.in/page",
            "/page",
            "",
            "https://rbi.org.in/a\nb",
            "https://rbi.org.in:port/",
        ],
    )
    def test_anything_but_rbi_over_https_is_refused(
        self, fetcher: Fetcher, server: Server, address: str
    ) -> None:
        assert refusal(fetcher, address) is Reason.ADDRESS
        assert server.asked == []

    def test_the_usual_port_may_be_written(self, fetcher: Fetcher, server: Server) -> None:
        server.answers["rbi.org.in/page"] = Answer()

        assert fetcher.get("https://RBI.org.in:443/page", HTML_PAGE).status == 200


class TestRedirects:
    def test_one_to_an_allowed_host_is_followed(self, fetcher: Fetcher, server: Server) -> None:
        server.answers["rbi.org.in/page"] = redirect("https://www.rbi.org.in/page#part")
        server.answers["www.rbi.org.in/page"] = redirect("/final", 301)
        server.answers["www.rbi.org.in/final"] = Answer()

        assert fetcher.get("https://rbi.org.in/page", HTML_PAGE).address == (
            "https://www.rbi.org.in/final"
        )

    @pytest.mark.parametrize(
        "to",
        [
            "https://example.com/",
            "//example.com/",
            "http://www.rbi.org.in/page",
            "https://user@www.rbi.org.in/",
            "https://www.rbi.org.in:444/",
            "https://[bad/",
        ],
    )
    def test_one_to_anywhere_else_is_not(self, fetcher: Fetcher, server: Server, to: str) -> None:
        server.answers["www.rbi.org.in/page"] = redirect(to)

        assert refusal(fetcher, PAGE) in {Reason.REDIRECT, Reason.NETWORK}
        assert server.pages() == ["www.rbi.org.in/page"]

    def test_one_to_nowhere_is_refused(self, fetcher: Fetcher, server: Server) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(status=302)

        assert refusal(fetcher, PAGE) is Reason.REDIRECT

    def test_a_loop_ends_after_three(self, fetcher: Fetcher, server: Server) -> None:
        server.answers["www.rbi.org.in/page"] = redirect("/other")
        server.answers["www.rbi.org.in/other"] = redirect("/page")

        assert refusal(fetcher, PAGE) is Reason.REDIRECT
        assert len(server.pages()) == 4

    def test_one_to_a_page_that_robots_refuses_is_not_followed(
        self, fetcher: Fetcher, server: Server
    ) -> None:
        server.answers["www.rbi.org.in/page"] = redirect("/private/a")

        assert refusal(fetcher, PAGE) is Reason.ROBOTS
        assert server.pages() == ["www.rbi.org.in/page"]


class TestLimits:
    def test_a_file_that_announces_too_much_is_not_read(
        self, fetcher: Fetcher, server: Server
    ) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(
            b"", has_length=False, headers={"Content-Length": str(MAX_BYTES + 1)}
        )

        assert refusal(fetcher, PAGE) is Reason.TOO_LARGE

    def test_a_file_without_a_length_is_stopped_on_the_way(
        self, fetcher: Fetcher, server: Server, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(fetch, "MAX_BYTES", 100_000)
        server.answers["www.rbi.org.in/page"] = Answer(b"x" * 20_000_000, has_length=False)

        assert refusal(fetcher, PAGE) is Reason.TOO_LARGE
        # The rest was never sent. What was sent went into the buffers of the connection.
        assert server.sent_bytes < 15_000_000

    def test_the_limit_itself_is_allowed(
        self, fetcher: Fetcher, server: Server, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(fetch, "MAX_BYTES", 100_000)
        server.answers["www.rbi.org.in/page"] = Answer(b"x" * 100_000, has_length=False)

        assert fetcher.get(PAGE, HTML_PAGE).size == 100_000

    def test_the_limit_is_25_mb(self) -> None:
        assert MAX_BYTES == 25 * 1024 * 1024

    def test_a_page_that_takes_too_long_is_stopped(
        self, fetcher: Fetcher, server: Server, fake_time: FakeTime
    ) -> None:
        server.answers["www.rbi.org.in/page"] = Answer()
        fetcher.get(OTHER, HTML_PAGE)

        def be_slow() -> None:
            fake_time.seconds += fetch.TOTAL_SECONDS + 1

        server.on_request = be_slow

        assert refusal(fetcher, PAGE) is Reason.TOO_SLOW

    @pytest.mark.parametrize(
        ("content_type", "accept"),
        [
            ("application/octet-stream", HTML_PAGE),
            (None, HTML_PAGE),
            ("text/html", RSS),
            ("text/html", PDF),
            ("application/pdf", HTML_PAGE),
        ],
    )
    def test_an_unexpected_content_type_is_refused(
        self, fetcher: Fetcher, server: Server, content_type: str | None, accept: frozenset[str]
    ) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(content_type=content_type)

        assert refusal(fetcher, PAGE, accept) is Reason.CONTENT_TYPE

    def test_a_compressed_answer_is_refused(self, fetcher: Fetcher, server: Server) -> None:
        # We ask for none. The original bytes are what we hash, and a small file could unpack to
        # a huge one.
        server.answers["www.rbi.org.in/page"] = Answer(headers={"Content-Encoding": "gzip"})

        assert refusal(fetcher, PAGE) is Reason.ENCODING

    def test_half_a_page_is_refused(self, fetcher: Fetcher, server: Server) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(
            has_length=False, headers={"Content-Length": "9999"}
        )

        assert refusal(fetcher, PAGE) is Reason.NETWORK

    def test_certificates_are_checked(self) -> None:
        context = fetch.tls_context()

        assert context.verify_mode is ssl.CERT_REQUIRED
        assert context.check_hostname
        assert context.get_ca_certs()


class TestPace:
    def test_ten_seconds_pass_between_requests(
        self, fetcher: Fetcher, server: Server, fake_time: FakeTime
    ) -> None:
        server.answers["www.rbi.org.in/page"] = redirect("/other")
        server.answers["www.rbi.org.in/other"] = Answer()

        def take_time() -> None:
            fake_time.seconds += 3

        server.on_request = take_time

        fetcher.get(PAGE, HTML_PAGE)

        # robots.txt, the page, and where it leads. The gap starts when an answer has ended.
        assert len(server.asked) == 3
        assert fake_time.sleeps == [10, 10]

    def test_time_that_has_passed_counts(
        self, fetcher: Fetcher, server: Server, fake_time: FakeTime
    ) -> None:
        fetcher.get(PAGE, HTML_PAGE)
        fake_time.sleeps.clear()
        fake_time.seconds += 4
        fetcher.get(PAGE, HTML_PAGE)
        fake_time.seconds += 60
        fetcher.get(PAGE, HTML_PAGE)

        assert fake_time.sleeps == [6]

    def test_a_failed_request_counts_too(
        self, fetcher: Fetcher, server: Server, fake_time: FakeTime
    ) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(content_type="image/png")
        refusal(fetcher, PAGE)
        fake_time.sleeps.clear()
        fetcher.get(OTHER, HTML_PAGE)

        assert fake_time.sleeps == [10]

    def test_a_longer_crawl_delay_is_obeyed(
        self, fetcher: Fetcher, server: Server, fake_time: FakeTime
    ) -> None:
        server.answers["www.rbi.org.in/robots.txt"] = Answer(
            b"User-agent: *\nCrawl-delay: 25", content_type="text/plain"
        )
        fetcher.get(PAGE, HTML_PAGE)

        assert fake_time.sleeps == [25]

    @pytest.mark.parametrize("value", ["40", "Wed, 23 Dec 2026 06:30:40 GMT"])
    def test_a_short_retry_after_is_obeyed(
        self, fetcher: Fetcher, server: Server, fake_time: FakeTime, value: str
    ) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(status=503, headers={"Retry-After": value})

        assert fetcher.get(PAGE, HTML_PAGE).status == 503
        fetcher.get(OTHER, HTML_PAGE)
        fetcher.get(OTHER, HTML_PAGE)

        assert fake_time.sleeps == [10, 40, 10]

    @pytest.mark.parametrize("value", ["soon", "-5", "", "²", "Wed, 99 Dec 2026"])
    def test_a_retry_after_that_makes_no_sense_changes_nothing(
        self, fetcher: Fetcher, server: Server, fake_time: FakeTime, value: str
    ) -> None:
        headers = {"Retry-After": value.encode().decode("latin-1")}
        server.answers["www.rbi.org.in/page"] = Answer(status=503, headers=headers)
        fetcher.get(PAGE, HTML_PAGE)
        fetcher.get(OTHER, HTML_PAGE)

        assert fake_time.sleeps == [10, 10]


class TestRobots:
    def test_it_is_read_first_and_once_for_each_host(
        self, fetcher: Fetcher, server: Server
    ) -> None:
        fetcher.get(PAGE, HTML_PAGE)
        fetcher.get(OTHER, HTML_PAGE)
        fetcher.get("https://rbi.org.in/page", HTML_PAGE)

        assert server.asked == [
            "www.rbi.org.in/robots.txt",
            "www.rbi.org.in/page",
            "www.rbi.org.in/other",
            "rbi.org.in/robots.txt",
            "rbi.org.in/page",
        ]
        assert fetcher.robots == {"www.rbi.org.in": "read", "rbi.org.in": "read"}

    def test_a_page_that_it_refuses_is_not_asked_for(
        self, fetcher: Fetcher, server: Server
    ) -> None:
        assert refusal(fetcher, "https://www.rbi.org.in/private/a") is Reason.ROBOTS
        assert server.pages() == []

    @pytest.mark.parametrize(
        ("answer", "note"),
        [
            (Answer(status=404), "status 404"),
            (Answer(status=500), "status 500"),
            (Answer(status=403), "status 403"),
            # As on RBI's site in December 2026: an error page in place of the file.
            (Answer(b"<title>Request Rejected</title>"), "unexpected content type"),
            (Answer(b" <html>Error</html>", content_type="text/plain"), "not a robots.txt file"),
            (redirect("https://example.com/robots.txt"), "redirect not allowed"),
        ],
    )
    def test_one_that_cannot_be_read_is_recorded_and_the_pace_stays_slow(
        self, fetcher: Fetcher, server: Server, fake_time: FakeTime, answer: Answer, note: str
    ) -> None:
        server.answers["www.rbi.org.in/robots.txt"] = answer
        server.answers["www.rbi.org.in/page"] = Answer()

        assert fetcher.get(PAGE, HTML_PAGE).status == 200

        assert fetcher.robots == {"www.rbi.org.in": note}
        assert fake_time.sleeps == [10]


class TestBlocks:
    @pytest.mark.parametrize(
        ("answer", "why"),
        [
            (Answer(status=403), "status 403"),
            (Answer(status=429), "status 429"),
            (Answer(b"<title>Request Rejected</title>"), "a block page"),
            (Answer(b"<title>Request Rejected</title>", status=503), "a block page"),
        ],
    )
    def test_a_block_ends_the_whole_run(
        self, fetcher: Fetcher, server: Server, answer: Answer, why: str
    ) -> None:
        server.answers["www.rbi.org.in/page"] = answer

        for address in (PAGE, PAGE, OTHER, "https://rbi.org.in/page"):
            with pytest.raises(RunStoppedError, match=why) as caught:
                fetcher.get(address, HTML_PAGE)
            assert caught.value.retry_at is None

        assert server.pages() == ["www.rbi.org.in/page"]

    def test_a_block_page_in_place_of_the_feed_ends_it_too(
        self, fetcher: Fetcher, server: Server
    ) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(b"<title>Access Denied</title>")

        with pytest.raises(RunStoppedError):
            fetcher.get(PAGE, RSS)

    def test_the_time_to_come_back_is_reported(self, fetcher: Fetcher, server: Server) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(status=429, headers={"Retry-After": "3600"})

        with pytest.raises(RunStoppedError) as caught:
            fetcher.get(PAGE, HTML_PAGE)

        assert caught.value.retry_at == NOW + timedelta(hours=1)

    def test_a_long_wait_ends_the_run(self, fetcher: Fetcher, server: Server) -> None:
        server.answers["www.rbi.org.in/page"] = Answer(status=503, headers={"Retry-After": "3600"})

        with pytest.raises(RunStoppedError, match="wait") as caught:
            fetcher.get(PAGE, HTML_PAGE)

        assert caught.value.retry_at == NOW + timedelta(hours=1)

    def test_robots_txt_can_end_the_run_with_429(self, fetcher: Fetcher, server: Server) -> None:
        server.answers["www.rbi.org.in/robots.txt"] = Answer(status=429)

        with pytest.raises(RunStoppedError):
            fetcher.get(PAGE, HTML_PAGE)

        assert server.pages() == []


def test_no_connection_is_an_error_without_details(fake_time: FakeTime) -> None:
    def refuse(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("detail of the network")

    fetcher = Fetcher(
        sleep=fake_time.sleep,
        timer=fake_time.timer,
        new_transport=lambda: httpx.MockTransport(refuse),
    )
    with pytest.raises(FetchError) as caught:
        fetcher.get(PAGE, HTML_PAGE)

    assert caught.value.reason is Reason.NETWORK
    assert "detail" not in str(caught.value)
    assert fetcher.robots == {"www.rbi.org.in": "no complete answer"}
