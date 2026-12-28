"""Embeds the pieces of the 8 Directions with both models: `make embed` (RET-03, COR-32).

Only the builder runs this, in their own terminal. It sends RBI's public text to Workers AI. The
vectors go to data/vectors/, by model and text hash, so a second run embeds only what is missing.

Each piece is embedded twice: with its header, for the real search, and without it, for the
baselines R1 to R3.
"""

import ssl
import sys
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from itertools import batched
from pathlib import Path

from certificates import trusted_certificates
from cloudflare_account import ask_account, open_connection
from niyam_api.workers_ai import FREE_NEURONS_A_DAY, CallsStoppedError, WorkersAi, worst_case
from niyam_core.embedding import MODELS
from niyam_corpus.originals import Originals
from niyam_corpus.pages import RELEASED
from niyam_corpus.release import ReleaseError, assemble
from niyam_retrieval.corpus import SearchError
from niyam_retrieval.index import Prepared, prepare
from niyam_retrieval.models import BATCH, embed, embedding_body
from niyam_retrieval.tokens import PIECE_LIMIT, at_most_tokens
from niyam_retrieval.vectors import VectorStore
from private_errors import PrivateErrors, SafeError
from private_input import require_terminal
from secrets_file import REPOSITORY

DATA = REPOSITORY / "data"

type Batches = Mapping[str, Sequence[tuple[str, ...]]]


def plan(prepared: Prepared, store: VectorStore) -> Batches:
    """Return the texts without a vector for each model, in the batches that will be sent."""
    texts = [text for piece in prepared.pieces for text in (piece.searched, piece.plain)]
    return {model: list(batched(store.missing(model, texts), BATCH)) for model in MODELS}


def estimate(batches: Batches) -> float:
    """Return the most neurons that these calls should use."""
    return sum(
        worst_case(model, embedding_body(model, batch, is_question=False))
        for model, several in batches.items()
        for batch in several
    )


def describe(prepared: Prepared, batches: Batches) -> str:
    """Say what will be sent, before anything is."""
    longest = max(at_most_tokens(piece.searched) for piece in prepared.pieces)
    lines = [
        f"{len(prepared.pieces):,} pieces of {len(RELEASED)} Directions. The longest has at most"
        f" {longest} tokens by our count, and must stay under {PIECE_LIMIT}.",
        "Each is embedded with and without its header. Equal texts are embedded once.",
    ]
    for model, several in batches.items():
        texts = sum(map(len, several))
        needed = estimate({model: several})
        lines.append(f"  {model}: {texts:,} new texts, about {needed:,.0f} neurons at most")
    lines.append(
        f"Together about {estimate(batches):,.0f} neurons at most. {FREE_NEURONS_A_DAY:,} a day are"
        " free, for the whole account."
    )
    return "\n".join(lines)


def embed_all(service: WorkersAi, batches: Batches, store: VectorStore) -> None:
    """Embed every batch, and keep each one at once."""
    for model, several in batches.items():
        for number, batch in enumerate(several, 1):
            for text, vector in zip(batch, embed(service, model, batch), strict=True):
                store.write(model, text, vector)
            print(f"\r  {model}: {number} of {len(several)} calls", end="", flush=True)
        if several:
            print()


def main(data: Path = DATA, ask: Callable[[str], str] = input) -> int:
    """Run in a terminal, or refuse."""
    with PrivateErrors(lambda: "What was embedded is kept. Run make embed again to continue."):
        require_terminal()
        store = VectorStore(data / "vectors")
        try:
            prepared = prepare(assemble(Originals(data / "originals"), RELEASED))
        except ReleaseError as error:
            raise SafeError(str(error)) from None
        batches = plan(prepared, store)
        print(describe(prepared, batches))
        if not any(batches.values()):
            print("Nothing is new, so nothing was sent.")
            return 0
        if ask("Type yes to send these texts, or anything else to stop: ").strip() != "yes":
            print("Nothing was sent.")
            return 1
        context = ssl.create_default_context(cafile=trusted_certificates())
        account, token = ask_account()
        limit = estimate(batches) + 1
        service = WorkersAi(account, token, partial(open_connection, context), limit)
        try:
            embed_all(service, batches, store)
        except (CallsStoppedError, SearchError) as error:
            raise SafeError(str(error)) from None
    print(f"Every piece has its vectors. About {service.neurons:,.0f} neurons at most.")
    print("Next: make eval-search")
    return 0


if __name__ == "__main__":
    sys.exit(main())
