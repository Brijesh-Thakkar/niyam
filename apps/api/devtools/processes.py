"""Starts and stops the programs that the demos and `make dev` need."""

import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from types import FrameType
from typing import IO

from sqlalchemy import URL

from http_client import get


def stop_cleanly_on_signals() -> None:
    """Make Ctrl-C and `kill` run the clean-up, and let nothing interrupt the clean-up itself."""
    signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

    def stop(_: int, __: FrameType | None) -> None:
        for number in signals:
            signal.signal(number, signal.SIG_IGN)
        raise SystemExit("\nStopping.")

    for number in signals:
        signal.signal(number, stop)


def free_port() -> int:
    """Return a port that nothing uses right now."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def port_is_free(port: int) -> bool:
    """Say whether a server could listen on this port."""
    with socket.socket() as probe:
        # Like most servers: a connection that closed a moment ago doesn't count.
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


@contextmanager
def running(
    name: str,
    command: Sequence[str],
    *,
    environment: Mapping[str, str],
    log: IO[str],
    is_up: Callable[[], bool],
    folder: Path | None = None,
) -> Iterator[subprocess.Popen[str]]:
    """Run a program until the end of the block, then stop it and everything it started."""
    process = subprocess.Popen(  # noqa: S603 - our own fixed commands
        command,
        env=environment,
        cwd=folder,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=log,
        text=True,
        # A group of its own, so that Ctrl-C reaches only us and we stop things in order.
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 30
        while not is_up():
            if process.poll() is not None:
                raise RuntimeError(f"{name} stopped with exit code {process.returncode}")
            if time.monotonic() > deadline:
                raise RuntimeError(f"{name} didn't start in time")
            time.sleep(0.05)
        yield process
    finally:
        _stop(process)


def _stop(process: subprocess.Popen[str]) -> None:
    process.terminate()
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=10)
    # Whatever is left of the group, such as a child that outlived its parent.
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def _answers(port: int, path: str) -> bool:
    try:
        get(port, path)
    except ConnectionRefusedError:
        return False
    return True


PACKAGES = Path(__file__).resolve().parents[3] / "packages"
DEMO_PATH = os.pathsep.join(str(PACKAGES / name / "devtools") for name in ("corpus", "retrieval"))
"""Where the invented rules and the fake model are. The Makefile has the same two."""
INVENTED_MODELS = {
    "WORKERS_AI_ACCOUNT_ID": "0123456789abcdef" * 2,
    "WORKERS_AI_TOKEN": "invented-" + "x" * 31,
}
"""Well formed, and good for nothing. Without a floor the API never uses them."""


@contextmanager
def running_api(
    database: URL,
    key: str,
    log: IO[str],
    more: Mapping[str, str] = INVENTED_MODELS,
    *,
    is_demo: bool = False,
) -> Iterator[int]:
    """Run the API on a free port, and yield the port.

    ``more`` has its Workers AI settings. The demo uses a fake model and invented rules instead.
    """
    port = free_port()
    environment = {
        "EDGE_SIGNING_KEY": key,
        "DATABASE_URL": database.render_as_string(hide_password=False),
        "PORT": str(port),
        **more,
    }
    program = [str(Path(__file__).parent / "demo_api.py")] if is_demo else ["-m", "niyam_api"]
    if is_demo:
        environment["PYTHONPATH"] = DEMO_PATH
    command = [sys.executable, *program]
    with running(
        "the API",
        command,
        environment=environment,
        log=log,
        is_up=lambda: _answers(port, "/healthz"),
    ):
        yield port
