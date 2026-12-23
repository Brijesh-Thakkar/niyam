"""The one base model of this test, pinned by revision and by the hash of each weight file.

The hashes come from Hugging Face's list of files at this revision, read on 23 December 2026.
"""

import hashlib
from pathlib import Path

MODEL = "Qwen/Qwen3-4B"
REVISION = "1cfa9a7208912126459214e8b04321603b3df60c"

WEIGHTS_SHA256 = {
    "model-00001-of-00003.safetensors": (
        "328a91d3122359d5547f9d79521205bc0a46e1f79a792dfe650e99fc2d651223"
    ),
    "model-00002-of-00003.safetensors": (
        "6cd087b316306a68c562436b5492edbcf6e16c6dba3a1308279caa5a58e21ca5"
    ),
    "model-00003-of-00003.safetensors": (
        "e4bf436957184f4eeb86a80e9db394503f1f56446b2e6b7edeac5b81470f4ca1"
    ),
}
# The weights can't be loaded without the first three. None of these files is code.
OTHER_FILES = (
    "config.json",
    "generation_config.json",
    "model.safetensors.index.json",
    "merges.txt",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
)


class WrongFileError(Exception):
    """A file isn't the one that was pinned, or shouldn't be there."""


def check_files(folder: Path) -> dict[str, str]:
    """Return the hash of each weight file. Stop if anything differs from the pins (SEC-24)."""
    expected = {*WEIGHTS_SHA256, *OTHER_FILES}
    found = {path.name for path in folder.iterdir() if path.is_file()}
    if found != expected:
        raise WrongFileError(f"Missing or unexpected files: {sorted(found ^ expected)}")
    hashes = {}
    for name, pinned in WEIGHTS_SHA256.items():
        with (folder / name).open("rb") as file:
            hashes[name] = hashlib.file_digest(file, "sha256").hexdigest()
        if hashes[name] != pinned:
            raise WrongFileError(f"{name} has the hash {hashes[name]}, not {pinned}")
    return hashes
