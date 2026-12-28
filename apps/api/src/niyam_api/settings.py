"""Settings from environment variables. The API refuses to start if a secret is bad (SEC-22)."""

import re
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from niyam_api.signing import MIN_KEY_BYTES

# The placeholder in .env.example. A test keeps the two the same.
EXAMPLE_SIGNING_KEY = "deadbeef" * 8


class SettingsError(Exception):
    """The settings are not usable. The message never contains a value."""


def _strong_key(secret: SecretStr) -> SecretStr:
    try:
        key = bytes.fromhex(secret.get_secret_value())
    except ValueError:
        raise ValueError("must be hex") from None
    if len(key) < MIN_KEY_BYTES:
        raise ValueError(f"must be at least {MIN_KEY_BYTES} bytes")
    if len(set(key)) == 1:
        raise ValueError("must not be one repeated byte")
    if key == bytes.fromhex(EXAMPLE_SIGNING_KEY):
        raise ValueError("must not be the value in .env.example")
    return secret


def _account_id(secret: SecretStr) -> SecretStr:
    if not re.fullmatch(r"[0-9a-f]{32}", secret.get_secret_value()):
        raise ValueError("must be 32 characters of lowercase hex")
    if len(set(secret.get_secret_value())) == 1:
        raise ValueError("must not be one repeated character")
    return secret


def _token(secret: SecretStr) -> SecretStr:
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", secret.get_secret_value()):
        raise ValueError("must be a Cloudflare API token")
    return secret


SigningKey = Annotated[SecretStr, AfterValidator(_strong_key)]


class Settings(BaseSettings):
    """What the API needs to run."""

    model_config = SettingsConfigDict(
        env_ignore_empty=True,  # an empty secret counts as missing
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )

    edge_signing_key: SigningKey
    edge_signing_key_previous: SigningKey | None = None
    database_url: SecretStr
    workers_ai_account_id: Annotated[SecretStr, AfterValidator(_account_id)]
    workers_ai_token: Annotated[SecretStr, AfterValidator(_token)]
    answer_floor_file: Path | None = None
    """The image has one. Without it no question is taken, and the rest works (ADR 0006)."""
    api_host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)

    @property
    def signing_keys(self) -> tuple[bytes, ...]:
        """The keys to accept: the current one, then the previous one during a rotation."""
        keys = (self.edge_signing_key, self.edge_signing_key_previous)
        return tuple(bytes.fromhex(key.get_secret_value()) for key in keys if key is not None)


def load_settings() -> Settings:
    """Read the settings, or raise ``SettingsError`` naming what is wrong but never its value."""
    try:
        return Settings()  # type: ignore[call-arg]  # values come from the environment
    except ValidationError as error:
        problems = [
            f"{'.'.join(str(part) for part in item['loc']).upper()}: {item['msg']}"
            for item in error.errors(include_input=False, include_context=False, include_url=False)
        ]
    # Outside the except block, so the original error, which holds the values, isn't attached.
    raise SettingsError("Refusing to start. " + "; ".join(problems))
