"""The one file that holds production secrets on the builder's own computer (SEC-21).

Its path comes from NIYAM_SECRETS_FILE. It must be outside this repository, and only its owner
may read it. No message here contains a value from the file.
"""

import os
import stat
from collections.abc import Mapping
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[3]
VARIABLE = "NIYAM_SECRETS_FILE"


class SecretsFileError(Exception):
    """The file can't be used. The message says why, and holds no secret."""


class MissingValueError(SecretsFileError):
    """The file is fine, but it doesn't have this value."""


def secrets_path() -> Path:
    """Return the path in NIYAM_SECRETS_FILE, if it is a safe place."""
    given = os.environ.get(VARIABLE)
    if not given:
        raise SecretsFileError(f"Set {VARIABLE} to the path of a file outside this repository.")
    path = Path(given)
    if not path.is_absolute():
        raise SecretsFileError(f"{VARIABLE} must be a full path, starting with a slash.")
    # Follow links first, so that a link can't lead back into the repository.
    if path.resolve().is_relative_to(REPOSITORY):
        raise SecretsFileError(f"{VARIABLE} must be outside this repository.")
    return path


def check_can_create(path: Path) -> None:
    """Find out early whether ``create`` would work, before anything else has changed."""
    if os.path.lexists(path):
        raise SecretsFileError(f"The file in {VARIABLE} already exists. It is never overwritten.")
    if not path.parent.is_dir():
        raise SecretsFileError(f"The folder of the file in {VARIABLE} doesn't exist.")
    if not os.access(path.parent, os.W_OK | os.X_OK):
        raise SecretsFileError(f"You can't write to the folder of the file in {VARIABLE}.")


def create(path: Path, values: Mapping[str, str]) -> None:
    """Write a new file that only its owner can read. Never overwrite one."""
    check_can_create(path)
    # O_EXCL also refuses a file or link that appeared since the check.
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise SecretsFileError(
            f"The file in {VARIABLE} already exists. It is never overwritten."
        ) from None
    try:
        with os.fdopen(descriptor, "w") as file:
            os.fchmod(descriptor, 0o600)  # whatever the umask is
            file.writelines(f"{name}={value}\n" for name, value in values.items())
            file.flush()
            os.fsync(descriptor)
    except OSError:
        path.unlink()  # half a file is worse than none, and it would block the next try
        raise SecretsFileError(f"The file in {VARIABLE} couldn't be written.") from None


def read(path: Path, name: str) -> str:
    """Return one value. Refuse a file that other people on this computer can read."""
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        raise SecretsFileError(f"The file in {VARIABLE} can't be opened.") from None
    with os.fdopen(descriptor) as file:
        found = os.fstat(descriptor)
        if not stat.S_ISREG(found.st_mode):
            raise SecretsFileError(f"{VARIABLE} must be the path of a file.")
        if stat.S_IMODE(found.st_mode) & 0o077:
            raise SecretsFileError(f"Other people can read the file in {VARIABLE}. Use mode 600.")
        for line in file:
            key, separator, value = line.strip().partition("=")
            if separator and key == name and value:
                return value
    raise MissingValueError(f"The file in {VARIABLE} has no {name}.")
