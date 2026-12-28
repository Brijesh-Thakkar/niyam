"""Start the API: `python -m niyam_api`."""

import logging
import sys

import uvicorn

from niyam_api.answer_store import AnswerStore
from niyam_api.app import create_app
from niyam_api.asking import Asking
from niyam_api.database import Database, DatabaseUnavailableError
from niyam_api.embedding_model import WrongModelError, check_embedding_model
from niyam_api.floor import FloorError, read_floor
from niyam_api.logs import configure_logging
from niyam_api.private_hashes import PrivateHashes
from niyam_api.settings import SettingsError, load_settings
from niyam_api.workers_ai import visitor_service
from niyam_core.clock import SystemClock


def main() -> None:
    """Read the settings and serve, or exit with a reason that shows no secret."""
    configure_logging(sys.stdout)
    try:
        settings = load_settings()
        database = Database(settings.database_url.get_secret_value())
        floor = read_floor(settings.answer_floor_file) if settings.answer_floor_file else None
        _check_release(database)
    except (SettingsError, ValueError, FloorError, WrongModelError) as error:
        # All are written to name the problem and never the value.
        logging.getLogger("niyam").critical("%s", error)
        raise SystemExit(1) from None

    if floor is None:
        logging.getLogger("niyam").warning("there is no floor, so no question is taken")
    clock = SystemClock()
    make_service = visitor_service(
        settings.workers_ai_account_id.get_secret_value(),
        settings.workers_ai_token.get_secret_value(),
    )
    store = AnswerStore(database, clock, PrivateHashes(settings.signing_keys))
    asking = Asking(store, database, clock, make_service, floor)
    uvicorn.run(
        create_app(
            signing_keys=settings.signing_keys, database=database, clock=clock, asking=asking
        ),
        host=settings.api_host,
        port=settings.port,
        log_config=None,  # keep our JSON logs
        access_log=False,
        server_header=False,
        proxy_headers=False,  # the client's address comes from the signed header only
    )


def _check_release(database: Database) -> None:
    try:
        check_embedding_model(database)
    except DatabaseUnavailableError:
        # The hosted database can be asleep. /readyz checks again before any traffic.
        logging.getLogger("niyam").warning("the database didn't answer, so its release is unknown")
    except WrongModelError:
        database.close()
        raise


if __name__ == "__main__":
    main()
