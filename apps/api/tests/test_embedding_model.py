"""Tests that the API refuses a release of another embedding model (RET-04)."""

import json
from collections.abc import Iterator

import pytest
import uvicorn
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from local_postgres import DatabaseUrls
from niyam_api.__main__ import main
from niyam_api.database import Database
from niyam_api.embedding_model import WrongModelError, check_embedding_model
from niyam_core.embedding import EMBEDDING_MODEL, QWEN3
from processes import INVENTED_MODELS

SHA = "a" * 64


def make_live(database: DatabaseUrls, manifest: str) -> None:
    engine = create_engine(database.owner, poolclass=NullPool)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO releases VALUES ('2027.01', 'live', CAST(:manifest AS jsonb), :sha,"
                " '{}', now(), now(), now())"
            ),
            {"manifest": manifest, "sha": SHA},
        )
        connection.execute(text("INSERT INTO live_release VALUES (true, '2027.01')"))


def manifest_of(model: str) -> str:
    return json.dumps({"search": {"model": model}})


@pytest.fixture
def running(database: DatabaseUrls) -> Iterator[Database]:
    running = Database(database.api.render_as_string(hide_password=False))
    yield running
    running.close()


def test_the_same_model_or_no_release_is_fine(database: DatabaseUrls, running: Database) -> None:
    check_embedding_model(running)
    make_live(database, manifest_of(EMBEDDING_MODEL))
    check_embedding_model(running)


def test_a_database_before_the_first_migration_is_fine(empty_database: DatabaseUrls) -> None:
    empty = Database(empty_database.owner.render_as_string(hide_password=False))

    assert empty.live_release_model() is None
    empty.close()


@pytest.mark.usefixtures("restore_logging")
@pytest.mark.parametrize("manifest", [manifest_of(QWEN3), "{}"], ids=["another", "none"])
def test_the_api_does_not_start(
    database: DatabaseUrls,
    running: Database,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    manifest: str,
) -> None:
    make_live(database, manifest)
    served: list[object] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **_: served.append(app))
    for name, value in INVENTED_MODELS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("EDGE_SIGNING_KEY", "0102" * 16)
    monkeypatch.setenv("DATABASE_URL", database.api.render_as_string(hide_password=False))

    with pytest.raises(WrongModelError):
        check_embedding_model(running)
    with pytest.raises(SystemExit) as stopped:
        main()

    assert stopped.value.code == 1
    assert served == []
    assert "release 2027.01 was made with" in capsys.readouterr().out
