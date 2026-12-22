"""Apply database migrations as the owner role: `python -m niyam_api.migrate` (SEC-19).

The running API never does this. Its own role can't create or change tables.
"""

import os

from alembic import command
from alembic.config import Config
from sqlalchemy import URL

from niyam_api.database import connection_url


def _config(url: URL) -> Config:
    config = Config()
    config.set_main_option("script_location", "niyam_api:migrations")
    # Passed as an object, so the password never becomes part of a config file's text.
    config.attributes["url"] = url
    return config


def upgrade(url: URL) -> None:
    """Apply every migration that hasn't run yet."""
    command.upgrade(_config(url), "head")


def downgrade(url: URL, revision: str = "base") -> None:
    """Undo migrations back to ``revision``."""
    command.downgrade(_config(url), revision)


def main() -> None:
    """Upgrade the database in MIGRATION_DATABASE_URL."""
    url = os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        raise SystemExit("Set MIGRATION_DATABASE_URL to the owner role's database URL.")
    upgrade(connection_url(url))


if __name__ == "__main__":
    main()
