"""Prepare the production database: `make production-database`.

Only the builder runs this, in their own terminal. It asks for the owner's address, migrates, gives
the API's role a new password, proves that the role works, and writes the two secrets that Render
needs to a private file. It never shows an address, a password or a key.
"""

import sys
import time
import warnings
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from getpass import GetPassWarning, getpass
from pathlib import Path
from secrets import token_hex

from psycopg import errors, sql
from sqlalchemy import URL, create_engine, make_url, text
from sqlalchemy.exc import ArgumentError, ProgrammingError
from sqlalchemy.pool import NullPool

from certificates import trusted_certificates
from niyam_api.database import Database, DatabaseUnavailableError
from niyam_api.migrate import upgrade
from niyam_core.clock import SystemClock
from private_errors import PrivateErrors, SafeError
from secrets_file import check_can_create, create, secrets_path

POOLED = "-pooler"
ATTEMPTS = 6
SECONDS_BETWEEN_ATTEMPTS = 5

NOTHING_LOST = """\
What was changed: at most, some migrations ran. No password was changed and no file was written.
To start again: fix the problem and run the same command. Migrations that ran are skipped."""
OLD_SIGN_IN_LOST = """\
What was changed: the migrations ran. The role niyam_api may have a new password, which is saved
nowhere, so its old password may no longer work. No file was written.
To start again: fix the problem and run the same command. That is safe: it skips the migrations
and sets another new password. If the API is already live, it can't reach the database until you
have put the new DATABASE_URL and EDGE_SIGNING_KEY in Render, and deployed the Worker again."""


class Progress:
    """Prints each step, and knows what a failure would leave behind."""

    def __init__(self) -> None:
        """Start before anything has changed."""
        self.state = NOTHING_LOST

    def step(self, text: str) -> None:
        """Announce a step."""
        print(f"- {text} ...", flush=True)

    def done(self, result: str = "done") -> None:
        """Print the result of the step."""
        print(f"  {result}", flush=True)


def owner_address(given: str) -> URL:
    """Check the owner's address, and make it verify the server's certificate."""
    try:
        url = make_url(given.strip())
    except ArgumentError:
        raise SafeError("That is not a database address.") from None
    if url.get_backend_name() != "postgresql":
        raise SafeError("That is not a PostgreSQL address.")
    if not (url.host and url.username and url.password and url.database):
        raise SafeError("The address needs a user, a password, a host and a database name.")
    if url.host.split(".")[0].endswith(POOLED):
        raise SafeError("That is the pooled address. Turn pooling off in Neon, and copy it again.")
    # Only these options are kept, so nothing in the address can weaken or redirect the connection.
    query = {
        "sslmode": "verify-full",
        "sslrootcert": trusted_certificates(),
        "connect_timeout": "15",
    }
    if url.query.get("channel_binding") == "require":
        query["channel_binding"] = "require"
    return URL.create(
        "postgresql+psycopg",
        username=url.username,
        password=url.password,
        host=url.host,
        port=url.port,
        database=url.database,
        query=query,
    )


def pooled_address(owner: URL, password: str) -> URL:
    """Return the API role's address, through Neon's pooler."""
    first, dot, rest = (owner.host or "").partition(".")
    return owner.set(username="niyam_api", password=password, host=f"{first}{POOLED}{dot}{rest}")


def set_password(owner: URL, password: str) -> bool:
    """Set the API role's password and let it sign in. Say whether it already could."""
    engine = create_engine(owner, poolclass=NullPool, hide_parameters=True)
    with engine.begin() as connection:
        could_sign_in = connection.scalar(
            text("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'niyam_api'")
        )
        # Postgres takes no parameters here, so the driver quotes the value. It goes as text inside
        # the verified TLS connection, because Neon also has to pass it on to its pooler.
        statement = sql.SQL("ALTER ROLE niyam_api WITH LOGIN PASSWORD {}")
        cursor = connection.connection.cursor()
        cursor.execute(statement.format(sql.Literal(password)))
        cursor.close()
    return bool(could_sign_in)


def prove_api_role(address: URL, progress: Progress, pause: Callable[[float], None]) -> None:
    """Check that the API's role can do its job and nothing more."""
    database = Database(address.render_as_string(hide_password=False))
    try:
        progress.step("Signing in as niyam_api and storing a nonce")
        for attempt in range(1, ATTEMPTS + 1):
            now = SystemClock().now()
            try:
                stored = database.use_nonce(
                    token_hex(16), expires_at=now + timedelta(minutes=3), now=now
                )
            except DatabaseUnavailableError:
                if attempt == ATTEMPTS:
                    raise SafeError("niyam_api couldn't sign in or store a nonce.") from None
                # A new password can take a moment to reach the pooler.
                progress.done("not yet, trying again")
                pause(SECONDS_BETWEEN_ATTEMPTS)
            else:
                break
        if not stored:
            raise SafeError("The database didn't accept a new nonce.")
        progress.done()

        progress.step("Checking that niyam_api can't create a table")
        try:
            with database.transaction() as connection:
                connection.execute(text("CREATE TABLE niyam_must_not_exist (id int)"))
                connection.rollback()
        except ProgrammingError as error:
            if not isinstance(error.orig, errors.InsufficientPrivilege):
                raise
        else:
            raise SafeError("niyam_api was allowed to create a table. Don't use this database.")
        progress.done("refused, as it must be")
    finally:
        database.close()


def set_up(
    owner: URL,
    file: Path,
    pooled: Callable[[str], URL],
    progress: Progress,
    pause: Callable[[float], None] = time.sleep,
) -> None:
    """Do every step. ``pooled`` builds the API role's address from its new password."""
    progress.step("Running the migrations as the owner")
    upgrade(owner)
    progress.done()

    progress.step("Giving niyam_api a new random password")
    password, signing_key = token_hex(32), token_hex(32)
    progress.state = OLD_SIGN_IN_LOST
    could_sign_in = set_password(owner, password)
    progress.done("done. Its old password has stopped working" if could_sign_in else "done")

    address = pooled(password)
    prove_api_role(address, progress, pause)

    progress.step("Writing DATABASE_URL and EDGE_SIGNING_KEY to a new private file")
    # The path of the certificates is this computer's. The API's image sets its own.
    for_render = address.set(drivername="postgresql").difference_update_query(
        ["sslrootcert", "connect_timeout"]
    )
    values = {
        "DATABASE_URL": for_render.render_as_string(hide_password=False),
        "EDGE_SIGNING_KEY": signing_key,
    }
    create(file, values)
    progress.done("done, with mode 600")


def ask_for_owner_address() -> URL:
    """Ask without showing what is typed."""
    with warnings.catch_warnings():
        # getpass only warns when it can't hide the input. That isn't enough here.
        warnings.simplefilter("error", GetPassWarning)
        return owner_address(getpass("Owner's direct connection string (stays hidden): "))


def main() -> int:
    """Run in a terminal, or refuse."""
    progress = Progress()
    with PrivateErrors(lambda: progress.state):
        if not (sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty()):
            raise SafeError("Run this yourself, in a real terminal.")
        file = secrets_path()
        check_can_create(file)
        owner = ask_for_owner_address()
        set_up(owner, file, partial(pooled_address, owner), progress)
    print("\nThe production database is ready. The runbook says what to do with the file.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
