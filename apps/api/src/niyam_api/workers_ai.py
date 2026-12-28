"""Calls Cloudflare Workers AI, and stops before the calls could use too many neurons (PRD 15.2).

Endpoint and error codes: https://developers.cloudflare.com/workers-ai/get-started/rest-api/ and
https://developers.cloudflare.com/workers-ai/platform/errors/, read on 23 December 2026.
"""

import http.client
import json
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

HOST = "api.cloudflare.com"
TIMEOUT_SECONDS = 120
ANSWER_TIMEOUT_SECONDS = 40
"""For one call while a visitor waits."""
MAX_REPLY_BYTES = 4 * 1024 * 1024
NEURON_LIMIT = 1_000
FREE_NEURONS_A_DAY = 10_000

# Neurons for a million input tokens and a million output tokens, on 23 December 2026.
PRICES_FROM = "https://developers.cloudflare.com/workers-ai/platform/pricing/"
PRICES: Mapping[str, tuple[int, int]] = {
    "@cf/baai/bge-m3": (1_075, 0),
    "@cf/qwen/qwen3-embedding-0.6b": (1_075, 0),
    "@cf/baai/bge-reranker-base": (283, 0),
    "@cf/google/gemma-4-26b-a4b-it": (9_091, 27_273),
    "@cf/openai/gpt-oss-20b": (18_182, 27_273),
}
DAILY_ALLOCATION_USED = 3036
MODEL_NEEDS_PAID_PLAN = 5035
NO_SUCH_MODEL = frozenset({3042, 5007})

type Connect = Callable[[], http.client.HTTPConnection]


class CallsStoppedError(Exception):
    """No more calls make sense. The message is written here and holds no secret."""


class QuotaUsedUpError(CallsStoppedError):
    """Cloudflare says that today's free neurons are used up."""


@dataclass(frozen=True)
class Outcome:
    """What one call gave. ``problem`` is one of our own words, or empty."""

    model: str
    seconds: float
    status: int | None
    problem: str
    error_codes: list[int]
    result: object
    tokens_in: int | None
    tokens_out: int | None
    neurons: float
    neurons_basis: str

    def measurements(self) -> dict[str, object]:
        """Return the numbers for the results file. The text of an error is never in it."""
        return {
            "http_status": self.status,
            "problem": self.problem or None,
            "error_codes": self.error_codes,
            "seconds": round(self.seconds, 2),
            "input_tokens": self.tokens_in,
            "output_tokens": self.tokens_out,
            "neurons_estimated": round(self.neurons, 3),
            "neurons_basis": self.neurons_basis,
        }


def neurons(model: str, tokens_in: float, tokens_out: float) -> float:
    """Estimate the neurons for these tokens."""
    price_in, price_out = PRICES[model]
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def worst_case(model: str, body: Mapping[str, object], max_tokens_out: int = 0) -> float:
    """Estimate the most neurons that one call can use, before it is made."""
    # English has about four characters to a token, so this is a little too high.
    return neurons(model, len(json.dumps(body).encode()) // 3, max_tokens_out)


class WorkersAi:
    """One account and token, and the neurons used so far."""

    def __init__(
        self, account: str, token: str, connect: Connect, limit: float = NEURON_LIMIT
    ) -> None:
        """``connect`` opens a new connection for each call."""
        self._account = account
        self._token = token
        self._connect = connect
        self._limit = limit
        self.neurons = 0.0

    def run(self, model: str, body: Mapping[str, object], max_tokens_out: int = 0) -> Outcome:
        """Call a model once, with no retry. Raise if the worst case could pass the limit."""
        content = json.dumps(body).encode()
        worst = worst_case(model, body, max_tokens_out)
        if self.neurons + worst > self._limit:
            raise CallsStoppedError(f"the next call could pass {self._limit:,.0f} neurons")

        started = time.perf_counter()
        status, reply = self._send(model, content)
        seconds = time.perf_counter() - started

        problem, codes, result = _read(status, reply)
        tokens_in, tokens_out = _usage(result)
        if problem:
            used, basis = worst, "worst case, because the call failed"
        elif tokens_in is None:
            used, basis = worst, "worst case, because no tokens were reported"
        else:
            used, basis = neurons(model, tokens_in, tokens_out or 0), "reported tokens"
        self.neurons += used

        if status == 401 or (status == 403 and MODEL_NEEDS_PAID_PLAN not in codes):
            raise CallsStoppedError("Cloudflare refused the account ID or the token")
        if DAILY_ALLOCATION_USED in codes:
            raise QuotaUsedUpError("today's free neurons are used up")
        return Outcome(
            model, seconds, status, problem, codes, result, tokens_in, tokens_out, used, basis
        )

    def _send(self, model: str, content: bytes) -> tuple[int | None, bytes]:
        connection = self._connect()
        try:
            connection.request(
                "POST",
                f"/client/v4/accounts/{self._account}/ai/run/{model}",
                body=content,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Content-Type": "application/json",
                    "User-Agent": "niyam",
                },
            )
            response = connection.getresponse()
            return response.status, response.read(MAX_REPLY_BYTES)
        except OSError, http.client.HTTPException:
            return None, b""
        finally:
            connection.close()


def visitor_service(account: str, token: str) -> Callable[[float], WorkersAi]:
    """Return what makes a service for one question, with the most neurons that it may use."""
    context = ssl.create_default_context()

    def connect() -> http.client.HTTPConnection:
        return http.client.HTTPSConnection(HOST, timeout=ANSWER_TIMEOUT_SECONDS, context=context)

    return lambda limit: WorkersAi(account, token, connect, limit)


def _read(status: int | None, reply: bytes) -> tuple[str, list[int], object]:
    """Return our word for the problem, Cloudflare's error codes, and the result."""
    if status is None:
        return "no answer", [], None
    try:
        envelope = json.loads(reply)
    except ValueError:
        envelope = None
    if not isinstance(envelope, dict):
        return ("the answer isn't JSON" if status == 200 else "refused"), [], None
    errors = envelope.get("errors")
    codes = [
        error["code"]
        for error in (errors if isinstance(errors, list) else [])
        if isinstance(error, dict) and type(error.get("code")) is int
    ]
    if status != 200 or envelope.get("success") is not True:
        return "refused", codes, None
    return "", codes, envelope.get("result")


def _usage(result: object) -> tuple[int | None, int | None]:
    """Find the tokens. The chat format and the Responses format use different names."""
    usage = result.get("usage") if isinstance(result, dict) else None
    if not isinstance(usage, dict):
        return None, None

    def count(*names: str) -> int | None:
        values = (usage.get(name) for name in names)
        return next((value for value in values if type(value) is int and value >= 0), None)

    return count("prompt_tokens", "input_tokens"), count("completion_tokens", "output_tokens")
