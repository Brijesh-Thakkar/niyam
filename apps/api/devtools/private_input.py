"""Asks for a secret in a real terminal, without showing what is typed (SEC-21)."""

import sys
import warnings
from getpass import GetPassWarning, getpass

from private_errors import SafeError


def require_terminal() -> None:
    """Refuse to run where someone else, a file or a log could be reading along."""
    if not (sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty()):
        raise SafeError("Run this yourself, in a real terminal.")


def ask_hidden(question: str) -> str:
    """Ask for one value. Fail if the terminal can't hide it."""
    with warnings.catch_warnings():
        # getpass only warns when it can't hide the input. That isn't enough here.
        warnings.simplefilter("error", GetPassWarning)
        return getpass(question).strip()
