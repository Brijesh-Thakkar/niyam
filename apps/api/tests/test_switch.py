"""Tests for `make switch`, with a local database in place of production (SEC-28, LAW-05)."""

import subprocess
import sys

import pytest

import switch as command
from fake_answering import NOW
from local_postgres import REPOSITORY, DatabaseUrls
from niyam_api.answer_store import AnswerStore, Switch
from niyam_api.database import Database
from niyam_api.private_hashes import PrivateHashes
from niyam_core.clock import FixedClock
from private_errors import SafeError

BOTH_ON = {Switch.MODEL_CALLS: True, Switch.RULE_TEXT: True}


def test_a_change_reaches_the_api_at_once(database: DatabaseUrls) -> None:
    api = Database(database.api.render_as_string(hide_password=False))
    store = AnswerStore(api, FixedClock(NOW), PrivateHashes([b"k" * 32]))
    assert command.change(database.owner, {}, FixedClock(NOW)) == BOTH_ON

    off = command.change(database.owner, {Switch.MODEL_CALLS: False}, FixedClock(NOW))
    assert off == {Switch.MODEL_CALLS: False, Switch.RULE_TEXT: True}
    assert not store.is_on(Switch.MODEL_CALLS)
    assert store.is_on(Switch.RULE_TEXT)

    assert command.change(database.owner, BOTH_ON, FixedClock(NOW)) == BOTH_ON
    assert store.is_on(Switch.MODEL_CALLS)
    api.close()


def test_a_database_without_switches_says_so(empty_database: DatabaseUrls) -> None:
    with pytest.raises(SafeError, match="migrations"):
        command.change(empty_database.owner, {}, FixedClock(NOW))


def test_only_on_and_off_are_taken() -> None:
    assert command.wanted({"MODEL_CALLS": "off", "RULE_TEXT": ""}) == {Switch.MODEL_CALLS: False}
    assert command.wanted({"RULE_TEXT": "on"}) == {Switch.RULE_TEXT: True}
    with pytest.raises(SafeError, match="MODEL_CALLS must be on or off"):
        command.wanted({"MODEL_CALLS": "false"})


def test_it_shows_both_and_never_the_address(
    database: DatabaseUrls, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(command, "require_terminal", lambda: None)
    monkeypatch.setattr(command, "ask_for_owner_address", lambda: database.owner)

    assert command.main({"RULE_TEXT": "off"}) == 0
    shown = capsys.readouterr().out
    assert "RULE_TEXT=off (changed now)" in shown
    assert "MODEL_CALLS=on:" in shown
    assert "takes no questions" in shown
    assert str(database.owner.database) not in shown

    command.main({})
    assert "Nothing was changed" in capsys.readouterr().out


def test_it_refuses_to_run_without_a_terminal() -> None:
    result = subprocess.run(  # noqa: S603 - our own command
        [sys.executable, str(REPOSITORY / "apps/api/devtools/switch.py")],
        check=False,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        text=True,
    )

    assert result.returncode == 1
    assert "in a real terminal" in result.stderr
