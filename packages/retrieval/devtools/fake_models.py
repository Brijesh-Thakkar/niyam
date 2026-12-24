"""Stands in for Workers AI in tests: texts with the same words are near each other."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from niyam_corpus.pieces import DIMENSIONS
from niyam_retrieval.models import BATCH, RERANKER
from niyam_retrieval.ranking import words


@dataclass(frozen=True)
class FakeReply:
    """What a call gave."""

    result: object
    problem: str = ""


def fake_vector(text: str) -> list[float]:
    """Give each word its own direction."""
    numbers = [0.0] * DIMENSIONS
    for word in words(text) or [""]:
        numbers[int(sha256(word.encode()).hexdigest(), 16) % DIMENSIONS] += 1
    length = math.hypot(*numbers)
    return [number / length for number in numbers]


def fake_result(model: str, body: Mapping[str, object]) -> dict[str, object]:
    """Answer as Cloudflare documents it."""
    if model == RERANKER:
        asked = set(words(str(body["query"])))
        found = [set(words(context["text"])) for context in _list(body["contexts"])]
        scores = [len(asked & one) / (1 + len(one)) for one in found]
        order = sorted(range(len(scores)), key=lambda at: -scores[at])
        return {"response": [{"id": at, "score": scores[at]} for at in order]}
    texts = _list(body.get("text") or body.get("queries") or body.get("documents"))
    if len(texts) > BATCH:
        raise ValueError("too many texts in one call")
    return {"shape": [len(texts), DIMENSIONS], "data": [fake_vector(one) for one in texts]}


def _list(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise TypeError("not a list")
    return value


class FakeModels:
    """Remembers what it was asked. ``broken`` names a model that fails."""

    def __init__(self, broken: str = "") -> None:
        """Every model works, unless one is named."""
        self.broken = broken
        self.asked: list[tuple[str, Mapping[str, object]]] = []

    def run(self, model: str, body: Mapping[str, object]) -> FakeReply:
        """Answer one call."""
        self.asked.append((model, body))
        if model == self.broken:
            return FakeReply(None, "refused")
        return FakeReply(fake_result(model, body))
