"""Tests for settings: the API must refuse to start with a bad secret (SEC-22)."""

import traceback
from pathlib import Path

import pytest

from niyam_api.settings import EXAMPLE_SIGNING_KEY, Settings, SettingsError, load_settings

KEY = "0102" * 16
OTHER_KEY = "0304" * 16
ACCOUNT = "0123456789abcdef" * 2
TOKEN = "invented-" + "x" * 31
DATABASE = "postgresql://niyam_api:hunter2@localhost/niyam"

BAD_KEYS = {
    "too short": "0102" * 15 + "01",
    "one repeated byte": "ab" * 32,
    "example value": EXAMPLE_SIGNING_KEY,
    "example value in capitals": EXAMPLE_SIGNING_KEY.upper(),
    "not hex": "zz" * 32,
    "not ASCII": "é" * 64,
}


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start each test from a complete, valid environment."""
    for name in ("EDGE_SIGNING_KEY_PREVIOUS", "API_HOST", "PORT", "ANSWER_FLOOR_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WORKERS_AI_ACCOUNT_ID", ACCOUNT)
    monkeypatch.setenv("WORKERS_AI_TOKEN", TOKEN)
    monkeypatch.setenv("EDGE_SIGNING_KEY", KEY)
    monkeypatch.setenv("DATABASE_URL", DATABASE)


def test_valid_settings_load() -> None:
    settings = load_settings()

    assert settings.signing_keys == (bytes.fromhex(KEY),)
    assert settings.database_url.get_secret_value() == DATABASE
    assert (settings.api_host, settings.port) == ("127.0.0.1", 8000)


def test_both_keys_are_accepted_during_a_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EDGE_SIGNING_KEY_PREVIOUS", OTHER_KEY)

    assert load_settings().signing_keys == (bytes.fromhex(KEY), bytes.fromhex(OTHER_KEY))


def test_an_empty_previous_key_means_no_previous_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EDGE_SIGNING_KEY_PREVIOUS", "")

    assert len(load_settings().signing_keys) == 1


@pytest.mark.parametrize(
    "name", ["EDGE_SIGNING_KEY", "DATABASE_URL", "WORKERS_AI_ACCOUNT_ID", "WORKERS_AI_TOKEN"]
)
@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_a_missing_secret_is_refused(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)

    with pytest.raises(SettingsError, match=name):
        load_settings()


@pytest.mark.parametrize("name", ["EDGE_SIGNING_KEY", "EDGE_SIGNING_KEY_PREVIOUS"])
@pytest.mark.parametrize("value", BAD_KEYS.values(), ids=BAD_KEYS.keys())
def test_a_bad_key_is_refused_without_showing_it(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(SettingsError, match=name) as caught:
        load_settings()

    # The full traceback, including any earlier exception, is what a log would show.
    shown = "".join(traceback.format_exception(caught.value))
    assert value not in shown
    assert "hunter2" not in shown
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("WORKERS_AI_ACCOUNT_ID", "0" * 32),
        ("WORKERS_AI_ACCOUNT_ID", ACCOUNT[:-1]),
        ("WORKERS_AI_ACCOUNT_ID", f"{ACCOUNT}\n"),
        ("WORKERS_AI_ACCOUNT_ID", "../" + ACCOUNT[3:]),
        ("WORKERS_AI_ACCOUNT_ID", "your-account-id"),
        ("WORKERS_AI_TOKEN", "your-token"),
        ("WORKERS_AI_TOKEN", f"{TOKEN}\r\nX-Other: 1"),
        ("WORKERS_AI_TOKEN", f"Bearer {TOKEN}"),
        ("WORKERS_AI_TOKEN", "x" * 201),
    ],
)
def test_a_badly_formed_workers_ai_setting_is_refused_without_showing_it(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(SettingsError, match=name) as caught:
        load_settings()
    assert value not in str(caught.value)


def test_secrets_are_hidden_in_repr_and_dumps() -> None:
    settings = load_settings()

    for text in (
        repr(settings),
        str(settings),
        str(settings.model_dump()),
        settings.model_dump_json(),
    ):
        assert KEY not in text
        assert "hunter2" not in text
        assert ACCOUNT not in text
        assert TOKEN not in text


def test_the_example_file_holds_the_refused_key() -> None:
    example = (Path(__file__).parents[3] / ".env.example").read_text(encoding="utf-8")

    assert f"EDGE_SIGNING_KEY={EXAMPLE_SIGNING_KEY}\n" in example


def test_settings_are_read_only() -> None:
    with pytest.raises(ValueError, match="frozen"):
        load_settings().port = 1


def test_settings_take_no_unknown_fields() -> None:
    with pytest.raises(ValueError, match="extra"):
        Settings(surprise="value")  # type: ignore[call-arg]
