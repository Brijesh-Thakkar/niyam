"""Tests for the start command."""

import json
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI

from niyam_api.__main__ import main
from niyam_api.settings import EXAMPLE_SIGNING_KEY
from processes import INVENTED_MODELS

pytestmark = pytest.mark.usefixtures("restore_logging")

KEY = "0102" * 16
DATABASE = "postgresql://niyam_api:hunter2@localhost/niyam"


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """What the server was started with. It doesn't really start."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        uvicorn, "run", lambda app, **options: calls.append({"app": app, **options})
    )
    for name in ("EDGE_SIGNING_KEY_PREVIOUS", "API_HOST", "PORT", "ANSWER_FLOOR_FILE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in INVENTED_MODELS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("EDGE_SIGNING_KEY", KEY)
    monkeypatch.setenv("DATABASE_URL", DATABASE)
    return calls


def test_it_serves_on_this_machine_only_by_default(served: list[dict[str, Any]]) -> None:
    main()

    (options,) = served
    assert isinstance(options["app"], FastAPI)
    assert (options["host"], options["port"]) == ("127.0.0.1", 8000)
    assert options["access_log"] is False
    assert options["proxy_headers"] is False


def test_a_floor_that_cannot_be_read_stops_the_start(
    served: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    file = tmp_path / "answers.json"
    monkeypatch.setenv("ANSWER_FLOOR_FILE", str(file))
    main()
    assert len(served) == 1
    assert "no floor, so no question is taken" in capsys.readouterr().out

    file.write_text("{}")
    with pytest.raises(SystemExit):
        main()
    assert len(served) == 1
    assert "answers.json can't be read" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EDGE_SIGNING_KEY", ""),
        ("EDGE_SIGNING_KEY", "0102"),
        ("EDGE_SIGNING_KEY", "ab" * 32),
        ("EDGE_SIGNING_KEY", EXAMPLE_SIGNING_KEY),
        ("EDGE_SIGNING_KEY_PREVIOUS", "ab" * 32),
        ("WORKERS_AI_ACCOUNT_ID", ""),
        ("WORKERS_AI_TOKEN", ""),
        ("DATABASE_URL", ""),
        ("DATABASE_URL", "mysql://niyam_api:hunter2@localhost/niyam"),
    ],
    ids=[
        "missing",
        "short",
        "repeated",
        "example",
        "bad previous",
        "no account",
        "no token",
        "no database",
        "not postgres",
    ],
)
def test_it_does_not_start_with_a_bad_secret(
    served: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
    value: str,
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(SystemExit) as stopped:
        main()

    assert stopped.value.code == 1
    assert served == []
    output = capsys.readouterr().out
    assert json.loads(output)["level"] == "critical"
    assert "hunter2" not in output
    assert not value or value not in output
