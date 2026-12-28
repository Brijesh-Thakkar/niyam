"""Tests for `make production-database` (SEC-19, SEC-21). The database here is a local one."""

import base64
import hashlib
import hmac
import os
import pty
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import URL, create_engine, make_url, text

import production_database
from local_postgres import DatabaseUrls
from niyam_api.database import Database
from niyam_api.settings import Settings
from private_errors import PrivateErrors, SafeError
from processes import INVENTED_MODELS
from production_database import Progress, owner_address, pooled_address, set_up

FAKE_PASSWORD = "fake-owner-password"  # noqa: S105
FAKE_HOST = "ep-fake-host-123.ap-southeast-1.aws.neon.example"
FAKE_ADDRESS = f"postgresql://owner:{FAKE_PASSWORD}@{FAKE_HOST}/niyam"


def run_with_errors_hidden(urls: DatabaseUrls, file: Path, api: URL) -> None:
    """What main() does after its questions, with the local server in place of Neon."""
    progress = Progress()
    with PrivateErrors(lambda: progress.state):
        set_up(urls.owner, file, lambda password: api.set(password=password), progress, pause)


def pause(_: float) -> None:
    """Don't wait."""


def scalar(url: URL, query: str) -> object:
    engine = create_engine(url)
    with engine.connect() as connection:
        value: object = connection.scalar(text(query))
    engine.dispose()
    return value


def password_matches(verifier: str, password: str) -> bool:
    """Check a password against what Postgres stores: SCRAM-SHA-256$rounds:salt$stored:server."""
    match = re.fullmatch(r"SCRAM-SHA-256\$(\d+):([^$]+)\$([^:]+):.+", verifier)
    assert match
    salt, stored = base64.b64decode(match[2]), base64.b64decode(match[3])
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(match[1]))
    client = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    return hashlib.sha256(client).digest() == stored


def test_it_works_from_start_to_finish(
    empty_database: DatabaseUrls, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "secrets"

    run_with_errors_hidden(empty_database, file, empty_database.api)

    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    values = dict(line.split("=", 1) for line in file.read_text().splitlines())
    assert set(values) == {"DATABASE_URL", "EDGE_SIGNING_KEY"}
    # The API accepts both values, and the address works.
    settings = Settings(
        edge_signing_key=values["EDGE_SIGNING_KEY"],  # type: ignore[arg-type]
        workers_ai_account_id=INVENTED_MODELS["WORKERS_AI_ACCOUNT_ID"],  # type: ignore[arg-type]
        workers_ai_token=INVENTED_MODELS["WORKERS_AI_TOKEN"],  # type: ignore[arg-type]
        database_url=values["DATABASE_URL"],  # type: ignore[arg-type]
    )
    database = Database(settings.database_url.get_secret_value())
    database.ping()
    database.close()

    password = make_url(values["DATABASE_URL"]).password
    assert password
    assert len(password) == 64
    verifier = scalar(
        empty_database.superuser,
        "SELECT rolpassword FROM pg_authid WHERE rolname = 'niyam_api'",
    )
    assert password_matches(str(verifier), password)
    assert scalar(empty_database.owner, "SELECT count(*) FROM request_nonces") == 1

    output = "".join(capfd.readouterr())
    assert "refused, as it must be" in output
    for secret in (password, values["EDGE_SIGNING_KEY"], values["DATABASE_URL"]):
        assert secret not in output


def test_running_it_again_sets_a_new_password(empty_database: DatabaseUrls, tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"

    run_with_errors_hidden(empty_database, first, empty_database.api)
    run_with_errors_hidden(empty_database, second, empty_database.api)

    assert not set(first.read_text().splitlines()) & set(second.read_text().splitlines())


def test_a_failure_before_the_password_says_that_nothing_changed(
    empty_database: DatabaseUrls,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(url: URL) -> None:
        raise ConnectionError(url.render_as_string(hide_password=False))

    monkeypatch.setattr(production_database, "upgrade", fail)
    urls = DatabaseUrls(
        empty_database.superuser,
        empty_database.owner.set(password=FAKE_PASSWORD),
        empty_database.api,
    )

    with pytest.raises(SystemExit):
        run_with_errors_hidden(urls, tmp_path / "secrets", urls.api)

    output = "".join(capfd.readouterr())
    assert "No password was changed" in output
    assert FAKE_PASSWORD not in output
    assert "postgresql" not in output
    assert not (tmp_path / "secrets").exists()


def test_a_failure_after_the_password_says_how_to_start_again(
    empty_database: DatabaseUrls,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    passwords = iter(["fakepassword" * 4, "fakesigningkey" * 4, *["a" * 32] * 20])
    monkeypatch.setattr(production_database, "token_hex", lambda _: next(passwords))
    unreachable = empty_database.api.set(query={"host": "/nonexistent-folder"})

    with pytest.raises(SystemExit):
        run_with_errors_hidden(empty_database, tmp_path / "secrets", unreachable)

    output = "".join(capfd.readouterr())
    assert output.count("not yet, trying again") == production_database.ATTEMPTS - 1
    assert "may have a new password, which is saved\nnowhere" in output
    assert "run the same command" in output
    assert not re.search("fakepassword|fakesigningkey|nonexistent-folder|Traceback", output)
    assert not (tmp_path / "secrets").exists()


def test_a_role_with_too_many_rights_is_refused(
    empty_database: DatabaseUrls, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        # As if the address led to the owner and not to the API's role.
        run_with_errors_hidden(empty_database, tmp_path / "secrets", empty_database.owner)

    assert "was allowed to create a table" in "".join(capfd.readouterr())
    assert not (tmp_path / "secrets").exists()
    exists = "SELECT to_regclass('niyam_must_not_exist') IS NOT NULL"
    assert scalar(empty_database.owner, exists) is False


@pytest.mark.parametrize(
    "options", ["", "?sslmode=disable", "?sslmode=require&hostaddr=203.0.113.7&service=x"]
)
def test_the_certificate_is_always_verified(options: str) -> None:
    owner = owner_address(FAKE_ADDRESS + options)
    api = pooled_address(owner, "new")

    for url in (owner, api):
        assert set(url.query) == {"sslmode", "sslrootcert", "connect_timeout"}
        assert url.query["sslmode"] == "verify-full"
    assert api.host == "ep-fake-host-123-pooler.ap-southeast-1.aws.neon.example"
    assert (api.username, api.password, api.database) == ("niyam_api", "new", "niyam")


@pytest.mark.parametrize(
    ("given", "reason"),
    [
        (FAKE_ADDRESS.replace(".ap-", "-pooler.ap-"), "pooled"),
        (FAKE_ADDRESS.replace("postgresql:", "mysql:"), "PostgreSQL"),
        (f"owner:{FAKE_PASSWORD}", "not a database address"),
        (f"postgresql://owner:{FAKE_PASSWORD}@/niyam", "needs a user"),
        (f"postgresql://owner@{FAKE_HOST}/niyam", "needs a user"),
    ],
)
def test_a_wrong_address_is_refused_without_repeating_it(given: str, reason: str) -> None:
    with pytest.raises(SafeError, match=reason) as caught:
        owner_address(given)

    assert FAKE_PASSWORD not in str(caught.value)
    assert FAKE_HOST not in str(caught.value)


def command(file: Path) -> tuple[list[str], dict[str, str]]:
    environment = {**os.environ, "NIYAM_SECRETS_FILE": str(file)}
    return [sys.executable, production_database.__file__], environment


def test_it_refuses_to_run_without_a_terminal(tmp_path: Path) -> None:
    arguments, environment = command(tmp_path / "secrets")

    result = subprocess.run(  # noqa: S603
        arguments, env=environment, input=FAKE_ADDRESS, capture_output=True, text=True, check=False
    )

    assert result.returncode == 1
    assert "real terminal" in result.stderr
    assert FAKE_PASSWORD not in result.stdout + result.stderr


def test_in_a_terminal_nothing_typed_is_shown(tmp_path: Path) -> None:
    # Nothing listens on this port, so the first connection fails at once.
    address = f"postgresql://owner:{FAKE_PASSWORD}@127.0.0.1:1/fake-database"
    arguments, environment = command(tmp_path / "secrets")
    ours, theirs = pty.openpty()
    process = subprocess.Popen(  # noqa: S603
        arguments,
        env=environment,
        stdin=theirs,
        stdout=theirs,
        stderr=theirs,
        start_new_session=True,
    )
    os.close(theirs)
    output = b""
    while b"hidden): " not in output:
        output += os.read(ours, 1024)
    os.write(ours, address.encode() + b"\n")
    try:
        while chunk := os.read(ours, 1024):
            output += chunk
    except OSError:  # Linux reports the end of a terminal like this
        pass
    os.close(ours)

    assert process.wait(timeout=30) == 1
    shown = output.decode()
    assert "FAILED: OperationalError" in shown
    assert "No password was changed" in shown
    assert not re.search(rf"{FAKE_PASSWORD}|127\.0\.0\.1|fake-database|Traceback", shown)
    assert not (tmp_path / "secrets").exists()
