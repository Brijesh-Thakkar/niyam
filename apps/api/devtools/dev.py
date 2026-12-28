"""Run the whole site until Ctrl-C: `make dev`.

With a Workers AI account and token in the private file, it answers from the live release on this
computer with the real models, and that uses neurons. Without them, it uses invented rules and a
fake model. Then the page says so.
"""

import os
import sys
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory

from sqlalchemy import URL, create_engine, text
from sqlalchemy.pool import NullPool

from answer_setup import FLOOR_FILE
from demo_api import demo_release
from local_postgres import allow_api_login, kept_database, kept_postgres, local_postgres
from local_site import running_worker
from niyam_api.migrate import upgrade
from private_errors import PrivateErrors, SafeError
from processes import port_is_free, running_api, stop_cleanly_on_signals
from secrets_file import REPOSITORY, VARIABLE, MissingValueError, read, secrets_path

PORT = 8787
MODELS = ("WORKERS_AI_ACCOUNT_ID", "WORKERS_AI_TOKEN")
DATA = REPOSITORY / "data" / "postgres"


def real_models(environment: Mapping[str, str]) -> dict[str, str] | None:
    """Read the account and the token from the private file, or return None for the demo."""
    if not environment.get(VARIABLE):
        return None
    try:
        file = secrets_path()
        return {name: read(file, name) for name in MODELS}
    except MissingValueError:
        return None


@contextmanager
def live_database(folder: Path = DATA) -> Iterator[URL]:
    """Open the database of `make release-build` as the API's role. It needs a live release."""
    with kept_postgres(folder) as server:
        urls = kept_database(server)
        upgrade(urls.owner)
        allow_api_login(urls.superuser)
        engine = create_engine(urls.owner, poolclass=NullPool)
        with engine.connect() as connection:
            if connection.scalar(text("SELECT count(*) FROM live_release")) != 1:
                raise SafeError("No release is live on this computer. Use make release-publish.")
        yield urls.api


@contextmanager
def _demo_database() -> Iterator[URL]:
    with (
        TemporaryDirectory() as folder,
        local_postgres() as server,
        demo_release(server, Path(folder)) as release,
    ):
        yield release.urls.api


def main() -> int:
    """Start everything, wait for Ctrl-C, and stop everything."""
    stop_cleanly_on_signals()
    with PrivateErrors():
        try:
            return _serve(real_models(os.environ))
        except SystemExit as stopped:
            print(f"{stopped} Stopped everything.")
    return 0


def _serve(models: Mapping[str, str] | None) -> int:
    if not port_is_free(PORT):
        print(f"Port {PORT} is in use. Stop the program that uses it, and try again.")
        return 1
    if models:
        print("REAL MODELS: every question uses neurons of your Cloudflare account.")
        if not FLOOR_FILE.exists():
            print("There is no floor yet, so no question is taken. See make eval-answers.")
    else:
        print("DEMO: invented rules and a fake model. Nothing here is a rule of RBI.")
    print("Your browser needs the internet for Cloudflare's check against bots.", flush=True)
    key = token_hex(32)
    more = {**models, "ANSWER_FLOOR_FILE": str(FLOOR_FILE)} if models else {}
    with (
        live_database() if models else _demo_database() as database,
        running_api(database, key, sys.stdout, more, is_demo=models is None) as api,
        running_worker(port=PORT, api_port=api, key=key, log=sys.stdout),
    ):
        print(f"\nReady: http://127.0.0.1:{PORT}  (Ctrl-C stops everything)\n", flush=True)
        while True:
            time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main())
