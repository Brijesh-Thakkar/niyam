"""Run the whole site until Ctrl-C: `make dev`."""

import sys
import time
from secrets import token_hex

from local_postgres import allow_api_login, local_postgres, new_database
from local_site import running_worker
from niyam_api.migrate import upgrade
from processes import port_is_free, running_api, stop_cleanly_on_signals

PORT = 8787


def main() -> int:
    """Start everything, wait for Ctrl-C, and stop everything."""
    stop_cleanly_on_signals()
    try:
        return _serve()
    except SystemExit as stopped:
        print(f"{stopped} Stopped everything, and deleted the data.")
        return 0


def _serve() -> int:
    if not port_is_free(PORT):
        print(f"Port {PORT} is in use. Stop the program that uses it, and try again.")
        return 1
    key = token_hex(32)
    print("Starting Postgres, the API and the Worker.", flush=True)
    with local_postgres() as server, new_database(server) as urls:
        upgrade(urls.owner)
        allow_api_login(urls.superuser)
        with (
            running_api(urls.api, key, sys.stdout) as api,
            running_worker(port=PORT, api_port=api, key=key, log=sys.stdout),
        ):
            print(f"\nReady: http://127.0.0.1:{PORT}  (Ctrl-C stops everything)\n", flush=True)
            while True:
                time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main())
