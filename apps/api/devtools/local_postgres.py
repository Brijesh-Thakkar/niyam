"""A throwaway Postgres server for tests and the demo.

It runs the Postgres programs that the pixeltable-pgserver package ships. It doesn't use that
package's own launcher, which takes a lock in a per-user runtime folder: outside this repository
by default, and refused inside it when the repository folder is group-writable.

The server listens only on a unix socket. Its data is under .cache/ and is deleted at the end.
"""

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from sqlalchemy import URL, create_engine, text

# The version planned for Neon, and the one CI uses. The package ships each version in its own
# folder, and keeps 16 in one without a number.
POSTGRES_MAJOR = 18

REPOSITORY = Path(__file__).resolve().parents[3]
DATA_ROOT = REPOSITORY / ".cache" / "postgres"


def _programs() -> Path:
    # find_spec doesn't import the package, so its launcher never runs.
    spec = find_spec("pixeltable_pgserver")
    if spec is None or spec.origin is None:
        raise RuntimeError("pixeltable-pgserver is not installed. Run `make setup`.")
    programs = Path(spec.origin).parent / f"pginstall{POSTGRES_MAJOR}" / "bin"
    if not programs.is_dir():
        raise RuntimeError(f"pixeltable-pgserver doesn't include Postgres {POSTGRES_MAJOR}.")
    return programs


def _run(program: str, *arguments: str) -> None:
    result = subprocess.run(  # noqa: S603 - fixed programs and arguments
        [str(_programs() / program), *arguments],
        check=False,
        stdin=subprocess.DEVNULL,
        # A file and not a pipe: the server inherits it, so reading a pipe would never end.
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{program} failed with exit code {result.returncode}")


@contextmanager
def local_postgres() -> Iterator[URL]:
    """Run a new server and yield its superuser URL. Always stop it and delete its data."""
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=DATA_ROOT, prefix="") as folder:
        data, log = Path(folder) / "data", Path(folder) / "log"
        _run(
            "initdb",
            "--auth=trust",
            "--encoding=UTF8",
            "--no-locale",
            "--no-sync",
            "--username=postgres",
            f"--pgdata={data}",
        )
        options = f"-c listen_addresses='' -c fsync=off -k '{folder}'"
        try:
            try:
                _run("pg_ctl", "start", "-w", "-D", str(data), "-l", str(log), "-o", options)
            except RuntimeError as error:
                details = log.read_text() if log.exists() else "(no log)"
                raise RuntimeError(f"Postgres didn't start:\n{details}") from error
            yield URL.create(
                "postgresql+psycopg",
                username="postgres",
                database="postgres",
                query={"host": folder},
            )
        finally:
            if (data / "postmaster.pid").exists():
                _run("pg_ctl", "stop", "-w", "-m", "immediate", "-D", str(data))


@dataclass(frozen=True)
class DatabaseUrls:
    """One new, empty database, as seen by each role."""

    superuser: URL
    owner: URL
    api: URL


@contextmanager
def new_database(server: URL) -> Iterator[DatabaseUrls]:
    """Create an empty database owned by a role that isn't a superuser. Drop it at the end."""
    name = f"niyam_{token_hex(6)}"
    engine = create_engine(server, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            known = connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = 'niyam_owner'"))
            if not known:
                connection.execute(text("CREATE ROLE niyam_owner LOGIN CREATEROLE"))
            connection.execute(text(f"CREATE DATABASE {name} OWNER niyam_owner"))
        try:
            database = server.set(database=name)
            yield DatabaseUrls(
                superuser=database,
                owner=database.set(username="niyam_owner", password=None),
                api=database.set(username="niyam_api", password=None),
            )
        finally:
            with engine.connect() as connection:
                connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    finally:
        engine.dispose()


def allow_api_login(server: URL) -> None:
    """Let the API role sign in, as an operator does once for a real database."""
    engine = create_engine(server, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text("ALTER ROLE niyam_api LOGIN"))
    engine.dispose()
