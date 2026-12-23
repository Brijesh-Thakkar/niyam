"""Tests for reading robots.txt (COR-01). The rules follow RFC 9309."""

import time

import pytest

from niyam_corpus.robots import RobotsRules


def allowed(text: str, path: str) -> bool:
    return RobotsRules.parse(text).allows(path)


@pytest.mark.parametrize(
    ("text", "path", "expected"),
    [
        ("", "/a", True),
        ("User-agent: *\nDisallow:", "/a", True),
        ("User-agent: *\nDisallow: /", "/a", False),
        ("User-agent: *\nDisallow: /", "/robots.txt", True),
        ("User-agent: *\nDisallow: /private", "/private/a", False),
        ("User-agent: *\nDisallow: /private", "/public", True),
        # The longest rule wins, in any order, and "allow" wins a tie.
        ("User-agent: *\nDisallow: /a\nAllow: /a/b", "/a/b/c", True),
        ("User-agent: *\nAllow: /a\nDisallow: /a/b", "/a/b/c", False),
        ("User-agent: *\nDisallow: /a\nAllow: /a", "/a", True),
        # Wildcards, and the end of the address.
        ("User-agent: *\nDisallow: /*.pdf$", "/x/y.pdf", False),
        ("User-agent: *\nDisallow: /*.pdf$", "/x/y.pdf?a=1", True),
        ("User-agent: *\nDisallow: /*.pdf", "/x/y.pdf?a=1", False),
        ("User-agent: *\nDisallow: /a*b*c", "/a-b-", True),
        ("User-agent: *\nDisallow: /ab*ab$", "/ab", True),
        ("User-agent: *\nDisallow: /page$", "/page", False),
        ("User-agent: *\nDisallow: /page$", "/pages", True),
        ("User-agent: *\nDisallow: /p?id=1", "/p?id=13", False),
        # Our own group replaces the general one, and several groups for us are joined.
        ("User-agent: *\nDisallow: /\n\nUser-agent: niyambot\nDisallow: /x", "/a", True),
        ("User-agent: NiyamBot/0.1\nDisallow: /", "/a", False),
        ("User-agent: other\nDisallow: /", "/a", True),
        ("User-agent: other\nUser-agent: NiyamBot\nDisallow: /a", "/a", False),
        ("User-agent: niyambot\nDisallow: /a\nUser-agent: niyambot\nDisallow: /b", "/a", False),
        ("User-agent: niyambot\nDisallow: /a\nUser-agent: niyambot\nDisallow: /b", "/b", False),
        # Small differences in how a file is written.
        ("\ufeffUSER-AGENT : * # all\r\n  disallow : /a # no\r\n", "/a", False),
        ("User-agent: *\nSitemap: /s\nDisallow: /a", "/a", False),
        ("Disallow: /", "/a", True),
        ("User-agent: *\nnonsense\nDisallow: /a", "/a", False),
        # The same address, written in two ways.
        ("User-agent: *\nDisallow: /%7ea", "/~a", False),
        ("User-agent: *\nDisallow: /a%2fb", "/a%2Fb", False),
        ("User-agent: *\nDisallow: /a%2Fb", "/a/b", True),
        ("User-agent: *\nDisallow: /न", "/%E0%A4%A8", False),
    ],
)
def test_rules(text: str, path: str, expected: bool) -> None:
    assert allowed(text, path) is expected


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("User-agent: *\nDisallow:", 0),
        ("User-agent: *\nCrawl-delay: 30", 30),
        ("User-agent: *\nCrawl-delay: 2.5", 2.5),
        ("User-agent: *\nCrawl-delay: nan", 0),
        ("User-agent: *\nCrawl-delay: -4", 0),
        ("User-agent: other\nCrawl-delay: 30", 0),
        ("User-agent: *\nCrawl-delay: 30\n\nUser-agent: niyambot\nCrawl-delay: 5", 5),
    ],
)
def test_crawl_delay(text: str, seconds: float) -> None:
    assert RobotsRules.parse(text).crawl_delay == seconds


def test_a_hostile_file_is_not_slow() -> None:
    text = "User-agent: *\n" + f"Disallow: /{'*a' * 2_000}b\n" * 50
    rules = RobotsRules.parse(text)
    started = time.perf_counter()

    assert rules.allows("/" + "a" * 5_000)

    assert time.perf_counter() - started < 5
