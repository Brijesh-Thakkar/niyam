"""Tests for deploying the site (SEC-21). Every deployment here is a dry run."""

import json
import subprocess
import sys
from pathlib import Path
from secrets import token_hex

import pytest

import edge
from secrets_file import REPOSITORY, create

KEY = token_hex(32)
WIDGET = {
    "TURNSTILE_SITE_KEY": f"0x{token_hex(12)}",
    "TURNSTILE_SECRET_KEY": f"0x{token_hex(16)}",
}
OTHER_SECRET = "postgresql://fake-user:fake-password@fake-host/fake"  # noqa: S105


@pytest.fixture(autouse=True)
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    file = tmp_path / "secrets"
    create(file, {"DATABASE_URL": OTHER_SECRET, "EDGE_SIGNING_KEY": KEY, **WIDGET})
    monkeypatch.setenv("NIYAM_SECRETS_FILE", str(file))
    monkeypatch.setenv("API_ORIGIN", "https://api.example.com")
    monkeypatch.setenv("DRY_RUN", "1")
    # A test must never be able to use a real login.
    monkeypatch.setattr(edge, "LOGIN_FOLDER", tmp_path / "login")
    return file


@pytest.fixture
def page(tmp_path: Path) -> str:
    """Something to deploy, because tests don't build the page."""
    folder = tmp_path / "page"
    folder.mkdir()
    (folder / "index.html").write_text("<!doctype html><title>Test</title>")
    return f"--assets={folder}"


def test_a_dry_run_of_the_real_wrangler_shows_no_secret(
    page: str, capfd: pytest.CaptureFixture[str]
) -> None:
    assert edge.deploy(dry_run=True, extra=[page]) == 0

    output = "".join(capfd.readouterr())
    assert "--dry-run: exiting now" in output
    assert "EDGE_SIGNING_KEY" in output
    assert "LOCAL_DEVELOPMENT" not in output
    assert "TURNSTILE_SECRET_KEY" in output
    for secret in (KEY, *WIDGET.values()):
        assert secret not in output
    assert "fake" not in output


def test_a_failure_of_the_real_wrangler_shows_no_secret(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    assert edge.deploy(dry_run=True, extra=[f"--assets={tmp_path}/missing"]) != 0

    output = "".join(capfd.readouterr())
    assert "ERROR" in output
    assert KEY not in output
    assert "fake" not in output


def test_only_the_workers_own_keys_are_passed_on_and_only_through_standard_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    # Stands in for wrangler: it notes what it was given, and then leaks the key.
    note = tmp_path / "note"
    program = (
        "import json, os, sys; given = sys.stdin.read();"
        f"json.dump([sys.argv, dict(os.environ), given], open({str(note)!r}, 'w')); print(given)"
    )
    monkeypatch.setattr(edge, "wrangler_command", lambda: [sys.executable, "-c", program])
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "fake-token")

    assert edge.main(["deploy"]) == 0

    arguments, environment, given = json.loads(note.read_text())
    assert json.loads(given) == {"EDGE_SIGNING_KEY": KEY, **WIDGET}
    assert "--dry-run" in arguments
    assert "--var=API_ORIGIN:https://api.example.com" in arguments
    for secret in (KEY, *WIDGET.values()):
        assert secret not in str(arguments) + str(environment)
    assert "fake" not in str(arguments) + str(environment)
    output = "".join(capfd.readouterr())
    assert "[hidden]" in output
    for secret in (KEY, *WIDGET.values()):
        assert secret not in output


def test_without_the_widget_only_the_signing_key_is_passed_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    create(tmp_path / "older", {"EDGE_SIGNING_KEY": KEY})
    monkeypatch.setenv("NIYAM_SECRETS_FILE", str(tmp_path / "older"))

    assert edge.turnstile_keys() == {}
    assert "the site takes no questions" in capfd.readouterr().out


@pytest.mark.parametrize(
    "widget",
    [
        {"TURNSTILE_SITE_KEY": WIDGET["TURNSTILE_SITE_KEY"]},
        {**WIDGET, "TURNSTILE_SECRET_KEY": "1x0000000000000000000000000000000AA"},
        {**WIDGET, "TURNSTILE_SITE_KEY": "0x"},
    ],
    ids=["one of the two", "a test key", "a short one"],
)
def test_a_widget_that_the_worker_would_refuse_is_not_deployed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    widget: dict[str, str],
) -> None:
    create(tmp_path / "other", {"EDGE_SIGNING_KEY": KEY, **widget})
    monkeypatch.setenv("NIYAM_SECRETS_FILE", str(tmp_path / "other"))

    with pytest.raises(SystemExit):
        edge.main(["deploy"])
    output = "".join(capfd.readouterr())
    assert "TURNSTILE" in output
    for value in widget.values():
        assert len(value) < 3 or value not in output


@pytest.mark.parametrize(
    "origin",
    [
        "",
        "http://api.example.com",
        "https://api.example.com/",
        "https://api.example.com/v1",
        "https://api.example.com?a=1",
        "https://api.example.com#a",
        "https://api.example.com:8443",
        "https://user:pass@api.example.com",
        "https://api.example.com\n",
        "https://API.example.com",
        "https://localhost",
        "https://127.0.0.1",
        "api.example.com",
    ],
)
def test_the_api_address_must_be_https_with_nothing_after_the_host(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], origin: str
) -> None:
    monkeypatch.setenv("API_ORIGIN", origin)

    with pytest.raises(SystemExit) as caught:
        edge.main(["deploy"])

    assert caught.value.code == 1
    assert "API_ORIGIN must look like https://" in capfd.readouterr().err


@pytest.mark.parametrize("key", ["deadbeef" * 8, "ab" * 16, "not hex"])
def test_a_weak_key_is_refused_without_repeating_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], key: str
) -> None:
    create(tmp_path / "weak", {"EDGE_SIGNING_KEY": key})
    monkeypatch.setenv("NIYAM_SECRETS_FILE", str(tmp_path / "weak"))

    with pytest.raises(SystemExit):
        edge.main(["deploy"])

    output = "".join(capfd.readouterr())
    assert "not a strong key" in output
    assert key not in output


def test_a_wrong_dry_run_value_does_not_deploy(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object, **__: object) -> None:
        raise AssertionError("it must not start a program")

    monkeypatch.setattr(subprocess, "Popen", fail)
    monkeypatch.setenv("DRY_RUN", "true")

    with pytest.raises(SystemExit) as caught:
        edge.main(["deploy"])

    assert caught.value.code == 1


def test_the_login_is_kept_outside_the_repository() -> None:
    result = subprocess.run(
        [sys.executable, "-c", "import edge; print(edge.LOGIN_FOLDER)"],
        cwd=Path(edge.__file__).parent,
        capture_output=True,
        text=True,
        check=True,
    )

    assert not Path(result.stdout.strip()).is_relative_to(REPOSITORY)
