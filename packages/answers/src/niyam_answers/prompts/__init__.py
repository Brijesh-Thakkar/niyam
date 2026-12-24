"""The prompts, as versioned files. Every result keeps the hash of the ones that it used (PRD 7.5).

To change a prompt, add a file with the next number. A test fixes the hash of each file.
"""

from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files


@dataclass(frozen=True)
class Prompt:
    """The text of one file."""

    name: str
    text: str

    @property
    def sha256(self) -> str:
        """The hash of the text."""
        return sha256(self.text.encode()).hexdigest()


def _read(name: str) -> Prompt:
    return Prompt(name, files(__name__).joinpath(f"{name}.md").read_text(encoding="utf-8"))


WRITER = _read("writer-v1")
WRITER_RETRY = _read("writer-retry-v1")
CHECKER = _read("checker-v1")
PROMPTS = (WRITER, WRITER_RETRY, CHECKER)
