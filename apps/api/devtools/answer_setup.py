"""What `make ask` and `make eval-answers` share: the fixed floor, and what an answer costs."""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from niyam_answers.chat import CHECKER_MODEL, MOST_TOKENS_OUT, WRITER_MODEL, chat_body
from niyam_answers.draft import ANSWER_SCHEMA, MOST_CLAIMS, MOST_CONDITIONS
from niyam_answers.prompts import CHECKER
from niyam_answers.support import VERDICTS_SCHEMA
from niyam_answers.verifier import Passage
from niyam_answers.writer import Request
from niyam_api.workers_ai import neurons, worst_case
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_retrieval.models import RERANKER, embedding_body, rerank_body
from niyam_retrieval.search import RERANKED
from niyam_retrieval.tokens import CONTEXT_LIMIT, PIECE_LIMIT, QUESTION_LIMIT
from private_errors import SafeError
from secrets_file import REPOSITORY

FLOOR_FILE = REPOSITORY / "config" / "answers-v0.1.json"


@dataclass(frozen=True)
class Floor:
    """The floor, and what it was measured with. It means nothing for anything else."""

    value: float
    embedding_model: str
    reranker: str
    pieces_sha256: str


def read_floor(file: Path) -> Floor | None:
    """Return the fixed floor, or None if `make eval-answers SPLIT=development` hasn't run."""
    if not file.exists():
        return None
    try:
        kept = json.loads(file.read_text())
        floor = Floor(
            float(kept["floor"]),
            str(kept["embedding_model"]),
            str(kept["reranker"]),
            str(kept["pieces_sha256"]),
        )
    except (ValueError, KeyError, TypeError):
        raise SafeError(f"{file.name} can't be read.") from None
    if (floor.embedding_model, floor.reranker) != (EMBEDDING_MODEL, RERANKER):
        raise SafeError(f"The floor in {file.name} is for other models. Measure it again.")
    return floor


def _text(tokens: int) -> str:
    # ``worst_case`` counts a token for every three characters.
    return "abc" * tokens


def search_cost() -> float:
    """Return the most neurons for one search: an embedding and a reranking."""
    question = _text(QUESTION_LIMIT)
    pieces = [_text(PIECE_LIMIT)] * RERANKED
    return worst_case(
        EMBEDDING_MODEL, embedding_body(EMBEDDING_MODEL, [question], is_question=True)
    ) + worst_case(RERANKER, rerank_body(question, pieces))


def drafts_cost() -> float:
    """Return the most neurons for two drafts. The second gets the first, and what was wrong."""
    passage = Passage("x", 1, (), _text(CONTEXT_LIMIT))
    messages = Request(_text(QUESTION_LIMIT), "x", date.min, (passage,)).messages()
    first = worst_case(
        WRITER_MODEL, chat_body(WRITER_MODEL, messages, ANSWER_SCHEMA, "answer"), MOST_TOKENS_OUT
    )
    return 2 * first + neurons(WRITER_MODEL, 2 * MOST_TOKENS_OUT, 0)


def checks_cost() -> float:
    """Return the most neurons for two support checks, with long quotes and paragraphs."""
    data = _text(CONTEXT_LIMIT + (MOST_CLAIMS + MOST_CONDITIONS) * 100)
    messages = [{"role": "system", "content": CHECKER.text}, {"role": "user", "content": data}]
    body = chat_body(CHECKER_MODEL, messages, VERDICTS_SCHEMA, "verdicts")
    return 2 * worst_case(CHECKER_MODEL, body, MOST_TOKENS_OUT)


def most_for_an_answer() -> float:
    """Return the most neurons that one question can use."""
    return search_cost() + drafts_cost() + checks_cost()


def usual_for_an_answer() -> float:
    """Guess the neurons of an answer that needs no second draft. `make ask` shows the real ones.

    It assumes that the evidence has 3,000 tokens and the prompt 1,000, that an answer has 400,
    and that the check reads 1,200 and writes 400.
    """
    writer = neurons(WRITER_MODEL, 4_000, 400)
    return search_cost() + writer + neurons(CHECKER_MODEL, 1_200, 400)
