"""Compares the five search systems and the two embedding models: `make eval-search` (PRD 10.3).

Only the builder runs this, in their own terminal, because it needs the Workers AI token. It uses
the approved development questions and nothing else. It never opens the file of test questions.

The rule for the embedding model is in ADR 0006, and was written before the first run.
"""

import json
import ssl
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from functools import partial
from pathlib import Path

from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.pool import NullPool

from certificates import trusted_certificates
from cloudflare_account import ask_account, open_connection
from local_postgres import check_pgvector, local_postgres, new_database
from niyam_api.migrate import upgrade
from niyam_api.workers_ai import FREE_NEURONS_A_DAY, CallsStoppedError, WorkersAi, worst_case
from niyam_core.canonical import sha256_of
from niyam_core.clock import Clock, SystemClock
from niyam_core.embedding import EMBEDDING_MODEL, MODELS
from niyam_corpus.originals import Originals
from niyam_corpus.pages import RELEASED
from niyam_corpus.release import Content, ReleaseError, assemble
from niyam_corpus.releases import Releases
from niyam_evals.baselines import MEANING, Baselines, System
from niyam_evals.questions import Question
from niyam_evals.search_scores import (
    QuestionsError,
    Tally,
    baseline,
    check_gold,
    choose,
    full_search,
    read_development,
    tally,
)
from niyam_retrieval.corpus import SearchError
from niyam_retrieval.index import Prepared, prepare
from niyam_retrieval.models import RERANKER, Reply, Service, embedding_body, rerank_body
from niyam_retrieval.search import RERANKED, Search
from niyam_retrieval.vectors import VectorStore
from private_errors import PrivateErrors, SafeError
from private_input import require_terminal
from secrets_file import REPOSITORY

DATA = REPOSITORY / "data"
QUESTIONS = REPOSITORY / "evals" / "v0.1"
RESULTS_FILE = REPOSITORY / "results" / "v0.1" / "search-development.json"

type Tallies = dict[str, dict[System, Tally]]


class Remembering:
    """Sends each request once. Several systems embed the same question."""

    def __init__(self, service: Service) -> None:
        """Nothing is remembered yet."""
        self._service = service
        self._replies: dict[str, Reply] = {}

    def run(self, model: str, body: Mapping[str, object]) -> Reply:
        """Return the earlier reply, or ask."""
        key = sha256_of([model, dict(body)])
        if key not in self._replies:
            self._replies[key] = self._service.run(model, body)
        return self._replies[key]


def estimate(questions: Sequence[Question], prepared: Prepared) -> float:
    """Return the most neurons: one embedding and three rerankings for each question and model."""
    longest = sorted((piece.searched for piece in prepared.pieces), key=len)[-RERANKED:]
    return sum(
        worst_case(model, embedding_body(model, [one.question], is_question=True))
        + 3 * worst_case(RERANKER, rerank_body(one.question, longest))
        for one in questions
        for model in MODELS
    )


def measure(
    engine: Engine,
    contents: Mapping[str, Content],
    store: VectorStore,
    questions: Sequence[Question],
    service: Service,
    clock: Clock,
) -> Tallies:
    """Run every system with each model, on a release that nobody else sees."""
    tallies: Tallies = {}
    for model, content in contents.items():
        release = Releases(engine, clock).build(lambda content=content: content)  # type: ignore[misc]
        search = Search(engine, release, model, service)
        check_gold(questions, search.corpus)
        plain = store.all_of(model, [piece.plain for piece in search.corpus.pieces])
        baselines = Baselines(search.corpus, plain, service)
        tallies[model] = {}
        for system in System:
            run = full_search(search) if system is System.R4 else baseline(baselines, system)
            tallies[model][system] = tally(questions, search.corpus, run)
            print(f"  {model}, {system.value}: done", flush=True)
    return tallies


def _on_a_new_database(
    server: URL,
    contents: Mapping[str, Content],
    store: VectorStore,
    questions: Sequence[Question],
    service: Service,
    clock: Clock,
) -> Tallies:
    try:
        check_pgvector(server)
    except RuntimeError as error:
        raise SafeError(str(error)) from None
    with new_database(server) as urls:
        upgrade(urls.owner)
        engine = create_engine(urls.owner, poolclass=NullPool)
        try:
            return measure(engine, contents, store, questions, Remembering(service), clock)
        except (CallsStoppedError, SearchError, QuestionsError, ReleaseError) as error:
            raise SafeError(str(error)) from None
        finally:
            engine.dispose()


def results(
    tallies: Tallies, questions: Sequence[Question], prepared: Prepared, clock: Clock
) -> dict[str, object]:
    """Return counts and IDs, and no text of RBI."""
    return {
        "measured_at": clock.now().isoformat(),
        "questions": {
            "set": "v0.1, development only",
            "count": len(questions),
            "with_a_right_paragraph": sum(bool(one.gold) for one in questions),
            "sha256": sha256_of([one.model_dump(mode="json") for one in questions]),
        },
        "corpus": {
            "sources": prepared.content.manifest["sources"],
            "pieces": len(prepared.pieces),
            "pieces_sha256": sha256_of(sorted(piece.sha256 for piece in prepared.pieces)),
        },
        "reranker": RERANKER,
        "systems": {system.value: meaning for system, meaning in MEANING.items()},
        "models": {
            model: {
                system.value: {
                    "right_paragraph_in_first_8": str(one.right),
                    "found": one.found,
                    "missed": one.missed,
                    "from_the_wrong_type_of_institution": str(one.wrong_entity),
                }
                for system, one in systems.items()
            }
            for model, systems in tallies.items()
        },
        "rule": "the most right paragraphs in R4, and bge-m3 if they are equal (ADR 0006)",
        "chosen": choose(tallies),
    }


def show(tallies: Tallies) -> None:
    """Print the counts as a table."""
    print("\n| Model | System | Right paragraph in the first 8 | Wrong type of institution |")
    print("| --- | --- | --- | --- |")
    for model, systems in tallies.items():
        for system, one in systems.items():
            meaning = f"{system.value}: {MEANING[system]}"
            print(f"| {model} | {meaning} | {one.right} | {one.wrong_entity} |")


def main(
    data: Path = DATA,
    evals: Path = QUESTIONS,
    file: Path = RESULTS_FILE,
    ask: Callable[[str], str] = input,
    postgres: Callable[[], AbstractContextManager[URL]] = local_postgres,
    clock: Clock | None = None,
) -> int:
    """Run in a terminal, or refuse."""
    clock = clock or SystemClock()
    with PrivateErrors(lambda: "Nothing was written."):
        require_terminal()
        try:
            questions = read_development(evals)
            store = VectorStore(data / "vectors")
            prepared = prepare(assemble(Originals(data / "originals"), RELEASED))
            plain = [piece.plain for piece in prepared.pieces]
            if any(store.missing(model, plain) for model in MODELS):
                raise SafeError("Some pieces have no vector. Use make embed")
            contents = {model: prepared.with_vectors(model, store) for model in MODELS}
        except (QuestionsError, ReleaseError) as error:
            raise SafeError(str(error)) from None
        most = estimate(questions, prepared)
        print(f"{len(questions)} development questions, 5 systems, {len(MODELS)} models.")
        print(f"About {most:,.0f} neurons at most. {FREE_NEURONS_A_DAY:,} a day are free.")
        if ask("Type yes to start, or anything else to stop: ").strip() != "yes":
            print("Nothing was sent.")
            return 1
        context = ssl.create_default_context(cafile=trusted_certificates())
        account, token = ask_account()
        service = WorkersAi(account, token, partial(open_connection, context), most + 1)
        with postgres() as server:
            tallies = _on_a_new_database(server, contents, store, questions, service, clock)
        text = json.dumps(results(tallies, questions, prepared, clock), indent=2) + "\n"
        if account in text or token in text:
            raise SafeError("The results held the account ID or the token.")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    show(tallies)
    chosen = choose(tallies)
    print(f"\nBy the rule of ADR 0006: {chosen}. About {service.neurons:,.0f} neurons at most.")
    if chosen == EMBEDDING_MODEL:
        print("Niyam already uses it. Next: make release-build")
    else:
        print("Next: change EMBEDDING_MODEL in packages/core/src/niyam_core/embedding.py to it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
