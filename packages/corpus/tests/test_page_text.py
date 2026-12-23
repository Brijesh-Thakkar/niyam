"""Tests for counting words and recognising block pages. Every page here is invented."""

import pytest

from niyam_corpus.page_text import looks_like_a_block, visible_text

LONG = "<p>" + "The invented library lends books. " * 60 + "</p>"


def test_only_visible_text_counts() -> None:
    page = b"""<html><head><title>A title</title><style>p { color: red }</style>
      <script>var hidden = "no";</script></head>
      <body><!-- hidden --><p>One <b>two</b></p><noscript>hidden</noscript>
      <template><p>hidden</p></template>three&nbsp;four</body></html>"""

    text = visible_text(page)

    assert text.title == "A title"
    assert text.words == ["One", "two", "three", "four"]


def test_a_charset_that_is_wrong_or_unknown_does_not_matter() -> None:
    assert visible_text("<p>é one</p>".encode("latin-1")).words[1:] == ["one"]
    assert visible_text("<p>é one</p>".encode("latin-1"), "latin-1").words == ["é", "one"]
    assert visible_text(b"<p>one</p>", "no-such-charset").words == ["one"]


@pytest.mark.parametrize(
    "page",
    [
        "<title>Request Rejected</title>The requested URL was rejected. Your support ID is: 1",
        "<title>Access Denied</title>You don't have permission. Reference #18.x",
        "<title>Just a moment...</title><p>Checking your browser</p>",
        "<title>Attention Required! | Cloudflare</title>",
        "<html><iframe src='/_Incapsula_Resource?x=1'></iframe></html>",
        "<title>Site</title><p>Please complete the CAPTCHA to continue</p>",
    ],
)
def test_block_pages_are_recognised(page: str) -> None:
    assert looks_like_a_block(page.encode())


@pytest.mark.parametrize(
    "page",
    [
        "<title>Library</title><p>Two books at a time.</p>",
        f"<title>Library</title>{LONG}<p>Access denied. Captcha.</p>",
        f"<title>Library</title><script src='captcha.js'></script>{LONG}",
        "",
    ],
)
def test_other_pages_are_not(page: str) -> None:
    assert not looks_like_a_block(page.encode())
