"""Where `make ask` and `make eval-answers` find the fixed floor."""

from pathlib import Path

from niyam_api import floor
from niyam_api.floor import Floor, FloorError
from private_errors import SafeError
from secrets_file import REPOSITORY

FLOOR_FILE = REPOSITORY / "config" / "answers-v0.1.json"


def read_floor(file: Path) -> Floor | None:
    """Return the fixed floor, or None if `make eval-answers SPLIT=development` hasn't run."""
    try:
        return floor.read_floor(file)
    except FloorError as error:
        raise SafeError(str(error)) from None
