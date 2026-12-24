"""One spelling for each JSON value, so that equal content always has the same hash."""

import hashlib
import json


def canonical_json(value: object) -> str:
    """Write JSON with sorted keys, no spaces and no escapes. Refuse NaN and infinity."""
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def sha256_of(value: object) -> str:
    """Return the SHA-256 of the canonical JSON of a value."""
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()
