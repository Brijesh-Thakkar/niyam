"""Scores the full system and plain RAG: `make eval-answers SPLIT=...` (PRD 10.3).

Only the builder runs this, in their own terminal, because it needs the Workers AI token.

- SPLIT=development sets the floor by the rule of ADR 0006, and never opens the test questions.
- SPLIT=test runs only with committed code, a committed floor and the committed hash of the test
  labels. Every run is logged with its commit, also one that fails (EVL-07).
"""

import json
import os
import ssl
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

from answer_setup import (
    drafts_cost,
    most_for_an_answer,
    read_floor,
    search_cost,
    usual_for_an_answer,
)
from certificates import trusted_certificates
from cloudflare_account import ask_account, open_connection
from eval_search import DATA, Remembering
from local_postgres import check_pgvector, local_postgres, new_database
from niyam_answers.answer import Answered, Answerer
from niyam_answers.chat import CHECKER_MODEL, WRITER_MODEL, ModelFailedError, Usage
from niyam_answers.prompts import PROMPTS
from niyam_answers.writer import Request, Writer, write_unchecked
from niyam_api.migrate import upgrade
from niyam_api.workers_ai import FREE_NEURONS_A_DAY, CallsStoppedError, WorkersAi
from niyam_core.canonical import sha256_of
from niyam_core.clock import Clock, SystemClock
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_corpus.originals import Originals
from niyam_corpus.pages import RELEASED
from niyam_corpus.release import ReleaseError, assemble
from niyam_corpus.releases import Releases
from niyam_evals.answer_scores import (
    entity_of,
    floor_of,
    plain_passages,
    read_test,
    score_answer,
    score_plain,
)
from niyam_evals.baselines import Baselines, System
from niyam_evals.questions import Question, Split, labels_sha256, read_rules
from niyam_evals.scoring import Answer, Outcome, Report, Verdict, score
from niyam_evals.search_scores import QuestionsError, check_gold, read_development
from niyam_retrieval.corpus import SearchError, in_force
from niyam_retrieval.index import Prepared, prepare
from niyam_retrieval.models import RERANKER
from niyam_retrieval.search import Search
from niyam_retrieval.vectors import VectorStore
from private_errors import PrivateErrors, SafeError
from private_input import require_terminal
from processes import stop_cleanly_on_signals
from secrets_file import REPOSITORY

FULL, PLAIN = "full system", "plain RAG"
MEANING = {
    FULL: "R4 with the filter, the floor, the writer, the verifier and the support check",
    PLAIN: "R1 with the same writer: no filter, no floor, no verifier and no support check",
}
CODE_AND_RESULTS = ("apps", "packages", "config", "evals", "results")
RULE = "the highest value that refuses no answerable development question (ADR 0006)"


@dataclass(frozen=True)
class Places:
    """Where everything is in the repository."""

    root: Path = REPOSITORY

    @property
    def evals(self) -> Path:
        """The exported questions."""
        return self.root / "evals" / "v0.1"

    @property
    def floor(self) -> Path:
        """The fixed floor."""
        return self.root / "config" / "answers-v0.1.json"

    @property
    def results(self) -> Path:
        """The folder of the results."""
        return self.root / "results" / "v0.1"

    @property
    def log(self) -> Path:
        """Every run on the test questions."""
        return self.results / "test-runs.jsonl"


@dataclass
class Run:
    """What one system gave for the questions."""

    answers: list[Answer] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    reasons: dict[str, str] = field(default_factory=dict)
    """Why each refusal of the full system was one."""
    dropped: dict[str, int] = field(default_factory=dict)
    """How many claims and conditions were dropped for good, by question."""


@dataclass
class Measured:
    """Both systems, and the floor."""

    floor: float
    best: dict[str, float | None]
    runs: dict[str, Run]


def git(root: Path, *arguments: str) -> str:
    """Return what git says, or nothing if it fails."""
    done = subprocess.run(  # noqa: S603
        ["git", "-C", str(root), *arguments],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return done.stdout.strip() if done.returncode == 0 else ""


def check_test_may_run(places: Places, questions: Sequence[Question]) -> str:
    """Return the commit, or refuse. The labels' hash and the floor must be in it (EVL-07)."""
    commit = git(places.root, "rev-parse", "HEAD")
    if not commit:
        raise SafeError("git doesn't say which commit this is.")
    kept = git(places.root, "show", "HEAD:evals/v0.1/manifest.json")
    try:
        committed = json.loads(kept)["test_labels_sha256"]
    except (ValueError, KeyError, TypeError):
        committed = ""
    if committed != labels_sha256(questions):
        raise SafeError("The hash of these test labels isn't committed. Commit manifest.json first")
    if not git(places.root, "show", f"HEAD:{places.floor.relative_to(places.root)}"):
        raise SafeError(
            "The floor isn't fixed. Run SPLIT=development, and commit config/answers-v0.1.json"
        )
    if has_changes(places.root):
        raise SafeError("Something isn't committed. A test run must be of one exact commit")
    return commit


def has_changes(root: Path) -> bool:
    """Say whether a tracked file differs from the commit, or a new file isn't in it."""
    changed = git(root, "status", "--porcelain", "--untracked-files=no")
    new = git(root, "ls-files", "--others", "--exclude-standard", "--", *CODE_AND_RESULTS)
    return bool(changed or new)


def log_run(places: Places, clock: Clock, **what: object) -> None:
    """Add a line to the log. Nothing is ever taken out of it."""
    places.log.parent.mkdir(parents=True, exist_ok=True)
    with places.log.open("a") as log:
        log.write(json.dumps({"at": clock.now().isoformat(), **what}) + "\n")


def runs_so_far(places: Places) -> int:
    """Count the test runs that were started."""
    if not places.log.exists():
        return 0
    lines = [json.loads(line) for line in places.log.read_text().splitlines()]
    return sum(one["event"] == "started" for one in lines)


def estimate(count: int) -> tuple[float, float]:
    """Return the usual and the most neurons: the two systems, each once for every question."""
    plain_usual = usual_for_an_answer() / 2
    return (
        count * (usual_for_an_answer() + plain_usual),
        count * (most_for_an_answer() + drafts_cost() + search_cost()),
    )


def measure(
    search: Search,
    baselines: Baselines,
    questions: Sequence[Question],
    service: WorkersAi,
    fixed: float | None,
) -> Measured:
    """Find the floor if it isn't fixed, and answer every question with both systems."""
    best = {
        one.question_id: search.find(one.question, entity_of(one), one.as_of).best_score
        for one in questions
    }
    floor = floor_of(questions, best) if fixed is None else fixed
    answerer = Answerer(search, service, floor)
    writer = Writer(service)
    full, plain = Run(), Run()
    for one in questions:
        # The question names its type of institution, as if the person had confirmed it.
        result = answerer.answer(one.question, one.entity_type, one.as_of, is_confirmed=True)
        if isinstance(result, Answered):
            full.answers.append(score_answer(one, result))
            _add(full.usage, result.usage)
            if result.reason:
                full.reasons[one.question_id] = result.reason.value
            if gone := sum(drop.draft == 2 for drop in result.dropped):
                full.dropped[one.question_id] = gone
        else:
            full.answers.append(Answer(question_id=one.question_id, outcome=Outcome.REFUSED))
            full.reasons[one.question_id] = f"stopped: {result.problem.value}"

        scope = in_force(search.corpus, entity_of(one), one.as_of)
        hits = baselines.run(System.R1, one.question, scope)
        passages = plain_passages(hits, search.corpus)
        request = Request(one.question, entity_of(one), one.as_of, passages)
        try:
            draft = write_unchecked(writer, request, plain.usage)
        except ModelFailedError:
            draft = None
        plain.answers.append(score_plain(one, draft, hits, search.corpus))
        print(f"  {one.question_id}: done", flush=True)
    return Measured(floor, best, {FULL: full, PLAIN: plain})


def _add(total: Usage, one: Usage) -> None:
    total.calls += one.calls
    total.tokens_in += one.tokens_in
    total.tokens_out += one.tokens_out
    total.neurons += one.neurons


def _on_a_new_database(
    server: URL,
    prepared: Prepared,
    store: VectorStore,
    questions: Sequence[Question],
    service: WorkersAi,
    fixed: float | None,
    clock: Clock,
) -> Measured:
    try:
        check_pgvector(server)
    except RuntimeError as error:
        raise SafeError(str(error)) from None
    with new_database(server) as urls:
        upgrade(urls.owner)
        engine = create_engine(urls.owner, poolclass=NullPool)
        try:
            content = prepared.with_vectors(EMBEDDING_MODEL, store)
            release = Releases(engine, clock).build(lambda: content)
            # The floor needs each search once before the answers do. Only searches are remembered.
            remembering = Remembering(service)
            search = Search(engine, release, EMBEDDING_MODEL, remembering)
            check_gold(questions, search.corpus)
            plain = store.all_of(EMBEDDING_MODEL, [one.plain for one in search.corpus.pieces])
            baselines = Baselines(search.corpus, plain, remembering)
            return measure(search, baselines, questions, service, fixed)
        except (CallsStoppedError, SearchError, QuestionsError, ReleaseError) as error:
            raise SafeError(str(error)) from None
        finally:
            engine.dispose()


def results(
    split: Split,
    questions: Sequence[Question],
    prepared: Prepared,
    measured: Measured,
    scored: Mapping[str, tuple[Report, list[Verdict]]],
    commit: str,
    clock: Clock,
    *,
    is_changed: bool,
) -> dict[str, object]:
    """Return counts and IDs. No words of a question, an answer or RBI are in it."""
    return {
        "measured_at": clock.now().isoformat(),
        "commit": commit,
        "has_uncommitted_changes": is_changed,
        "questions": {
            "set": f"v0.1, {split.value} only",
            "count": len(questions),
            "sha256": labels_sha256(questions),
        },
        "corpus": {
            "sources": prepared.content.manifest["sources"],
            "pieces": len(prepared.pieces),
            "pieces_sha256": pieces_sha256(prepared),
        },
        "models": {
            "embedding": EMBEDDING_MODEL,
            "reranker": RERANKER,
            "writer": WRITER_MODEL,
            "checker": CHECKER_MODEL,
        },
        "prompts": {one.name: one.sha256 for one in PROMPTS},
        "floor": measured.floor,
        "best_scores": measured.best,
        "systems": {
            name: _system(measured.runs[name], *scored[name], meaning=meaning)
            for name, meaning in MEANING.items()
        },
    }


def _system(
    run: Run, report: Report, verdicts: Sequence[Verdict], *, meaning: str
) -> dict[str, object]:
    def named(is_in: Callable[[Verdict], bool]) -> list[str]:
        return [one.question.question_id for one in verdicts if is_in(one)]

    return {
        "meaning": meaning,
        "strictly_right": str(report.strict_accuracy),
        "strictly_right_by_family": {
            family: str(count) for family, count in report.strict_by_family.items()
        },
        "right_paragraph_in_first_8": str(report.paragraph_found),
        "answers_with_a_wrong_type_of_institution": str(report.wrong_entity),
        "answers_with_a_wrong_date": str(report.wrong_date),
        "refused_of_those_to_refuse": str(report.refusal_recall),
        "refused_of_those_with_an_answer": str(report.false_refusals),
        "failed": str(report.failed),
        "right": named(lambda one: one.is_right),
        "wrong": named(lambda one: not one.is_right),
        "refused": named(lambda one: one.outcome is Outcome.REFUSED),
        "no_usable_output": named(lambda one: one.outcome is Outcome.FAILED),
        "reasons_to_refuse": run.reasons,
        "dropped_after_the_last_draft": run.dropped,
        "language_models": {
            "calls": run.usage.calls,
            "tokens_in": run.usage.tokens_in,
            "tokens_out": run.usage.tokens_out,
            "neurons_estimated": round(run.usage.neurons, 1),
        },
    }


def pieces_sha256(prepared: Prepared) -> str:
    """Name the exact pieces. A floor for other pieces means nothing."""
    return sha256_of(sorted(piece.sha256 for piece in prepared.pieces))


def _write(file: Path, content: object, secrets: Sequence[str]) -> None:
    text = json.dumps(content, indent=2) + "\n"
    if any(secret in text for secret in secrets):
        raise SafeError("The results held the account ID or the token.")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def main(
    environment: Mapping[str, str],
    data: Path = DATA,
    places: Places | None = None,
    ask: Callable[[str], str] = input,
    postgres: Callable[[], AbstractContextManager[URL]] = local_postgres,
    clock: Clock | None = None,
) -> int:
    """Run in a terminal, or refuse."""
    clock, places = clock or SystemClock(), places or Places()
    with PrivateErrors(lambda: "No results were written."):
        require_terminal()
        try:
            split = Split(environment.get("SPLIT", ""))
        except ValueError:
            raise SafeError("Give SPLIT=development or SPLIT=test") from None
        is_test = split is Split.TEST
        try:
            questions = read_test(places.evals) if is_test else read_development(places.evals)
            commit = (
                check_test_may_run(places, questions)
                if is_test
                else git(places.root, "rev-parse", "HEAD")
            )
            # A test run has just been refused if there are any.
            is_changed = not is_test and has_changes(places.root)
            store = VectorStore(data / "vectors")
            prepared = prepare(assemble(Originals(data / "originals"), RELEASED))
            if store.missing(EMBEDDING_MODEL, [piece.plain for piece in prepared.pieces]):
                raise SafeError("Some pieces have no vector. Use make embed")
            rules = read_rules(prepared.content.versions)
        except (QuestionsError, ReleaseError) as error:
            raise SafeError(str(error)) from None
        fixed = _fixed_floor(places, prepared, is_test=is_test)
        usual, most = estimate(len(questions))
        print(f"{len(questions)} {split.value} questions, 2 systems. Usually about {usual:,.0f}")
        print(f"neurons, and {most:,.0f} at most. {FREE_NEURONS_A_DAY:,} a day are free.")
        if is_test:
            print(f"This is test run {runs_so_far(places) + 1}. It is logged, even if it fails.")
        if ask("Type yes to start, or anything else to stop: ").strip() != "yes":
            print("Nothing was sent.")
            return 1
        context = ssl.create_default_context(cafile=trusted_certificates())
        account, token = ask_account()
        service = WorkersAi(account, token, partial(open_connection, context), most + 1)
        file = places.results / "answers-development.json"
        run = runs_so_far(places) + 1
        if is_test:
            file = places.results / f"answers-test-{run}.json"
            labels = labels_sha256(questions)
            log_run(
                places, clock, run=run, event="started", commit=commit, test_labels_sha256=labels
            )
        try:
            with postgres() as server:
                measured = _on_a_new_database(
                    server, prepared, store, questions, service, fixed, clock
                )
            scored = {
                name: score(questions, one.answers, rules) for name, one in measured.runs.items()
            }
            _write(
                file,
                results(
                    split,
                    questions,
                    prepared,
                    measured,
                    scored,
                    commit,
                    clock,
                    is_changed=is_changed,
                ),
                (account, token),
            )
        except BaseException:
            if is_test:
                log_run(places, clock, run=run, event="stopped without results", commit=commit)
            raise
        if is_test:
            log_run(places, clock, run=run, event="finished", commit=commit, results=file.name)
        elif fixed is None:
            _write(places.floor, _floor_config(measured.floor, questions, prepared), ())
    _show(scored, has_reasons=not is_test)
    print(f"\nThe floor is {measured.floor}. About {service.neurons:,.0f} neurons were used.")
    print(f"Results: {file.relative_to(places.root)}. Commit them", end="")
    print(" and results/v0.1/test-runs.jsonl." if is_test else " and config/answers-v0.1.json.")
    return 0


def _fixed_floor(places: Places, prepared: Prepared, *, is_test: bool) -> float | None:
    """Return the floor if it can't change any more, or None if this run sets it."""
    if not is_test and not runs_so_far(places):
        return None
    floor = read_floor(places.floor)
    if floor is None:
        raise SafeError("The floor isn't fixed. Run SPLIT=development first")
    if floor.pieces_sha256 != pieces_sha256(prepared):
        raise SafeError("The floor was measured with other pieces of the rules.")
    if not is_test:
        print("A test run was started before, so the floor stays as it is.")
    return floor.value


def _floor_config(
    floor: float, questions: Sequence[Question], prepared: Prepared
) -> dict[str, object]:
    return {
        "floor": floor,
        "rule": RULE,
        "embedding_model": EMBEDDING_MODEL,
        "reranker": RERANKER,
        "pieces_sha256": pieces_sha256(prepared),
        "development_questions_sha256": labels_sha256(questions),
    }


def _show(scored: Mapping[str, tuple[Report, list[Verdict]]], *, has_reasons: bool) -> None:
    """Print the counts. For the test questions, nothing says why one is wrong."""
    for name, (report, verdicts) in scored.items():
        print(f"\n{name.upper()}: {MEANING[name]}\n{report}")
        for one in verdicts:
            if has_reasons and one.problems:
                print(f"  {one.question.question_id}: {'; '.join(one.problems)}")


if __name__ == "__main__":
    stop_cleanly_on_signals()
    sys.exit(main(os.environ))
