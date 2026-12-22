"""Start the API: `python -m niyam_api`."""

import logging
import sys

import uvicorn

from niyam_api.app import create_app
from niyam_api.database import Database
from niyam_api.logs import configure_logging
from niyam_api.settings import SettingsError, load_settings
from niyam_core.clock import SystemClock


def main() -> None:
    """Read the settings and serve, or exit with a reason that shows no secret."""
    configure_logging(sys.stdout)
    try:
        settings = load_settings()
        database = Database(settings.database_url.get_secret_value())
    except (SettingsError, ValueError) as error:
        # Both are written to name the problem and never the value.
        logging.getLogger("niyam").critical("%s", error)
        raise SystemExit(1) from None

    uvicorn.run(
        create_app(signing_keys=settings.signing_keys, database=database, clock=SystemClock()),
        host=settings.api_host,
        port=settings.port,
        log_config=None,  # keep our JSON logs
        access_log=False,
        server_header=False,
        proxy_headers=False,  # the client's address comes from the signed header only
    )


if __name__ == "__main__":
    main()
