"""Alembic runs this file for every command. See niyam_api.migrate for how it is started."""

from alembic import context
from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

url = context.config.attributes["url"]
if not isinstance(url, URL):
    raise TypeError("start migrations with niyam_api.migrate")

engine = create_engine(url, poolclass=NullPool)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()
