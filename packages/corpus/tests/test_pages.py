"""Tests for the list of pages and the check of their titles. Every page here is invented."""

import pytest

from niyam_corpus.fetch import HTML_PAGE
from niyam_corpus.pages import PAGES, direction_title

KYC = PAGES["cb-kyc-2025"]
TITLE = "Reserve Bank of India (Commercial Banks - Know Your Customer) Directions, 2025"


def html(text: str) -> bytes:
    return f"<title>Library</title><div>Home</div><h1>{text}</h1><p>Two books.</p>".encode()


def test_the_list_is_the_one_that_the_builder_chose() -> None:
    start = "https://www.rbi.org.in/scriptS/BS_ViewMasDirections.aspx?id="

    assert {name: page.address.removeprefix(start) for name, page in PAGES.items()} == {
        "cb-kyc-2025": "13141",
        "sfb-kyc-2025": "13109",
        "ucb-kyc-2025": "13014",
        "nbfc-kyc-2025": "12943",
        "cb-outsourcing-2025": "13139",
        "sfb-outsourcing-2025": "13107",
        "ucb-outsourcing-2025": "13012",
        "nbfc-outsourcing-2025": "12941",
        "cb-irac-2025": "13146",
        "cb-irac-2026": "13400",
    }
    assert all(page.accept == HTML_PAGE for page in PAGES.values())


def test_each_name_has_the_right_entity_and_topic() -> None:
    entities = {
        "cb": "Commercial Banks",
        "sfb": "Small Finance Banks",
        "ucb": "Urban Co-operative Banks",
        "nbfc": "Non-Banking Financial Companies",
    }
    topics = {
        "kyc": "Know Your Customer",
        "outsourcing": "Managing Risks in Outsourcing",
        "irac": "Asset Classification",
    }
    for name, page in PAGES.items():
        entity, topic, _ = name.split("-")
        assert (page.name, page.entity, page.topic) == (name, entities[entity], topics[topic])


@pytest.mark.parametrize(
    "title",
    [
        TITLE,
        "RESERVE BANK OF INDIA (COMMERCIAL BANKS \N{EN DASH} KNOW YOUR CUSTOMER) DIRECTIONS, 2025",
        "Reserve  Bank of\nIndia (Commercial&nbsp;Banks\N{EM DASH}Know Your Customer) "
        "Directions, 2025",
        "Reserve Bank of India (Commercial <b>Banks</b> - Know Your Customer) Directions, 2025",
        f"Master Direction - {TITLE} (Updated as on December 1, 2026)",
    ],
)
def test_case_spaces_and_dashes_do_not_matter(title: str) -> None:
    assert KYC.has_title(direction_title(html(title)))


@pytest.mark.parametrize(
    "dash", ["-", "\N{NON-BREAKING HYPHEN}", "\N{MINUS SIGN}", " \N{EN DASH} "]
)
def test_a_dash_inside_a_name_does_not_matter(dash: str) -> None:
    page = PAGES["ucb-outsourcing-2025"]
    title = (
        f"Reserve Bank of India (Urban Co{dash}operative Banks {dash} "
        "Managing Risks in Outsourcing) Directions, 2025"
    )

    assert page.has_title(direction_title(html(title)))


def test_a_topic_can_be_part_of_a_longer_one() -> None:
    title = (
        "Reserve Bank of India (Commercial Banks - Income Recognition, Asset Classification "
        "and Provisioning) Directions, 2025"
    )

    assert PAGES["cb-irac-2025"].has_title(direction_title(html(title)))


@pytest.mark.parametrize(
    "title",
    [
        TITLE.replace("Commercial", "Small Finance"),
        TITLE.replace("Know Your Customer", "Credit Facilities"),
        TITLE.replace(") Directions", ") Amendment Directions"),
        TITLE.replace("2025", "2026"),
        TITLE.replace(", 2025", ""),
        "Commercial Banks and Know Your Customer",
        "",
    ],
)
def test_a_wrong_title_is_refused(title: str) -> None:
    assert not KYC.has_title(direction_title(html(title)))


def test_the_year_tells_two_directions_on_one_topic_apart() -> None:
    title = TITLE.replace("Know Your Customer", "Asset Classification")

    assert PAGES["cb-irac-2025"].has_title(title)
    assert not PAGES["cb-irac-2026"].has_title(title)
    assert PAGES["cb-irac-2026"].has_title(title.replace("2025", "2026"))


def test_only_the_first_title_counts() -> None:
    """A Direction often names others in its text."""
    other = TITLE.replace("Know Your Customer", "Credit Facilities")

    assert not KYC.has_title(direction_title(html(f"{other}</h1><p>See the {TITLE}.</p>")))
    assert KYC.has_title(direction_title(html(f"{TITLE}</h1><p>See the {other}.</p>")))


def test_the_entity_and_topic_must_be_in_the_title_together() -> None:
    title = TITLE.replace("Know Your Customer", "Credit Facilities")

    assert not KYC.has_title(direction_title(html(f"{title}</h1><p>Know Your Customer</p>")))


def test_a_title_is_safe_to_print() -> None:
    title = direction_title(html(TITLE.replace("Your", "Your\x1b[31m")))

    assert title.isprintable()


def test_a_page_without_a_title_gives_an_empty_one() -> None:
    assert direction_title(b"<p>Two books.</p>") == ""
