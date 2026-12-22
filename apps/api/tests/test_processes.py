"""Tests for the helpers that start and stop programs."""

import os
import sys
import time
from pathlib import Path

import pytest

from processes import running

# Starts a child that ignores a polite request to stop, notes its ID, and then waits.
PARENT = """
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c",
    "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"])
open(sys.argv[1], "w").write(str(child.pid))
time.sleep(60)
"""


def _is_running(process: int) -> bool:
    try:
        # An orphan that has ended can stay in the list as a zombie, which runs nothing.
        state = Path(f"/proc/{process}/stat").read_text().rpartition(")")[2].split()[0]
    except FileNotFoundError:
        return False
    return state != "Z"


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="reads the process list from /proc")
def test_stops_the_program_and_its_children_even_after_a_failure(tmp_path: Path) -> None:
    note, log = tmp_path / "child", tmp_path / "log"

    def has_started() -> bool:
        return note.exists() and note.read_text() != ""

    command = [sys.executable, "-c", PARENT, str(note)]
    with log.open("w") as output:
        block = running(
            "the parent", command, environment=os.environ, log=output, is_up=has_started
        )
        block.__enter__()
        child = int(note.read_text())
        assert _is_running(child)
        failure = ValueError("a check failed")
        assert not block.__exit__(ValueError, failure, None)

    deadline = time.monotonic() + 5
    while _is_running(child) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not _is_running(child)


def test_reports_a_program_that_stops_at_once(tmp_path: Path) -> None:
    command = [sys.executable, "-c", "raise SystemExit(3)"]
    with (tmp_path / "log").open("w") as log:
        block = running("the program", command, environment={}, log=log, is_up=lambda: False)
        with pytest.raises(RuntimeError, match="the program stopped with exit code 3"):
            block.__enter__()
