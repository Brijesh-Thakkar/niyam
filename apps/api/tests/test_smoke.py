"""Tests for `make smoke`. The API is the real one, and a small function stands in for the site."""

import time
from collections.abc import Iterator, Mapping
from secrets import token_hex
from tempfile import TemporaryFile

import pytest

import http_client
import smoke
from http_client import Reply
from local_postgres import DatabaseUrls
from processes import running_api
from secrets_file import create
from site_demo import META

SITE, API = "https://site.example.com", "https://api.example.com"
HEADERS = {"content-security-policy": "default-src 'none'", "referrer-policy": "no-referrer"}
WAKING = Reply(503, HEADERS, '{"error": {"code": "waking"}}')
UNAVAILABLE = Reply(503, HEADERS, '{"error": {"code": "unavailable"}}')


@pytest.fixture(scope="module")
def key() -> str:
    return token_hex(32)


@pytest.fixture
def api_port(database: DatabaseUrls, key: str) -> Iterator[int]:
    with TemporaryFile("w+") as log, running_api(database.api, key, log) as port:
        yield port


class Site:
    """The live site and API, as the smoke test sees them."""

    def __init__(self, api_port: int) -> None:
        self.api_port = api_port
        self.meta = [Reply(200, HEADERS, "{}")]
        self.page = Reply(200, HEADERS, "<!doctype html>")
        self.sent: list[Mapping[str, str]] = []
        self.pauses: list[float] = []

    def get(self, origin: str, path: str, headers: Mapping[str, str]) -> Reply:
        self.sent.append(headers)
        if origin == API:
            return http_client.get(self.api_port, self.changed(path), headers)
        assert origin == SITE
        if path == "/":
            return self.page
        if path == META:
            return self.meta.pop(0) if len(self.meta) > 1 else self.meta[0]
        return Reply(404, HEADERS, '{"error": {"code": "not_found"}}')

    def changed(self, path: str) -> str:
        """What a proxy in front of the API does to a path: nothing, unless a test says so."""
        return path

    def check(self, key: str) -> bool:
        return smoke.check_site(
            self.get, SITE, API, bytes.fromhex(key), HEADERS, self.pauses.append
        )


def assert_nothing_secret(site: Site, key: str, output: str) -> None:
    signatures = [sent["x-niyam-signature"] for sent in site.sent if "x-niyam-signature" in sent]
    assert len(signatures) == 1
    assert signatures[0] not in output
    assert key not in output


def test_a_healthy_site_passes(api_port: int, key: str, capfd: pytest.CaptureFixture[str]) -> None:
    site = Site(api_port)
    site.meta.insert(0, WAKING)

    assert site.check(key)

    output = "".join(capfd.readouterr())
    assert "503 waking after 0 s, trying again" in output
    assert site.pauses == [smoke.SECONDS_BETWEEN_TRIES]
    assert "WRONG" not in output
    assert_nothing_secret(site, key, output)


@pytest.mark.parametrize("problem", ["changed path", "wrong key"])
def test_a_signature_that_does_not_match_fails(
    api_port: int, key: str, capfd: pytest.CaptureFixture[str], problem: str
) -> None:
    site = Site(api_port)
    used = key
    if problem == "changed path":
        site.changed = lambda path: path.replace("%28", "(").replace("%29", ")")  # type: ignore[method-assign]
    else:
        used = token_hex(32)

    assert not site.check(used)

    output = "".join(capfd.readouterr())
    assert "%28smoke%29 -> 401, expected 404" in output
    assert_nothing_secret(site, used, output)


def test_a_missing_header_fails(api_port: int, key: str, capfd: pytest.CaptureFixture[str]) -> None:
    site = Site(api_port)
    site.page = Reply(200, {"referrer-policy": "no-referrer"}, "")

    assert not site.check(key)

    assert "WRONG  it sends the right content-security-policy" in capfd.readouterr().out


def test_it_gives_up_after_two_minutes(
    api_port: int, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = Site(api_port)
    site.meta = [WAKING]
    monkeypatch.setattr(time, "monotonic", lambda: float(sum(site.pauses)))

    assert not site.check(key)

    assert sum(site.pauses) == smoke.WAKE_SECONDS


def test_an_api_without_its_database_is_not_waited_for(
    database: DatabaseUrls, key: str, capfd: pytest.CaptureFixture[str]
) -> None:
    # As when the end of DATABASE_URL was lost on its way to Render.
    cut_off = database.api.set(database="niy")
    with TemporaryFile("w+") as log, running_api(cut_off, key, log) as port:
        site = Site(port)
        site.meta = [UNAVAILABLE]

        assert not site.check(key)

    assert site.pauses == []
    output = "".join(capfd.readouterr())
    assert "GET /api/v1/meta -> 401, expected 401" in output
    assert "The API is awake, but it can't use its database." in output
    assert "the Worker itself refused" not in output
    assert_nothing_secret(site, key, output)


def test_a_worker_that_refuses_by_itself_does_not_blame_the_database(
    api_port: int, key: str, capfd: pytest.CaptureFixture[str]
) -> None:
    site = Site(api_port)
    site.meta = [UNAVAILABLE]

    assert not site.check(key)

    assert site.pauses == []
    output = "".join(capfd.readouterr())
    assert "the Worker itself refused" in output
    assert "can't use its database" not in output


def test_a_failure_shows_no_secret(
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    key: str,
) -> None:
    folder = tmp_path_factory.mktemp("smoke")
    create(folder / "secrets", {"EDGE_SIGNING_KEY": key})
    (folder / "_headers").write_text("/*\n  Content-Security-Policy: default-src 'none'\n")
    monkeypatch.setenv("NIYAM_SECRETS_FILE", str(folder / "secrets"))
    monkeypatch.setenv("SITE", SITE)
    monkeypatch.setenv("API", API)
    monkeypatch.setattr(smoke, "HEADERS_FILE", folder / "_headers")

    def fail(*_: object) -> Reply:
        raise ValueError(key)

    monkeypatch.setattr(smoke, "https_get", fail)

    with pytest.raises(SystemExit) as caught:
        smoke.main()

    assert caught.value.code == 1
    output = "".join(capfd.readouterr())
    assert "ValueError" in output
    assert key not in output


@pytest.mark.parametrize("name", ["SITE", "API"])
def test_both_addresses_must_be_https_origins(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], name: str
) -> None:
    monkeypatch.setenv("SITE", SITE)
    monkeypatch.setenv("API", API)
    monkeypatch.setenv(name, "http://example.com/path")

    with pytest.raises(SystemExit):
        smoke.main()

    assert f"{name} must look like https://" in capfd.readouterr().err


def test_the_expected_headers_come_from_the_build() -> None:
    text = "/*\n  Content-Security-Policy: a 'b'; c\n  Referrer-Policy: no-referrer\n"

    assert smoke.expected_headers(text) == {
        "content-security-policy": "a 'b'; c",
        "referrer-policy": "no-referrer",
    }
