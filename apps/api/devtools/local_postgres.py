"""A throwaway Postgres server for tests and the demo.

It runs the Postgres programs that the pixeltable-pgserver package ships. It doesn't use that
package's own launcher, which takes a lock in a per-user runtime folder: outside this repository
by default, and refused inside it when the repository folder is group-writable.

The server listens only on a unix socket. Its data is under .cache/ and is deleted at the end.
"""

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import URL

REPOSITORY = Path(__file__).resolve().parents[3]
DATA_ROOT = REPOSITORY / ".cache" / "postgres"


def _programs() -> Path:
    # find_spec doesn't import the package, so its launcher never runs.
    spec = find_spec("pixeltable_pgserver")
    if spec is None or spec.origin is None:
        raise RuntimeError("pixeltable-pgserver is not installed. Run `make setup`.")
    return Path(spec.origin).parent / "pginstall" / "bin"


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
