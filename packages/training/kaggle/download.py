"""Download the base model at its pinned revision, and check it. Runs on Kaggle only."""

import json
import sys
import time
from pathlib import Path

from huggingface_hub import snapshot_download

from niyam_training.base_model import MODEL, OTHER_FILES, REVISION, WEIGHTS_SHA256, check_files


def main(folder: Path, result: Path) -> None:
    """Fetch only the files that are named, without a token."""
    start = time.monotonic()
    snapshot_download(
        MODEL,
        revision=REVISION,
        allow_patterns=[*WEIGHTS_SHA256, *OTHER_FILES],
        local_dir=folder,
        token=False,
    )
    seconds = round(time.monotonic() - start, 1)
    hashes = check_files(folder)
    facts = {"model": MODEL, "revision": REVISION, "weights_sha256": hashes, "seconds": seconds}
    result.write_text(json.dumps(facts))
    print("Every weight file has the pinned SHA-256.")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
