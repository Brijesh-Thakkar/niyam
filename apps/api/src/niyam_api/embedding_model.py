"""Refuses to work with a release that was made with another embedding model (RET-04)."""

from niyam_api.database import Database
from niyam_core.embedding import EMBEDDING_MODEL


class WrongModelError(Exception):
    """The live release and this program don't use the same embedding model."""


def check_embedding_model(database: Database) -> None:
    """Compare the live release with this program. No live release is fine."""
    live = database.live_release_model()
    if live and live[1] != EMBEDDING_MODEL:
        release, model = live
        raise WrongModelError(
            f"release {release} was made with {model or 'no embedding model'},"
            f" and this program uses {EMBEDDING_MODEL}"
        )
