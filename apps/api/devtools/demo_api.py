"""The API with invented rules and a fake model, for `make dev` and `make site-demo` only.

It isn't in the image, so production can't run it. It also refuses a database on another computer,
and labels itself in its meta. The Worker refuses that label unless it runs locally.
"""

import json
import logging
import os
import re
import sys
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import uvicorn
from sqlalchemy import URL, make_url, text

from fake_answering import ACCOUNT, TOKEN
from fake_release import FakeRelease, fake_release
from fake_workers_ai import FakeCloudflare
from niyam_answers.chat import WRITER_MODEL
from niyam_api.answer_store import AnswerStore
from niyam_api.app import create_app
from niyam_api.asking import Asking
from niyam_api.database import Database
from niyam_api.floor import Floor
from niyam_api.logs import configure_logging
from niyam_api.private_hashes import PrivateHashes
from niyam_api.workers_ai import WorkersAi
from niyam_core.canonical import sha256_of
from niyam_core.clock import SystemClock
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_retrieval.models import RERANKER

RULES = (
    "1. These Directions shall come into force with immediate effect.",
    "2. The fee for a late book is 5 coins for each week.",
    "3. A library shall keep the record of each loan for five years after the book is returned.",
    "4. A library shall repair a damaged book within 15 working days, unless its owner asks for it"
    " back.",
    "5. A visitor may borrow a map for two weeks, if a librarian has signed the card.",
)
"""Rules of a library that doesn't exist."""
THINKING_SECONDS = 1.0
"""Real models take longer. This is enough to see each step."""


class NotLocalError(Exception):
    """The demo was started for a database that isn't on this computer."""


def demo_chat(model: str, body: Mapping[str, Any]) -> str:
    """Copy the paragraph that shares the most words with the question, or refuse."""
    time.sleep(THINKING_SECONDS)
    sent = json.loads(body["messages"][1]["content"])
    if model != WRITER_MODEL:
        found = [{"id": one["id"], "verdict": "supported"} for one in sent["statements"]]
        return json.dumps({"verdicts": found})
    asked = _long_words(sent["question"])
    best = max(sent["paragraphs"], key=lambda one: len(asked & _long_words(one["text"])))
    if not asked & _long_words(best["text"]):
        missing = "not_covered: nothing about this"
        return json.dumps({"quotes": [], "claims": [], "conditions": [], "missing": missing})
    words = re.sub(r"^\d+\. ", "", best["text"])
    quote = {"paragraph_id": best["paragraph_id"], "text": words}
    claim = {"text": words, "quote_indexes": [0], "essential": True}
    return json.dumps({"quotes": [quote], "claims": [claim], "conditions": [], "missing": None})


def _long_words(words: str) -> set[str]:
    return {word for word in re.findall(r"[a-z]+", words.lower()) if len(word) > 3} - {"what"}


@contextmanager
def demo_release(server: URL, folder: Path) -> Iterator[FakeRelease]:
    """Publish the invented rules in a new database of a local server."""
    with fake_release(server, folder, RULES) as release:
        yield release


def demo_asking(database: Database, key: bytes) -> Asking:
    """Answer from the invented rules. Each call has a connection of its own."""
    with database.transaction() as connection:
        pieces = connection.scalars(
            text("SELECT piece_sha256 FROM live_release JOIN release_pieces USING (release_id)")
        )
        floor = Floor(-1.0, EMBEDDING_MODEL, RERANKER, sha256_of(sorted(pieces)))
    clock = SystemClock()
    return Asking(
        AnswerStore(database, clock, PrivateHashes([key])),
        database,
        clock,
        lambda limit: WorkersAi(
            ACCOUNT, TOKEN, lambda: FakeCloudflare(chat=demo_chat).connect(), limit
        ),
        floor,
    )


def require_local(address: str) -> None:
    """Raise unless the database listens on a socket in a folder, as ours do."""
    url = make_url(address)
    folder = url.query.get("host")
    is_socket = isinstance(folder, str) and folder.startswith("/")
    if url.host or not is_socket or set(url.query) != {"host"}:
        raise NotLocalError("The demo only runs with a database of its own on this computer.")


def main(environment: Mapping[str, str]) -> None:
    """Serve on this computer only."""
    configure_logging(sys.stdout)
    address, key = environment["DATABASE_URL"], bytes.fromhex(environment["EDGE_SIGNING_KEY"])
    require_local(address)
    logging.getLogger("niyam").warning("DEMO: invented rules and a fake model")
    database = Database(address)
    app = create_app(
        signing_keys=[key],
        database=database,
        clock=SystemClock(),
        asking=demo_asking(database, key),
        is_demo=True,
    )
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(environment["PORT"]),
        log_config=None,
        access_log=False,
        server_header=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main(os.environ)
