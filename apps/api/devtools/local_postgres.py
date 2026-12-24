"""A Postgres server for tests and the demo, and one that keeps its data for the releases.

It runs the Postgres programs that the pixeltable-pgserver package ships. It doesn't use that
package's own launcher, which takes a lock in a per-user runtime folder: outside this repository
by default, and refused inside it when the repository folder is group-writable.

Both listen only on a unix socket. The data of the first is under .cache/ and is deleted at the end.
"""

import fcntl
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from sqlalchemy import URL, Connection, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

# The version planned for Neon, and the one CI uses. The package ships each version in its own
# folder, and keeps 16 in one without a number.
POSTGRES_MAJOR = 18

REPOSITORY = Path(__file__).resolve().parents[3]
DATA_ROOT = REPOSITORY / ".cache" / "postgres"
PGVECTOR = REPOSITORY / ".cache" / "pgvector"
"""Where `make pgvector` puts the one that it builds for this computer."""


def _programs() -> Path:
    # find_spec doesn't import the package, so its launcher never runs.
    spec = find_spec("pixeltable_pgserver")
    if spec is None or spec.origin is None:
        raise RuntimeError("pixeltable-pgserver is not installed. Run `make setup`.")
    programs = Path(spec.origin).parent / f"pginstall{POSTGRES_MAJOR}" / "bin"
    if not programs.is_dir():
        raise RuntimeError(f"pixeltable-pgserver doesn't include Postgres {POSTGRES_MAJOR}.")
    return programs


def program(name: str) -> str:
    """Return the path of one of the package's Postgres programs."""
    return str(_programs() / name)


def _run(name: str, *arguments: str) -> None:
    result = subprocess.run(  # noqa: S603 - fixed programs and arguments
        [program(name), *arguments],
        check=False,
        stdin=subprocess.DEVNULL,
        # A file and not a pipe: the server inherits it, so reading a pipe would never end.
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{name} failed with exit code {result.returncode}")


def _create(data: Path, *more: str) -> None:
    _run(
        "initdb",
        "--auth=trust",
        "--encoding=UTF8",
        "--no-locale",
        "--username=postgres",
        *more,
        f"--pgdata={data}",
    )


def _own_pgvector() -> str:
    """Look for pgvector in our own folder first, if it was built."""
    if not (PGVECTOR / "vector.so").exists():
        return ""
    return (
        f"-c extension_control_path='{PGVECTOR}:$system'"
        f" -c dynamic_library_path='{PGVECTOR}:$libdir'"
    )


@contextmanager
def _running(folder: Path, more: str, stop: str) -> Iterator[URL]:
    """Run the server whose files are in ``folder``, and yield its superuser URL."""
    data, log = folder / "data", folder / "log"
    options = f"-c listen_addresses='' {more} {_own_pgvector()} -k '{folder}'"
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
            query={"host": str(folder)},
        )
    finally:
        if (data / "postmaster.pid").exists():
            _run("pg_ctl", "stop", "-w", "-m", stop, "-D", str(data))


@contextmanager
def local_postgres() -> Iterator[URL]:
    """Run a new server and yield its superuser URL. Always stop it and delete its data."""
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=DATA_ROOT, prefix="") as name:
        folder = Path(name)
        _create(folder / "data", "--no-sync")
        with _running(folder, "-c fsync=off", "immediate") as url:
            yield url


@contextmanager
def kept_postgres(folder: Path) -> Iterator[URL]:
    """Run a server that keeps its files in ``folder``. Only one command can use it at a time."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    # The lock ends with this process, even if it is killed. Without it, a second command would
    # stop the server of the first.
    with (folder / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("another command is using this Postgres. Try again soon.") from None
        if not (folder / "data").exists():
            with TemporaryDirectory(dir=folder, prefix="new-") as unfinished:
                _create(Path(unfinished) / "data")
                (Path(unfinished) / "data").rename(folder / "data")
        with _running(folder, "", "fast") as url:
            yield url


@dataclass(frozen=True)
class DatabaseUrls:
    """One new, empty database, as seen by each role."""

    superuser: URL
    owner: URL
    api: URL


def _database_urls(server: URL, name: str) -> DatabaseUrls:
    database = server.set(database=name)
    return DatabaseUrls(
        superuser=database,
        owner=database.set(username="niyam_owner", password=None),
        api=database.set(username="niyam_api", password=None),
    )


def _create_database(connection: Connection, name: str) -> None:
    known = connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = 'niyam_owner'"))
    if not known:
        connection.execute(text("CREATE ROLE niyam_owner LOGIN CREATEROLE"))
    connection.execute(text(f"CREATE DATABASE {name} OWNER niyam_owner"))


@contextmanager
def new_database(server: URL) -> Iterator[DatabaseUrls]:
    """Create an empty database owned by a role that isn't a superuser. Drop it at the end."""
    name = f"niyam_{token_hex(6)}"
    engine = create_engine(server, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            _create_database(connection, name)
        try:
            _add_pgvector(server.set(database=name))
            yield _database_urls(server, name)
        finally:
            with engine.connect() as connection:
                connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    finally:
        engine.dispose()


def kept_database(server: URL) -> DatabaseUrls:
    """Return the database called niyam. Create it the first time."""
    engine = create_engine(server, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        if not connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = 'niyam'")):
            _create_database(connection, "niyam")
    engine.dispose()
    _add_pgvector(server.set(database="niyam"))
    return _database_urls(server, "niyam")


def check_pgvector(server: URL) -> None:
    """Compare two vectors once. A pgvector for another processor stops the server here."""
    _add_pgvector(server)
    engine = create_engine(server, poolclass=NullPool)
    sixteen = f"CAST('{[1] * 16}' AS halfvec)"
    try:
        with engine.connect() as connection:
            connection.execute(text(f"SELECT {sixteen} <=> {sixteen}"))
    except OperationalError:
        raise RuntimeError(
            "the pgvector of this Postgres doesn't run on this processor. Use make pgvector"
        ) from None


def _add_pgvector(database: URL) -> None:
    """Add the extension as the superuser. On Neon, the owner's role may do it by itself."""
    engine = create_engine(database, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    engine.dispose()


def allow_api_login(server: URL) -> None:
    """Let the API role sign in, as an operator does once for a real database."""
    engine = create_engine(server, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text("ALTER ROLE niyam_api LOGIN"))
    engine.dispose()
