"""Run the whole site for a moment and check it: `make site-demo`.

The page, the Worker, the API's routes and Postgres are the real ones. The rules are invented, the
model is a fake one, and a small program stands in for Cloudflare's check against bots, so nothing
reaches the internet. A recorder between the Worker and the API shows what the Worker sends.
Everything stops at the end, even on failure.
"""

import json
import os
import sys
import time
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory, TemporaryFile
from typing import IO, Any
from uuid import uuid4

from checks import META, Checks
from demo_api import RULES, demo_release
from fake_release import FakeRelease
from http_client import Reply, get
from local_postgres import POSTGRES_MAJOR, local_postgres
from local_site import Recorder, fake_siteverify, recording, running_worker
from niyam_core.clock import SystemClock, today_ist
from processes import free_port, running_api, stop_cleanly_on_signals

CSP = "content-security-policy"
SECURITY_HEADERS = (
    CSP,
    "strict-transport-security",
    "x-content-type-options",
    "referrer-policy",
    "permissions-policy",
)
FORGED_IP = "198.51.100.66"
QUESTIONS = "/api/v1/questions"
QUESTION = "What is the fee for a late book?"
WIDGET_SECRET = f"0x{token_hex(16)}"
TABLES = ("answers", "recent_visitors", "used_tokens", "daily_use")


def _check_with_api(checks: Checks, site: int, api: int, recorder: Recorder) -> None:
    checks.title("1. The page")
    checks.reply("GET /how-it-works", get(site, "/how-it-works"), 200)
    page = get(site, "/")
    checks.reply("GET /", page, 200)
    checks.that(f"CSP: {page.headers.get(CSP)}", CSP in page.headers)

    checks.title("2. The API through the Worker: TypeScript signs and Python verifies")
    meta = get(site, META)
    checks.reply(f"GET {META}", meta, 200)
    same = all(
        page.headers.get(name) == meta.headers.get(name) is not None for name in SECURITY_HEADERS
    )
    checks.that("the page and the API response have the same security headers", same)

    checks.title("3. The API directly, unsigned")
    checks.reply(f"GET {META}", get(api, META), 401)

    checks.title(f"4. A visitor who sends X-Niyam-Client-IP: {FORGED_IP}")
    recorder.received.clear()
    forged = get(site, META, {"X-Niyam-Client-IP": FORGED_IP, "Cookie": "session=forged"})
    checks.reply(f"GET {META}", forged, 200)
    checks.that("the API received one request", len(recorder.received) == 1)
    for request in recorder.received:
        print(f"         X-Niyam-Client-IP: {request.headers.get('x-niyam-client-ip')}")
        everything = f"{request.target} {request.headers}"
        checks.that("the forged address isn't in it", FORGED_IP not in everything)
        checks.that("the cookie isn't in it", "forged" not in everything)

    checks.title("5. Routes that the Worker keeps private")
    recorder.received.clear()
    for path in ("/api/readyz", "/readyz", "/healthz", f"{META}/../../../readyz"):
        checks.reply(f"GET {path}", get(site, path), 404)
    checks.that("the API received nothing", not recorder.received)


def _ask(site: int, token: str, question: str = QUESTION) -> Reply:
    asked = {
        "question": question,
        "entity_type": "commercial_bank",
        "as_of": today_ist(SystemClock()).isoformat(),
        "is_confirmed": False,
        "turnstile_token": token,
        "idempotency_key": str(uuid4()),
    }
    headers = {"Content-Type": "application/json"}
    return get(site, QUESTIONS, headers, method="POST", body=json.dumps(asked).encode())


def _wait_for_answer(site: int, answer_id: str) -> dict[str, Any]:
    while True:
        answer: dict[str, Any] = json.loads(get(site, f"/api/v1/answers/{answer_id}").body)
        print(f"         {answer.get('state')}", flush=True)
        if answer.get("state") not in {"queued", "checking", "searching", "writing", "verifying"}:
            return answer
        time.sleep(3)  # as the page does, because the Worker allows 30 requests in a minute


def _check_questions(
    checks: Checks, site: int, release: FakeRelease, recorder: Recorder, verify: Recorder
) -> None:
    checks.title("6. A question, from the token to the answer (invented rules, fake model)")
    recorder.received.clear()
    accepted = _ask(site, "good-1")
    checks.reply(f"POST {QUESTIONS}", accepted, 202)
    checks.that("the token was checked first", len(verify.received) == 1)
    everything = str(recorder.received)
    checks.that("the Turnstile secret stays in the Worker", WIDGET_SECRET not in everything)
    answer = _wait_for_answer(site, json.loads(accepted.body)["answer_id"])
    checks.that(f"claims: {[one['text'] for one in answer['claims']]}", bool(answer["claims"]))
    for one in answer["paragraphs"]:
        words = "".join(piece["text"] for piece in one["pieces"])
        checks.that(f"paragraph {one['number']} ({one['status']}): {words}", words in RULES)

    checks.title("7. Questions that go no further")
    checks.reply("a token that Cloudflare refuses", _ask(site, "bad"), 403)
    checks.reply("a token that was used before", _ask(site, "good-1"), 403)
    checks.reply("no token", _ask(site, ""), 400)
    checks.reply("a PAN", _ask(site, "good-2", "My PAN is ABCPE1234F. What is the fee?"), 422)
    for number in range(3, 7):
        _ask(site, f"good-{number}")
    checks.that("the sixth is over the limit", "limit_reached" in _ask(site, "good-7").body)

    checks.title("8. With model calls switched off")
    release.run("UPDATE switches SET is_on = false WHERE name = 'model_calls'")
    checks.reply(f"POST {QUESTIONS}", _ask(site, "good-8"), 503)
    meta = get(site, META)
    checks.that("the page can still be used", meta.status == 200)
    checks.that("it says that no question is taken", '"takes_questions":false' in meta.body)

    checks.title("9. What was stored")
    stored = str([release.run(f"SELECT * FROM {table}") for table in TABLES])  # noqa: S608
    for name, private in (("question", QUESTION), ("token", "good-1"), ("address", "127.0.0.1")):
        checks.that(f"no {name}", private not in stored)


def _check_without_api(checks: Checks, site: int) -> None:
    checks.title("10. With the API stopped")
    checks.reply("GET /", get(site, "/"), 200)
    meta = get(site, META)
    checks.reply(f"GET {META}", meta, 503)
    checks.that('the code is "waking"', '"code":"waking"' in meta.body)
    checks.that(f"Retry-After: {meta.headers.get('retry-after')}", "retry-after" in meta.headers)


def _check_rate_limit(checks: Checks, site: int) -> None:
    checks.title("11. A visitor who sends too many requests")
    # The count starts again every minute, so 30 more than the limit is always enough.
    replies = (get(site, META) for _ in range(62))
    refused = next((reply for reply in replies if reply.status == 429), None)
    checks.that("the Worker refused with 429", refused is not None)
    if refused:
        checks.that(f"Retry-After: {refused.headers.get('retry-after')}", True)


def _run(checks: Checks, worker_log: IO[str], api_log: IO[str]) -> None:
    key = token_hex(32)
    site, between, verify_port = free_port(), free_port(), free_port()
    widget = {
        "TURNSTILE_SITE_KEY": f"0x{token_hex(12)}",
        "TURNSTILE_SECRET_KEY": WIDGET_SECRET,
        "SITEVERIFY_URL": f"http://127.0.0.1:{verify_port}/siteverify",
    }
    print(f"Starting Postgres {POSTGRES_MAJOR}, the API and the Worker (process {os.getpid()})")
    with (
        TemporaryDirectory() as folder,
        local_postgres() as server,
        demo_release(server, Path(folder)) as release,
        fake_siteverify(verify_port) as verify,
        running_worker(port=site, api_port=between, key=key, log=worker_log, turnstile=widget),
    ):
        with (
            running_api(release.urls.api, key, api_log, is_demo=True) as api,
            recording(port=between, api_port=api) as recorder,
        ):
            _check_with_api(checks, site, api, recorder)
            _check_questions(checks, site, release, recorder, verify)
        _check_without_api(checks, site)
        _check_rate_limit(checks, site)


def main() -> int:
    """Run the demo. Return 0 only if every check passed."""
    stop_cleanly_on_signals()
    checks = Checks()
    with TemporaryFile("w+") as worker_log, TemporaryFile("w+") as api_log:
        try:
            _run(checks, worker_log, api_log)
        finally:
            for name, log in (("Worker", worker_log), ("API", api_log)):
                log.seek(0)
                print(f"\nThe {name}'s log:\n{log.read().strip()}")
    print("\nStopped the Worker, the API and Postgres, and deleted the data.")
    print("Every check passed." if checks.all_passed else "At least one check is WRONG.")
    return 0 if checks.all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
