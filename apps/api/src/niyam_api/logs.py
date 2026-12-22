"""Structured logs: one JSON object per line (OPS-02).

A line can only hold what the code puts in ``fields``, plus the type and place of an error. The
text of an error is left out, because libraries put addresses, queries and values in it.
"""

import logging
import traceback
from datetime import UTC, datetime
from json import dumps
from typing import TextIO

from uvicorn.config import LOGGING_CONFIG

REQUESTS = logging.getLogger("niyam.requests")


class JsonFormatter(logging.Formatter):
    """Turns a log record into one line of JSON."""

    def format(self, record: logging.LogRecord) -> str:
        """Return the line."""
        line: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "event": record.getMessage(),
        }
        line |= getattr(record, "fields", {})
        if record.exc_info and record.exc_info[1]:
            line |= describe_error(record.exc_info[1])
        return dumps(line)


def describe_error(error: BaseException) -> dict[str, object]:
    """Say what kind of error it was and where it came from, without its text."""
    frames = traceback.extract_tb(error.__traceback__)[-5:]
    cause = error.__cause__
    return {
        "error": type(error).__name__,
        "error_cause": type(cause).__name__ if cause else None,
        "error_at": [f"{frame.filename}:{frame.lineno} {frame.name}" for frame in frames],
    }


def configure_logging(stream: TextIO) -> None:
    """Send every log to ``stream`` as JSON, including the server's own."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for name in LOGGING_CONFIG["loggers"]:
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    # It writes full paths, query strings and addresses. Our own request line replaces it.
    logging.getLogger("uvicorn.access").disabled = True
