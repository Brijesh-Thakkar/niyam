"""The embedding models and the reranker on Workers AI.

Request formats: the schemas on https://developers.cloudflare.com/workers-ai/models/, read on
24 December 2026. If a call fails or its answer looks wrong, search stops with an error.
"""

import math
from collections.abc import Mapping, Sequence
from typing import Protocol

from niyam_core.embedding import MODELS, QWEN3
from niyam_corpus.pieces import PieceError, pack_vector
from niyam_retrieval.corpus import SearchError

RERANKER = "@cf/baai/bge-reranker-base"
BATCH = 32
"""The most texts that qwen3-embedding-0.6b takes in one call."""


class Reply(Protocol):
    """What one call gave."""

    @property
    def problem(self) -> str:
        """Empty if the call worked."""

    @property
    def result(self) -> object:
        """The model's output."""


class Service(Protocol):
    """Something that calls Workers AI."""

    def run(self, model: str, body: Mapping[str, object]) -> Reply:
        """Call a model once."""


def embedding_body(model: str, texts: Sequence[str], *, is_question: bool) -> dict[str, object]:
    """Write the request. qwen3 treats questions and documents differently."""
    if model not in MODELS:
        raise SearchError(f"{model} isn't one of the embedding models")
    if model == QWEN3:
        return {"queries" if is_question else "documents": list(texts)}
    return {"text": list(texts)}


def rerank_body(question: str, texts: Sequence[str]) -> dict[str, object]:
    """Write the request. ``top_k`` asks for the score of every text."""
    return {
        "query": question,
        "contexts": [{"text": one} for one in texts],
        "top_k": len(texts),
    }


def embed(
    service: Service, model: str, texts: Sequence[str], *, is_question: bool = False
) -> list[bytes]:
    """Return a vector for each text, in the same order."""
    reply = service.run(model, embedding_body(model, texts, is_question=is_question))
    if reply.problem:
        raise SearchError(f"{model} didn't work: {reply.problem}")
    found = reply.result.get("data") if isinstance(reply.result, dict) else None
    if not isinstance(found, list) or len(found) != len(texts):
        raise SearchError(f"{model} gave the wrong number of vectors")
    try:
        vectors = [pack_vector(numbers) for numbers in found if _is_vector(numbers)]
    except PieceError as error:
        raise SearchError(f"{model}: {error}") from None
    if len(vectors) != len(texts):
        raise SearchError(f"{model} gave something that isn't a vector")
    return vectors


def rerank(service: Service, question: str, texts: Sequence[str]) -> list[float]:
    """Return a score for each text, in the same order."""
    if not texts:
        return []
    reply = service.run(RERANKER, rerank_body(question, texts))
    if reply.problem:
        raise SearchError(f"{RERANKER} didn't work: {reply.problem}")
    found = reply.result.get("response") if isinstance(reply.result, dict) else None
    scores: dict[int, float] = {}
    for item in found if isinstance(found, list) else []:
        match item:
            case {"id": int(place), "score": float() | int() as score} if math.isfinite(score):
                scores[place] = float(score)
    if set(scores) != set(range(len(texts))):
        raise SearchError(f"{RERANKER} didn't give a score for each text")
    return [scores[place] for place in range(len(texts))]


def _is_vector(numbers: object) -> bool:
    return (
        isinstance(numbers, list)
        and all(type(number) in (int, float) and math.isfinite(number) for number in numbers)
        and any(numbers)
    )
