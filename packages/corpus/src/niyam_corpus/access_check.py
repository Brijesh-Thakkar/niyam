"""Checks whether this computer can open RBI's pages: `make rbi-access` (COR-01, COR-02).

It asks for robots.txt on both hosts and for five pages, once each, and takes about a minute. It
prints numbers and fixed words, never the text of a page, and it saves nothing (LAW-04).
"""

import sys
from dataclasses import dataclass
from datetime import UTC
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring

from niyam_corpus.fetch import HTML_PAGE, RSS, Download, Fetcher, FetchError, RunStoppedError
from niyam_corpus.page_text import visible_text

_ERROR_TITLES = ("error", "not found", "unavailable", "denied", "rejected")


@dataclass(frozen=True)
class Page:
    """An address, and what the real page has at least."""

    name: str
    address: str
    least_words: int = 1
    expected: tuple[str, ...] = ()
    accept: frozenset[str] = HTML_PAGE


PAGES = (
    Page("Notifications feed", "https://rbi.org.in/notifications_rss.xml", accept=RSS),
    Page(
        "List of Master Directions",
        "https://www.rbi.org.in/scriptS/BS_ViewMasterDirections.aspx",
        300,
        ("reserve bank of india", "master directions"),
    ),
    Page(
        "One Master Direction",
        "https://www.rbi.org.in/scriptS/BS_ViewMasDirections.aspx?id=13141",
        2_000,
        ("reserve bank of india", "directions"),
    ),
    Page(
        "Previous versions",
        "https://rbi.org.in/scripts/NotificationPreVersion.aspx?id=13155",
        50,
        ("reserve bank of india", "directions"),
    ),
    Page(
        "One amendment",
        "https://www.rbi.org.in/scripts/NotificationUser.aspx?Id=13699&Mode=0",
        100,
        ("reserve bank of india", "directions"),
    ),
)


def _judge(page: Page, download: Download) -> tuple[int, str]:
    """Count the visible words, and say what is wrong. No reason means that it looks real."""
    if page.accept == RSS and download.status == 200:
        return _judge_feed(download.body)
    text = visible_text(download.body, download.charset)
    count = len(text.words)
    if download.status != 200:
        return count, f"status {download.status}"
    if any(word in text.title.lower() for word in _ERROR_TITLES):
        return count, "an error page"
    if count < page.least_words:
        return count, "too few words"
    joined = " ".join(text.words).lower()
    if not all(words in joined for words in page.expected):
        return count, "expected words are missing"
    return count, ""


def _judge_feed(body: bytes) -> tuple[int, str]:
    try:
        root = fromstring(body)  # refuses entities and anything external (SEC-12)
    except DefusedXmlException:
        return 0, "XML with entities"
    except ParseError:
        return 0, "not valid XML"
    if root.tag != "rss":
        return 0, "not an RSS feed"
    items = root.findall("./channel/item")
    # The text of an item can itself be HTML.
    text = " ".join(" ".join(item.itertext()) for item in items)
    return len(visible_text(text.encode()).words), "" if items else "a feed without items"


def _row(*cells: str) -> str:
    return f"| {' | '.join(cells)} |"


def main(fetcher: Fetcher | None = None) -> int:
    """Check every page. Return 0 only if all of them look real."""
    fetcher = fetcher or Fetcher()
    stopped: RunStoppedError | None = None
    all_real = True
    print(_row("Page", "Result", "Status", "Bytes", "Seconds", "SHA-256", "Visible words"))
    print(_row(*["---"] * 7), flush=True)
    for page in PAGES:
        cells = ["-"] * 5
        if stopped:
            result = "not tried"
        else:
            try:
                download = fetcher.get(page.address, page.accept)
            except RunStoppedError as error:
                stopped, problem = error, str(error)
            except FetchError as error:
                problem = str(error)
            else:
                count, problem = _judge(page, download)
                cells = [
                    str(download.status),
                    f"{download.size:,}",
                    f"{download.seconds:.1f}",
                    download.sha256[:12],
                    f"{count:,}",
                ]
            result = f"FAILED: {problem}" if problem else "real page"
        all_real &= result == "real page"
        print(_row(page.name, result, *cells), flush=True)

    print()
    for host, note in fetcher.robots.items():
        print(f"- robots.txt on {host}: {note}")
    if stopped:
        print("- The site refused, so nothing more was asked. Don't try to get around it.")
        if stopped.retry_at:
            print(f"- It said to come back after {stopped.retry_at.astimezone(UTC):%F %H:%M} UTC.")
    print("\nEvery page looks real." if all_real else "\nAt least one page failed.")
    return 0 if all_real else 1


if __name__ == "__main__":
    sys.exit(main())
