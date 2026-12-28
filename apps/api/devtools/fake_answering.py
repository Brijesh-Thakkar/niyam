"""Invented rules, questions and language models, for the tests of the two answer commands."""

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from fake_index import fill
from invented_page import direction, p
from niyam_answers.chat import WRITER_MODEL
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_core.entities import Entity
from niyam_corpus.originals import Originals
from niyam_corpus.pages import PAGES, RELEASED
from niyam_corpus.release import assemble
from niyam_evals.facts import Fact, Kind
from niyam_evals.questions import Family, Gold, Question, Reason
from niyam_retrieval.index import Prepared, prepare
from niyam_retrieval.vectors import VectorStore

ACCOUNT = "0123456789abcdef" * 2
TOKEN = "fake-token-" + "x" * 29
NOW = datetime(2027, 1, 5, tzinfo=UTC)
STARTS = "1. These Directions shall come into force with immediate effect."
FEE = "2. The fee for a late book is {} coins."
ASKED = "What is the fee for a late book?"


def fill_data(folder: Path, rules: Sequence[str] = (STARTS, FEE)) -> Prepared:
    """Keep an invented page for each Direction, and its vectors. ``{}`` becomes its initials."""
    store = Originals(folder / "originals")
    for name in RELEASED:
        kept = PAGES[name]
        body = p(*(rule.format(name[:2]) for rule in rules))
        store.add_by_hand(kept, direction(kept.entity, kept.topic, name[-4:], body), NOW)
    prepared = prepare(assemble(store, RELEASED))
    fill(prepared, EMBEDDING_MODEL, VectorStore(folder / "vectors"))
    return prepared


def question(name: str, entity: Entity, gold: str | None, text: str = ASKED) -> Question:
    """Ask about the fee. Without a gold paragraph, the right thing is to refuse."""
    kept = gold and Gold(
        paragraph_id=gold,
        version=1,
        text_sha256=sha256(FEE.format(gold[:2]).encode()).hexdigest(),
        quote_sha256="0" * 64,
    )
    return Question(
        question_id=name,
        family=Family.SINGLE if gold else Family.REFUSE,
        reason=None if gold else Reason.LEGAL_ADVICE,
        entity_type=entity,
        as_of=NOW.date(),
        question=text,
        expected="answer" if gold else "refuse",
        gold=(kept,) if kept else (),
        required_facts=(Fact(kind=Kind.PHRASE, accepted=("coins",)),) if gold else (),
        written_by="test",
        checked_by="test",
    )


def quoting_chat(model: str, body: Mapping[str, Any]) -> str:
    """Quote the first paragraph with a fee, and support every claim.

    It refuses a question that asks for advice, and invents a fee if it is told to.
    """
    sent = json.loads(body["messages"][1]["content"])
    if model != WRITER_MODEL:
        found = [{"id": one["id"], "verdict": "supported"} for one in sent["statements"]]
        return json.dumps({"verdicts": found})
    quotes, claims, missing = [], [], None
    if "Should I" in sent["question"]:
        missing = "legal_advice: a decision"
    else:
        part = next(one for one in sent["paragraphs"] if "fee" in one["text"])
        words = part["text"].removeprefix("2. ")
        quotes = [{"paragraph_id": part["paragraph_id"], "text": words}]
        text = "The fee is 900 coins." if "Invent" in sent["question"] else words
        claims = [{"text": text, "quote_indexes": [0], "essential": True}]
    return json.dumps({"quotes": quotes, "claims": claims, "conditions": [], "missing": missing})
