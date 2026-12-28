"""A database whose live release holds invented rules, for the tests of the Ask page."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import URL, create_engine, text
from sqlalchemy.pool import NullPool

from fake_answering import ACCOUNT, FEE, NOW, STARTS, TOKEN, fill_data, quoting_chat
from fake_workers_ai import FakeCloudflare
from local_postgres import DatabaseUrls, allow_api_login, new_database
from niyam_api.answer_store import AnswerStore
from niyam_api.asking import Asking
from niyam_api.database import Database
from niyam_api.floor import Floor, pieces_sha256
from niyam_api.migrate import upgrade
from niyam_api.private_hashes import PrivateHashes
from niyam_api.workers_ai import WorkersAi
from niyam_core.clock import Clock, FixedClock
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_corpus.releases import Releases
from niyam_retrieval.models import RERANKER
from niyam_retrieval.vectors import VectorStore


@dataclass(frozen=True)
class FakeRelease:
    """The database, the live release and a floor that belongs to it."""

    urls: DatabaseUrls
    name: str
    floor: Floor

    def run(self, statement: str, **values: object) -> list[dict[str, object]]:
        """Run a statement as the owner."""
        engine = create_engine(self.urls.owner, poolclass=NullPool)
        with engine.begin() as connection:
            done = connection.execute(text(statement), values)
            return [dict(row) for row in done.mappings()] if done.returns_rows else []

    def forget_questions(self) -> None:
        """Start again, with every counter at zero and both switches on."""
        self.run("TRUNCATE answers, recent_visitors, used_tokens, daily_use, request_nonces")
        self.run("UPDATE switches SET is_on = true")


def fake_asking(
    database: Database,
    clock: Clock,
    key: bytes,
    floor: Floor | None = None,
    cloudflare: FakeCloudflare | None = None,
) -> Asking:
    """Answer from the fake models. Without a floor, no question is taken."""
    used = cloudflare or FakeCloudflare(chat=quoting_chat)
    return Asking(
        AnswerStore(database, clock, PrivateHashes([key])),
        database,
        clock,
        lambda limit: WorkersAi(ACCOUNT, TOKEN, used.connect, limit),
        floor,
    )


@contextmanager
def fake_release(
    server: URL, folder: Path, rules: Sequence[str] = (STARTS, FEE)
) -> Iterator[FakeRelease]:
    """Make a database, and publish the invented rules in it."""
    prepared = fill_data(folder, rules)
    content = prepared.with_vectors(EMBEDDING_MODEL, VectorStore(folder / "vectors"))
    with new_database(server) as urls:
        upgrade(urls.owner)
        allow_api_login(urls.superuser)
        engine = create_engine(urls.owner, poolclass=NullPool)
        releases = Releases(engine, FixedClock(NOW))
        name = releases.build(lambda: content)
        releases.approve(name, name)
        releases.publish(name)
        engine.dispose()
        floor = Floor(-1.0, EMBEDDING_MODEL, RERANKER, pieces_sha256(prepared.pieces))
        yield FakeRelease(urls, name, floor)
