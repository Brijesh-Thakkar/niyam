"""Tests for the workflow that opens RBI's pages from GitHub: by hand only, and with no secret."""

from pathlib import Path

import yaml

FILE = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "rbi-access.yml"


def test_it_only_runs_by_hand_and_holds_no_secret() -> None:
    text = FILE.read_text()
    workflow = yaml.safe_load(text)

    # YAML 1.1 reads the word "on" as true.
    assert workflow[True] == {"workflow_dispatch": None}
    assert workflow["permissions"] == {}
    (job,) = workflow["jobs"].values()
    assert job["permissions"] == {"contents": "read"}
    assert job["timeout-minutes"] == 10
    assert "secrets." not in text
    assert "github.token" not in text
