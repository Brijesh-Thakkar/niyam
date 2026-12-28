"""Access to Postgres as the API's own role (SEC-19)."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import URL, Connection, Engine, create_engine, event, make_url, text
from sqlalchemy.exc import ArgumentError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# These can send a connection somewhere other than the host in the URL.
REDIRECTING_OPTIONS = {"hostaddr", "service"}

INSERT_NONCE = text(
    "INSERT INTO request_nonces (nonce, expires_at) VALUES (:nonce, :expires_at)"
    " ON CONFLICT DO NOTHING"
)
LIVE_RELEASE_MODEL = text(
    "SELECT release_id, manifest #>> '{search,model}' AS model"
    " FROM live_release JOIN releases USING (release_id)"
)
DELETE_EXPIRED_NONCES = text("DELETE FROM request_nonces WHERE expires_at < :now")


class DatabaseUnavailableError(Exception):
    """The database didn't answer in time, or can't be reached."""


def connection_url(url: str) -> URL:
    """Return the URL to connect with. Any host that isn't local needs a verified certificate."""
    try:
        parsed = make_url(url)
    except ArgumentError:
        raise ValueError("the database URL is not a valid PostgreSQL URL") from None
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("the database URL is not a PostgreSQL URL")
    parsed = parsed.set(drivername="postgresql+psycopg")
    if _is_local(parsed):
        return parsed
    # This also replaces a weaker sslmode, such as the "require" in Neon's own examples.
    root = parsed.query.get("sslrootcert", "system")
    return parsed.update_query_dict({"sslmode": "verify-full", "sslrootcert": root})


def _is_local(url: URL) -> bool:
    if REDIRECTING_OPTIONS & url.query.keys():
        return False
    given = [url.host, *url.normalized_query.get("host", ())]
    hosts = [host for value in given if value for host in value.split(",")]
    # With no host at all, the driver looks elsewhere, so that doesn't count as local.
    return bool(hosts) and all(host in LOCAL_HOSTS or host.startswith("/") for host in hosts)


def _limit_statements(connection: Connection) -> None:
    # Set for each transaction, because a connection pooler such as Neon's can refuse it as a
    # connection option, and can give each transaction a different server connection.
    connection.exec_driver_sql("SET LOCAL statement_timeout = '3s'")


class Database:
    """A small pool of connections. Creating it doesn't connect."""

    def __init__(self, url: str) -> None:
        """Prepare the pool. Raise ``ValueError`` if the URL isn't usable."""
        self._engine = create_engine(
            connection_url(url),
            pool_size=3,
            max_overflow=2,
            pool_timeout=3,
            pool_pre_ping=True,  # the hosted database sleeps and drops idle connections
            hide_parameters=True,
            connect_args={
                "connect_timeout": 5,
                # Prepared statements belong to one server connection. Neon's pooler can use a
                # different one for each transaction.
                "prepare_threshold": None,
            },
        )
        event.listen(self._engine, "begin", _limit_statements)

    @property
    def engine(self) -> Engine:
        """For the search, which only reads. Its statements have the same time limit."""
        return self._engine

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        """Run statements in one transaction, each limited to 3 seconds.

        Raise ``DatabaseUnavailableError`` if the database can't be reached or takes too long.
        """
        try:
            with self._engine.begin() as connection:
                yield connection
        except (InterfaceError, OperationalError, PoolTimeoutError) as error:
            raise DatabaseUnavailableError from error

    def ping(self) -> None:
        """Raise ``DatabaseUnavailableError`` unless the database answers."""
        with self.transaction() as connection:
            connection.execute(text("SELECT 1"))

    def live_release_model(self) -> tuple[str, str | None] | None:
        """Return the live release and its embedding model. Nothing if no release is live."""
        with self.transaction() as connection:
            if connection.scalar(text("SELECT to_regclass('public.live_release')")) is None:
                return None
            row = connection.execute(LIVE_RELEASE_MODEL).one_or_none()
        return (row.release_id, row.model) if row else None

    def use_nonce(self, nonce: str, *, expires_at: datetime, now: datetime) -> bool:
        """Store a nonce. Return False if it was already used.

        The primary key makes this atomic: when two requests race, one waits for the other to
        commit and then finds the nonce taken.
        """
        with self.transaction() as connection:
            result = connection.execute(INSERT_NONCE, {"nonce": nonce, "expires_at": expires_at})
            is_new = result.rowcount == 1
            if is_new:
                connection.execute(DELETE_EXPIRED_NONCES, {"now": now})
        return is_new

    def close(self) -> None:
        """Close every connection."""
        self._engine.dispose()
