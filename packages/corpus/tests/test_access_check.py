"""Tests for `make rbi-access` (COR-01, LAW-04, SEC-12). Every page here is invented."""

import hashlib
from collections.abc import Iterator

import pytest

from local_rbi import Answer, FakeTime, Server, fetcher_for
from niyam_corpus.access_check import PAGES, main
from niyam_corpus.fetch import Fetcher

SECRET = "zebra"  # noqa: S105 - a word of the pages, which must never be shown
FEED, LIST, DIRECTION, VERSIONS, AMENDMENT = (
    page.address.removeprefix("https://") for page in PAGES
)
ITEM = (
    f"<item><title>{SECRET}</title><description>&lt;p&gt;two books&lt;/p&gt;</description></item>"
)


def html(words: int, title: str = "Library") -> Answer:
    start = f"<title>{title}</title><p>Reserve Bank of India Master Directions"
    return Answer(f"{start} {f'{SECRET} ' * (words - 6)}</p>".encode())


def feed(items: str = ITEM, before: str = "") -> Answer:
    body = f'<?xml version="1.0"?>{before}<rss version="2.0"><channel>{items}</channel></rss>'
    return Answer(body.encode(), content_type="text/xml")


@pytest.fixture
def server() -> Server:
    server = Server()
    server.answers |= {
        FEED: feed(),
        LIST: html(400),
        DIRECTION: html(3_000),
        VERSIONS: html(100),
        AMENDMENT: html(200),
    }
    return server


@pytest.fixture
def fetcher(server: Server) -> Iterator[Fetcher]:
    with fetcher_for(server, FakeTime()) as fetcher:
        yield fetcher


def rows(output: str) -> list[list[str]]:
    lines = [line for line in output.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]


def test_the_five_pages_are_asked_for_once_in_order(
    fetcher: Fetcher, server: Server, capfd: pytest.CaptureFixture[str]
) -> None:
    assert main(fetcher) == 0

    assert server.pages() == [
        "rbi.org.in/notifications_rss.xml",
        "www.rbi.org.in/scriptS/BS_ViewMasterDirections.aspx",
        "www.rbi.org.in/scriptS/BS_ViewMasDirections.aspx?id=13141",
        "rbi.org.in/scripts/NotificationPreVersion.aspx?id=13155",
        "www.rbi.org.in/scripts/NotificationUser.aspx?Id=13699&Mode=0",
    ]
    out, err = capfd.readouterr()
    table = rows(out)
    assert [row[1] for row in table] == ["real page"] * 5
    body = server.answers[DIRECTION].body
    assert table[2][2:] == [
        "200",
        f"{len(body):,}",
        "0.0",
        hashlib.sha256(body).hexdigest()[:12],
        "3,000",
    ]
    assert table[0][-1] == "3"
    assert "robots.txt on rbi.org.in: read" in out
    assert "robots.txt on www.rbi.org.in: read" in out
    assert "Every page looks real." in out
    assert SECRET not in out + err


@pytest.mark.parametrize(
    ("address", "answer", "why"),
    [
        (LIST, html(20), "too few words"),
        (LIST, Answer(b"<p>" + b"book " * 500), "expected words are missing"),
        (LIST, html(400, "Error"), "an error page"),
        (LIST, Answer(status=404), "status 404"),
        (LIST, Answer(b"x", content_type="application/pdf"), "unexpected content type"),
        (FEED, feed(items=""), "a feed without items"),
        (FEED, Answer(b"<a><item/></a>", content_type="text/xml"), "not an RSS feed"),
        (FEED, Answer(b"<rss><", content_type="text/xml"), "not valid XML"),
        (
            FEED,
            feed(before=f'<!DOCTYPE rss [<!ENTITY a "{SECRET}">]>', items="<item>&a;</item>"),
            "XML with entities",
        ),
    ],
)
def test_a_page_that_is_not_real_fails_and_the_rest_is_still_checked(
    fetcher: Fetcher,
    server: Server,
    capfd: pytest.CaptureFixture[str],
    address: str,
    answer: Answer,
    why: str,
) -> None:
    server.answers[address] = answer

    assert main(fetcher) == 1

    out, err = capfd.readouterr()
    results = [row[1] for row in rows(out)]
    assert sorted(results) == sorted([f"FAILED: {why}"] + ["real page"] * 4)
    assert "At least one page failed." in out
    assert SECRET not in out + err


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (Answer(b"<title>Request Rejected</title><p>Your support ID is 1</p>"), "a block page"),
        (Answer(status=429, headers={"Retry-After": "3600"}), "status 429"),
    ],
)
def test_a_block_fails_and_nothing_more_is_asked(
    fetcher: Fetcher, server: Server, capfd: pytest.CaptureFixture[str], answer: Answer, why: str
) -> None:
    server.answers[LIST] = answer

    assert main(fetcher) == 1

    out = capfd.readouterr().out
    assert [row[1] for row in rows(out)] == [
        "real page",
        f"FAILED: {why}",
        *["not tried"] * 3,
    ]
    assert len(server.pages()) == 2
    assert ("come back after 2026-12-23 07:30 UTC" in out) == ("429" in why)
