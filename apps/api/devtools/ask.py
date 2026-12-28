"""Answers one question from the live local release: `make ask ENTITY=... Q="..."`.

Only the builder runs this, in their own terminal, because it needs the Workers AI token. Neither
the question nor the answer is stored.
"""

import os
import ssl
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from datetime import date
from functools import partial
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import NullPool

from answer_setup import FLOOR_FILE, read_floor
from certificates import trusted_certificates
from cloudflare_account import ask_account, open_connection
from local_postgres import kept_database, kept_postgres
from niyam_answers.answer import MEANING, Answered, Answerer, Outcome
from niyam_answers.question import Problem, Stop, check_question
from niyam_api.answer_cost import most_for_an_answer, usual_for_an_answer
from niyam_api.migrate import upgrade
from niyam_api.workers_ai import FREE_NEURONS_A_DAY, CallsStoppedError, WorkersAi
from niyam_core.clock import Clock, SystemClock, today_ist
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_core.entities import Entity, entity_name
from niyam_corpus.releases import Releases
from niyam_retrieval.corpus import SearchError
from niyam_retrieval.search import Search
from private_errors import PrivateErrors, SafeError
from private_input import require_terminal
from processes import stop_cleanly_on_signals
from secrets_file import REPOSITORY

DATA = REPOSITORY / "data"


@contextmanager
def open_release(folder: Path = DATA / "postgres") -> Iterator[Engine]:
    """Open the local database that `make release-build` uses."""
    is_open = False
    try:
        with kept_postgres(folder) as server:
            owner = kept_database(server).owner
            upgrade(owner)
            engine = create_engine(owner, poolclass=NullPool)
            is_open = True
            try:
                yield engine
            finally:
                engine.dispose()
    except RuntimeError as error:
        if is_open:
            raise
        raise SafeError(str(error)) from None  # written in local_postgres


def read_request(environment: Mapping[str, str], clock: Clock) -> tuple[Entity, str, date]:
    """Read ENTITY, Q and DATE. Without a date it is today in India."""
    names = ", ".join(one.value for one in Entity)
    try:
        entity = Entity(environment.get("ENTITY", ""))
    except ValueError:
        raise SafeError(f"Give ENTITY as one of: {names}") from None
    given = environment.get("DATE", "")
    try:
        day = date.fromisoformat(given) if given else today_ist(clock)
    except ValueError:
        raise SafeError("Give DATE like 2026-12-24") from None
    return entity, environment.get("Q", ""), day


def choose_entity(question: str, entity: Entity, ask: Callable[[str], str]) -> Entity | None:
    """Return the type of institution that is meant, or None if the question can't be answered."""
    stop = check_question(question, entity)
    if stop is None:
        return entity
    print(stop.message)
    if stop.problem is not Problem.OTHER_ENTITY:
        return None
    choices = list(dict.fromkeys([entity, *stop.named]))
    for number, one in enumerate(choices, 1):
        print(f"  {number}. {entity_name(one)}")
    typed = ask("Type the number, or anything else to stop: ").strip()
    numbers = {str(number): one for number, one in enumerate(choices, 1)}
    return numbers.get(typed)


def show(result: Answered, seconds: float) -> None:
    """Print everything, with what was dropped and why."""
    print(f"\n{result.outcome.value.upper()}, for {entity_name(result.entity)} on {result.day}")
    print(f"Release {result.release}. Best score of the reranker: {result.best_score}")
    if result.reason:
        print(MEANING[result.reason])
    if result.outcome is Outcome.FAILED:
        print(f"Why: {result.problem}. This is no answer and no refusal.")
    for number, claim in enumerate(result.claims, 1):
        print(f"\n{number}. {claim.text} {claim.note}".rstrip())
        for one in claim.citations:
            print(f'   {one.paragraph_id}@v{one.version}: "{one.quote}"')
    for condition in result.conditions:
        print(f"\nCondition: {condition}")
    if result.is_partial:
        print("\nThe writer says that a part of the question isn't covered.")
    if result.claims:
        print("\nTHE PARAGRAPHS, from the database")
        places = (one for claim in result.claims for one in claim.citations)
        for name, words in {f"{o.paragraph_id}@v{o.version}": o.paragraph for o in places}.items():
            print(f"\n{name}\n{words}")
    if result.nearest:
        print("\nTHE CLOSEST PARAGRAPHS, from the database")
        for near in result.nearest:
            print(f"\n{near.paragraph_id}@v{near.version}\n{near.text}")
    if result.dropped:
        print("\nDROPPED")
        for gone in result.dropped:
            print(f"\n- {gone.text}\n  by the {gone.by}, draft {gone.draft}")
            for reason in gone.reasons:
                print(f"  {reason}")
    if result.writer_says_missing:
        print(f"\nMissing, in the writer's words (only shown here): {result.writer_says_missing}")
    used = result.usage
    print(f"\n{used.calls} calls to the language models, {seconds:.1f} seconds in all,")
    print(f"{used.tokens_in:,} tokens in and {used.tokens_out:,} out.")
    print("Source: Reserve Bank of India. A student project, not affiliated with RBI, and not")
    print("legal advice. Check the official document.")


def main(
    environment: Mapping[str, str],
    floor_file: Path = FLOOR_FILE,
    ask: Callable[[str], str] = input,
    database: Callable[[], AbstractContextManager[Engine]] = open_release,
    clock: Clock | None = None,
) -> int:
    """Run in a terminal, or refuse."""
    clock = clock or SystemClock()
    with PrivateErrors():
        require_terminal()
        entity, question, day = read_request(environment, clock)
        meant = choose_entity(question, entity, ask)
        if meant is None:
            print("Nothing was sent.")
            return 1
        floor = read_floor(floor_file)
        if floor is None:
            print("The floor isn't fixed yet, so only the writer can refuse.")
            print("Fix it with: make eval-answers SPLIT=development")
        with database() as engine:
            release = Releases(engine, clock).live()
            if release is None:
                raise SafeError("No release is live. Use make release-build, and the ones after it")
            most = most_for_an_answer()
            print(f"One question, release {release}. Usually about {usual_for_an_answer():,.0f}")
            print(f"neurons, and {most:,.0f} at most. {FREE_NEURONS_A_DAY:,} a day are free.")
            if ask("Type yes to start, or anything else to stop: ").strip() != "yes":
                print("Nothing was sent.")
                return 1
            context = ssl.create_default_context(cafile=trusted_certificates())
            account, token = ask_account()
            service = WorkersAi(account, token, partial(open_connection, context), most + 1)
            try:
                search = Search(engine, release, EMBEDDING_MODEL, service)
                answerer = Answerer(search, service, floor.value if floor else None)
                started = time.perf_counter()
                result = answerer.answer(question, meant, day, is_confirmed=True)
                seconds = time.perf_counter() - started
            except (SearchError, CallsStoppedError) as error:
                raise SafeError(str(error)) from None
    if isinstance(result, Stop):
        raise SafeError(result.message)
    show(result, seconds)
    print(f"About {service.neurons:,.1f} neurons, with the search.")
    return 1 if result.outcome is Outcome.FAILED else 0


if __name__ == "__main__":
    stop_cleanly_on_signals()
    sys.exit(main(os.environ))
