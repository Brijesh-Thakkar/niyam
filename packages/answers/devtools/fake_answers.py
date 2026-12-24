"""Stands in for the search and the two language models in tests. Every rule is invented."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from niyam_answers.chat import CHECKER_MODEL, WRITER_MODEL
from niyam_core.entities import Entity, entity_name
from niyam_retrieval.corpus import Corpus, SearchError, in_force
from niyam_retrieval.search import Change, Evidence, Result, Why
from verifier_set import ENTITIES, invented_corpus

_AS = {
    ENTITIES["town"]: entity_name(Entity.COMMERCIAL_BANK),
    ENTITIES["school"]: entity_name(Entity.URBAN_COOPERATIVE_BANK),
}


def library_corpus() -> Corpus:
    """The invented libraries, under names that a person can choose."""
    corpus = invented_corpus()
    parts = {sha: replace(one, entity=_AS[one.entity]) for sha, one in corpus.parts.items()}
    return replace(corpus, parts=parts)


@dataclass(frozen=True)
class FakeReply:
    """What a call gave."""

    result: object
    problem: str = ""
    tokens_in: int | None = 100
    tokens_out: int | None = 20
    neurons: float = 1.5


class FakeChat:
    """Gives the writer's replies in order. The checker supports everything, unless told else."""

    def __init__(self, *drafts: object, verdicts: Sequence[object] = ()) -> None:
        """An exception among the replies means that the call fails."""
        self._drafts = list(drafts)
        self._verdicts = list(verdicts)
        self.asked: list[tuple[str, Mapping[str, Any]]] = []

    def run(self, model: str, body: Mapping[str, object], max_tokens_out: int = 0) -> FakeReply:
        """Answer one call."""
        self.asked.append((model, body))
        if model == WRITER_MODEL:
            content = self._drafts.pop(0)
        else:
            assert model == CHECKER_MODEL  # noqa: S101
            content = self._verdicts.pop(0) if self._verdicts else self._support_all(body)
        if isinstance(content, Exception):
            return FakeReply(None, str(content))
        if not isinstance(content, str):
            content = json.dumps(content)
        return FakeReply({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]})

    def models(self) -> list[str]:
        """Which models were asked, in order."""
        return ["writer" if model == WRITER_MODEL else "checker" for model, _ in self.asked]

    def data(self, call: int) -> dict[str, Any]:
        """Return the data that a call sent."""
        content = self.asked[call][1]["messages"][-1]["content"]
        found: dict[str, Any] = json.loads(content[content.index("{") :])
        return found

    @staticmethod
    def _support_all(body: Mapping[str, Any]) -> object:
        sent = json.loads(body["messages"][-1]["content"])
        return {
            "verdicts": [{"id": one["id"], "verdict": "supported"} for one in sent["statements"]]
        }


class FakeFinder:
    """Gives the paragraphs that a test names, whether they are in force or not."""

    def __init__(self, *names: str, score: float | None = 0.9, problem: str = "") -> None:
        """``names`` are like "town-2025/3", or "school-2025/3" for a search that is broken."""
        self.corpus = library_corpus()
        self._names = names
        self._score = score
        self._problem = problem

    def find(self, question: str, entity: str, day: date) -> Result:
        """Return the evidence."""
        assert question  # noqa: S101
        if self._problem:
            raise SearchError(self._problem)
        scope = in_force(self.corpus, entity, day)
        known = {one.paragraph_id: one for one in self.corpus.parts.values()}
        known.update(scope.parts)
        evidence = tuple(
            Evidence(name, known[name].version, known[name].text, (name,), Why.FOUND)
            for name in self._names
        )
        changes = tuple(Change(name, on) for name, on in scope.changes.items())
        return Result(evidence, changes, (), (), self._score)


def draft(
    *claims: tuple[str, list[tuple[str, str]]],
    conditions: Sequence[str] = (),
    missing: str | None = None,
    essential: bool = True,
) -> dict[str, Any]:
    """Write an answer in the writer's format."""
    quotes = [quote for _, some in claims for quote in some]
    made, at = [], 0
    for text, some in claims:
        places = list(range(at, at + len(some)))
        made.append({"text": text, "quote_indexes": places, "essential": essential})
        at += len(some)
    return {
        "quotes": [{"paragraph_id": name, "text": words} for name, words in quotes],
        "claims": made,
        "conditions": list(conditions),
        "missing": missing,
    }
