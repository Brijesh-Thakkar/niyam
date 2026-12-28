"""Tests for render.yaml: what runs on Render, and that no secret is in the file (SEC-21)."""

from pathlib import Path

import yaml

REPOSITORY = Path(__file__).resolve().parents[3]
TEXT = (REPOSITORY / "render.yaml").read_text()
BLUEPRINT = yaml.safe_load(TEXT)


def test_there_is_one_free_service_and_nothing_else() -> None:
    assert list(BLUEPRINT) == ["services"]
    (service,) = BLUEPRINT["services"]
    del service["envVars"]
    assert service == {
        "type": "web",
        "name": "niyam-rules-api",
        "runtime": "docker",
        "plan": "free",
        "region": "singapore",
        "branch": "main",
        "dockerfilePath": "./apps/api/Dockerfile",
        "dockerContext": ".",
        "healthCheckPath": "/healthz",
        "autoDeployTrigger": "checksPass",
    }


def test_secrets_are_named_but_have_no_value() -> None:
    (service,) = yaml.safe_load(TEXT)["services"]

    assert service["envVars"] == [
        {"key": "API_HOST", "value": "0.0.0.0"},  # noqa: S104 - inside the container
        {"key": "DATABASE_URL", "sync": False},
        {"key": "EDGE_SIGNING_KEY", "sync": False},
        {"key": "WORKERS_AI_ACCOUNT_ID", "sync": False},
        {"key": "WORKERS_AI_TOKEN", "sync": False},
    ]
    assert "MIGRATION_DATABASE_URL" not in TEXT
    assert "postgres" not in TEXT


def test_the_dockerfile_is_where_render_looks() -> None:
    assert (REPOSITORY / BLUEPRINT["services"][0]["dockerfilePath"]).is_file()
