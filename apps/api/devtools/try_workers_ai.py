"""Check that the Workers AI calls that Niyam needs work: `make try-workers-ai` (PRD 9.2, 15.2).

Only the builder runs this, in their own terminal. It asks for the account ID and the token, and
keeps neither. It makes one call for each case, which shows whether a call works. It is not a
benchmark. The rule text below is invented. No RBI text is sent.

Request formats: the model pages of https://developers.cloudflare.com/workers-ai/models/ and the
types in https://github.com/cloudflare/workerd, read on 23 December 2026. The docs disagree about
where the schema goes in ``response_format``, and don't list these models under JSON mode, so the
result records what really happens.
"""

import http.client
import json
import math
import re
import ssl
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from certificates import trusted_certificates
from niyam_core.clock import Clock, SystemClock
from private_errors import PrivateErrors, SafeError
from private_input import ask_hidden, require_terminal
from secrets_file import REPOSITORY
from workers_ai import (
    HOST,
    NEURON_LIMIT,
    NO_SUCH_MODEL,
    PRICES,
    PRICES_FROM,
    TIMEOUT_SECONDS,
    CallsStoppedError,
    Outcome,
    WorkersAi,
)

RESULTS_FILE = REPOSITORY / "results" / "phase-0" / "workers-ai.json"
MAX_TOKENS_OUT = 1_500

# INVENTED for this check. There is no such library, and none of this is an RBI rule.
RULE = {
    "invented-library/1": "Any resident of the invented town of Pustakpur may join the library.",
    "invented-library/2": "A member shall return a borrowed book within 21 days of borrowing it.",
    "invented-library/3": "The reading room is open from 9 am to 6 pm on every day but Monday.",
    "invented-library/4": "Members may bring a covered bottle of water into the reading room.",
    "invented-library/5": "The children's corner holds a story hour on the first Saturday.",
}
RIGHT_PARAGRAPH = "invented-library/2"
UNRELATED = "invented-library/4"
QUESTION = "How many days does a member have to bring a book back?"
QUESTION_WITHOUT_ANSWER = "What is the fee for replacing a lost membership card?"

INSTRUCTIONS = """\
Answer the question only from the paragraphs given. Reply with one JSON object and nothing else:
- "quotes": a list of {"paragraph_id", "text"}. "text" is copied from that paragraph, word for word.
- "claims": a list of {"text", "quote_indexes", "essential"}: at most 5 plain sentences of at most
  40 words. "quote_indexes" lists the positions in "quotes" that support it, starting at 0.
- "conditions": a list of exceptions or limits that apply.
- "missing": what the paragraphs don't cover, or null.
If the paragraphs don't answer the question, leave "quotes", "claims" and "conditions" empty, and
say in "missing" what is missing."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Quote(_Strict):
    """Words copied from a paragraph."""

    paragraph_id: str
    text: str


class Claim(_Strict):
    """A sentence, and the quotes that support it."""

    text: str
    quote_indexes: list[int]
    essential: bool


class Answer(_Strict):
    """The answer format of PRD 7.5."""

    quotes: list[Quote]
    claims: list[Claim] = Field(max_length=5)
    conditions: list[str]
    missing: str | None


def _object(**properties: object) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _list(items: object) -> dict[str, object]:
    return {"type": "array", "items": items}


_TEXT = {"type": "string"}
# The same as Answer, without the references that Pydantic would put in.
ANSWER_SCHEMA = _object(
    quotes=_list(_object(paragraph_id=_TEXT, text=_TEXT)),
    claims=_list(
        _object(text=_TEXT, quote_indexes=_list({"type": "integer"}), essential={"type": "boolean"})
    )
    | {"maxItems": 5},
    conditions=_list(_TEXT),
    missing={"type": ["string", "null"]},
)


@dataclass(frozen=True)
class AnswerModel:
    """How to ask one model."""

    name: str
    settings: Mapping[str, object]
    json_schema: Mapping[str, object]


ANSWER_MODELS = (
    AnswerModel(
        "@cf/google/gemma-4-26b-a4b-it",
        {
            "max_completion_tokens": MAX_TOKENS_OUT,
            "chat_template_kwargs": {"enable_thinking": False},
        },
        {"name": "answer", "schema": ANSWER_SCHEMA, "strict": True},
    ),
    # For these two, no way to turn thinking off is documented for this endpoint.
    AnswerModel("@cf/qwen/qwen3-30b-a3b-fp8", {"max_tokens": MAX_TOKENS_OUT}, ANSWER_SCHEMA),
    AnswerModel("@cf/openai/gpt-oss-20b", {"max_tokens": MAX_TOKENS_OUT}, ANSWER_SCHEMA),
)


def _vectors(outcome: Outcome, count: int) -> list[list[float]] | None:
    result = outcome.result if isinstance(outcome.result, dict) else {}
    # The types name both fields for bge-m3. Its model page names neither.
    data = result.get("data", result.get("response"))
    if not isinstance(data, list) or len(data) != count:
        return None
    for vector in data:
        if not isinstance(vector, list) or not vector or len(vector) != len(data[0]):
            return None
        if not all(type(number) in (int, float) and math.isfinite(number) for number in vector):
            return None
    return data


def _similarity(one: Sequence[float], other: Sequence[float]) -> float:
    lengths = math.hypot(*one) * math.hypot(*other)
    return math.sumprod(one, other) / lengths if lengths else 0.0


def _compare(vectors: list[list[float]] | None) -> dict[str, object]:
    """Compare the question with the right sentence and an unrelated one, in that order."""
    if vectors is None:
        return {"works": False}
    question, right, unrelated = vectors
    scores = _similarity(question, right), _similarity(question, unrelated)
    return {
        "works": scores[0] > scores[1],
        "vector_size": len(question),
        "matching_score": round(scores[0], 4),
        "unrelated_score": round(scores[1], 4),
        "matching_is_higher": scores[0] > scores[1],
    }


def _shuffled() -> list[str]:
    """The paragraphs, so that the right one isn't where a lazy answer would put it."""
    return [key for key in RULE if key != RIGHT_PARAGRAPH] + [RIGHT_PARAGRAPH]


def _judge_ranking(outcome: Outcome) -> dict[str, object]:
    ranked = outcome.result.get("response") if isinstance(outcome.result, dict) else None
    order = _shuffled()
    scores: dict[int, float] = {}
    for item in ranked if isinstance(ranked, list) else []:
        match item:
            case {"id": int(index), "score": float() | int() as score}:
                scores[index] = score
    if set(scores) != set(range(len(order))):
        return {"works": False}
    first = order[max(scores, key=lambda index: scores[index])]
    return {
        "works": first == RIGHT_PARAGRAPH,
        "paragraphs": len(order),
        "right_paragraph_first": first == RIGHT_PARAGRAPH,
    }


def _content(result: object) -> tuple[object, str | None]:
    """Find the model's text in any of the documented shapes, and why it ended."""
    if not isinstance(result, dict):
        return result, None
    match result:
        case {"choices": [{"message": {"content": content}, **rest}, *_]}:
            ending = rest.get("finish_reason")
            return content, ending if ending in ("stop", "length") else None
        case {"response": content} | {"output_text": content}:
            return content, None
        case {"output": [*items]}:
            for item in items:
                match item:
                    case {"type": "message", "content": [{"text": content}, *_]}:
                        return content, None
    return None, None


def _parse(content: object) -> tuple[str, Answer | None]:
    """Say how much of the content is JSON, and return it if it has the right fields."""
    if isinstance(content, dict):  # Cloudflare's JSON mode can return the object itself
        content = json.dumps(content)
    if not isinstance(content, str):
        return "no text", None
    kind = "valid"
    try:
        json.loads(content)
    except ValueError:
        inside = re.search(r"\{.*\}", content, re.DOTALL)
        content = inside[0] if inside else ""
        kind = "valid, inside other text"
        try:
            json.loads(content)
        except ValueError:
            return "invalid", None
    try:
        return kind, Answer.model_validate_json(content)
    except ValidationError:
        return kind, None


def judge_answer(result: object, *, has_answer: bool) -> dict[str, object]:
    """Check an answer in code. No model decides anything, and no text of it is kept."""
    content, ending = _content(result)
    kind, answer = _parse(content)
    found: dict[str, object] = {
        "works": False,
        "ended_by": ending,
        "json": kind,
        "has_the_right_fields": answer is not None,
    }
    if answer is None:
        return found
    exact = sum(
        bool(quote.text.strip()) and quote.text in RULE.get(quote.paragraph_id, "")
        for quote in answer.quotes
    )
    refused = not answer.quotes and not answer.claims and bool((answer.missing or "").strip())
    supported = bool(answer.claims) and all(
        claim.quote_indexes and all(0 <= at < len(answer.quotes) for at in claim.quote_indexes)
        for claim in answer.claims
    )
    right = any(quote.paragraph_id == RIGHT_PARAGRAPH for quote in answer.quotes)
    good = supported and right and exact == len(answer.quotes) if has_answer else refused
    return found | {
        "works": good and kind == "valid",
        "quotes": len(answer.quotes),
        "quotes_exact": exact,
        "claims": len(answer.claims),
        "every_claim_has_a_quote": supported,
        "refused": refused,
    }


class Trial:
    """Makes the calls in order, and keeps the measurements of each."""

    def __init__(self, service: WorkersAi) -> None:
        """Start with nothing."""
        self.service = service
        self.calls: list[dict[str, object]] = []

    def _record(self, case: str, outcome: Outcome, found: Mapping[str, object]) -> None:
        self.calls.append({"case": case, "model": outcome.model, **outcome.measurements(), **found})
        word = "works" if found.get("works") else "DOESN'T WORK"
        reason = f" ({outcome.problem}, status {outcome.status})" if outcome.problem else ""
        print(f"- {outcome.model}, {case}: {word}{reason}, {outcome.seconds:.1f} s", flush=True)

    def run(self) -> None:
        """Make every call."""
        self._embed()
        self._rerank()
        for model in ANSWER_MODELS:
            self._answer(model, "answer in the text", QUESTION, has_answer=True)
            self._answer(model, "answer not in the text", QUESTION_WITHOUT_ANSWER, has_answer=False)

    def _embed(self) -> None:
        documents = [RULE[RIGHT_PARAGRAPH], RULE[UNRELATED]]
        bge = self.service.run("@cf/baai/bge-m3", {"text": [QUESTION, *documents]})
        self._record("embedding", bge, _compare(_vectors(bge, 3)))

        # This model treats questions and documents differently, so they go in two calls.
        name = "@cf/qwen/qwen3-embedding-0.6b"
        asked = self.service.run(name, {"queries": [QUESTION]})
        question = _vectors(asked, 1)
        size = {"vector_size": len(question[0])} if question else {}
        self._record("embedding, question", asked, {"works": question is not None, **size})
        stored = self.service.run(name, {"documents": documents})
        others = _vectors(stored, 2)
        same_size = question and others and len(question[0]) == len(others[0])
        both = [*question, *others] if question and others and same_size else None
        self._record("embedding, documents", stored, _compare(both))

    def _rerank(self) -> None:
        contexts = [{"text": RULE[key]} for key in _shuffled()]
        body = {"query": QUESTION, "contexts": contexts}
        outcome = self.service.run("@cf/baai/bge-reranker-base", body)
        self._record("reranking", outcome, _judge_ranking(outcome))

    def _answer(self, model: AnswerModel, case: str, question: str, *, has_answer: bool) -> None:
        paragraphs = "\n".join(f"[{key}] {text}" for key, text in RULE.items())
        body = {
            "messages": [
                {"role": "system", "content": INSTRUCTIONS},
                {"role": "user", "content": f"PARAGRAPHS\n{paragraphs}\n\nQUESTION\n{question}"},
            ],
            "temperature": 0,
            **model.settings,
        }
        response_format = {"type": "json_schema", "json_schema": model.json_schema}
        outcome = self.service.run(
            model.name, body | {"response_format": response_format}, MAX_TOKENS_OUT
        )
        found = judge_answer(outcome.result, has_answer=has_answer)
        if outcome.problem:
            followed = "the call failed"
        elif found["json"] == "valid" and found["has_the_right_fields"]:
            followed = "followed"
        else:
            followed = "accepted, but not followed"
        self._record(case, outcome, {"response_format": followed, **found})

        # If the service refused, ask without it: maybe the instructions alone are enough.
        status = outcome.status or 0
        if (status in (400, 422) or status >= 500) and not NO_SUCH_MODEL & {*outcome.error_codes}:
            outcome = self.service.run(model.name, body, MAX_TOKENS_OUT)
            found = judge_answer(outcome.result, has_answer=has_answer)
            self._record(
                f"{case}, without response_format",
                outcome,
                {"response_format": "not sent", **found},
            )


def try_everything(service: WorkersAi, clock: Clock) -> dict[str, object]:
    """Make the calls, and return what goes into the results file."""
    trial = Trial(service)
    stopped = None
    try:
        trial.run()
    except CallsStoppedError as error:
        if not trial.calls:
            raise SafeError(f"Nothing was measured: {error}.") from None
        stopped = str(error)
        print(f"- Stopped early: {stopped}")
    return {
        "what_this_is": "One call for each case. It checks that the calls work. "
        "It is not a benchmark, and says nothing about quality or typical speed.",
        "text_used": "A short invented rule about a made-up public library. No RBI text.",
        "date_utc": clock.now().isoformat(timespec="seconds"),
        "models": list(PRICES),
        "prices_from": PRICES_FROM,
        "neurons_per_million_tokens": {
            model: {"input": price_in, "output": price_out}
            for model, (price_in, price_out) in PRICES.items()
        },
        "neuron_limit": NEURON_LIMIT,
        "neurons_estimated_total": round(service.neurons, 3),
        "complete": stopped is None,
        "stopped_because": stopped,
        "calls": trial.calls,
    }


def _ask() -> tuple[str, str]:
    account = ask_hidden("Cloudflare account ID (stays hidden): ")
    if not re.fullmatch(r"[0-9a-f]{32}", account):
        raise SafeError("An account ID has 32 characters, 0 to 9 and a to f.")
    token = ask_hidden("Workers AI token (stays hidden): ")
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", token):
        raise SafeError("That doesn't look like an API token.")
    return account, token


def _connect(context: ssl.SSLContext) -> http.client.HTTPConnection:
    return http.client.HTTPSConnection(HOST, timeout=TIMEOUT_SECONDS, context=context)


def _write(file: Path, results: Mapping[str, object], secrets: Sequence[str]) -> None:
    text = json.dumps(results, indent=2) + "\n"
    if any(secret in text for secret in secrets):
        raise SafeError("The results held the account ID or the token, so they weren't written.")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def main() -> int:
    """Run in a terminal, or refuse. Return 0 if every call was made, whatever it showed."""
    with PrivateErrors():
        require_terminal()
        context = ssl.create_default_context(cafile=trusted_certificates())
        account, token = _ask()
        service = WorkersAi(account, token, partial(_connect, context))
        results = try_everything(service, SystemClock())
        _write(RESULTS_FILE, results, [account, token])
    print(f"\nAbout {service.neurons:.0f} neurons at most. The measurements are in")
    print(RESULTS_FILE.relative_to(REPOSITORY))
    return 0 if results["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
