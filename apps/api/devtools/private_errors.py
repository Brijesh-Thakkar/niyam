"""Ends a command that handles secrets without showing the text of an error.

Libraries put addresses, statements and values in their errors, and Python prints them.
"""

import sys
import traceback
from collections.abc import Callable
from types import TracebackType

from secrets_file import SecretsFileError


class SafeError(Exception):
    """A problem whose message was written here and holds no secret, so it can be shown."""


class PrivateErrors:
    """Wraps a whole command. Any error becomes exit code 1 and a message without values."""

    def __init__(self, state: Callable[[], str] = lambda: "") -> None:
        """``state`` says what the failure left behind, and what to do about it."""
        self._state = state

    def __enter__(self) -> None:
        """Do nothing."""

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Replace the error, if there is one."""
        if error is None or isinstance(error, SystemExit):
            return
        if isinstance(error, SafeError | SecretsFileError):
            reason = str(error)
        elif isinstance(error, KeyboardInterrupt):
            reason = "You stopped it."
        else:
            place = traceback.extract_tb(trace)[-1]
            cause = f" from {type(error.__cause__).__name__}" if error.__cause__ else ""
            reason = f"{type(error).__name__}{cause} in {place.name}, line {place.lineno}."
            reason += " Its text isn't shown, because it could hold a secret."
        print(f"\nFAILED: {reason}", file=sys.stderr)
        if state := self._state():
            print(state, file=sys.stderr)
        raise SystemExit(1) from None
