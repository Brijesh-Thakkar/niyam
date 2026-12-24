"""Tests for `make ask` with real Postgres, a fake Cloudflare and invented rules."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.pool import NullPool

import ask as command
import private_input
from fake_answering import ACCOUNT, ASKED, NOW, TOKEN, fill_data, quoting_chat
from fake_workers_ai import FakeCloudflare
from local_postgres import new_database
from niyam_api.migrate import upgrade
from niyam_core.clock import FixedClock
from niyam_core.embedding import EMBEDDING_MODEL
from niyam_corpus.releases import Releases
from niyam_retrieval.models import RERANKER
from niyam_retrieval.vectors import VectorStore
from private_errors import SafeError

type Run = Callable[..., tuple[int, str]]


@pytest.fixture(scope="module")
def engine(postgres: URL, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    """A database whose first release is live. The second one is only a candidate."""
    folder = tmp_path_factory.mktemp("data")
    content = fill_data(folder).with_vectors(EMBEDDING_MODEL, VectorStore(folder / "vectors"))
    with new_database(postgres) as urls:
        upgrade(urls.owner)
        engine = create_engine(urls.owner, poolclass=NullPool)
        releases = Releases(engine, FixedClock(NOW))
        name = releases.build(lambda: content)
        releases.approve(name, name)
        releases.publish(name)
        yield engine
        engine.dispose()


@pytest.fixture
def run(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> Run:
    def run(
        cloudflare: FakeCloudflare,
        *typed: str,
        floor: object = None,
        **environment: str,
    ) -> tuple[int, str]:
        file = tmp_path / "floor.json"
        if floor is not None:
            file.write_text(floor if isinstance(floor, str) else json.dumps(floor))

        @contextmanager
        def database() -> Iterator[Engine]:
            yield engine

        secrets = iter([ACCOUNT, TOKEN])
        answers = iter(typed or ("yes",))
        monkeypatch.setattr(command, "require_terminal", lambda: None)
        monkeypatch.setattr(private_input, "getpass", lambda _: next(secrets))
        monkeypatch.setattr(command, "open_connection", cloudflare.connect)
        given = {"ENTITY": "commercial_bank", "Q": ASKED, **environment}
        try:
            code = command.main(given, file, lambda _: next(answers), database, FixedClock(NOW))
        except SystemExit as end:
            code = int(end.code or 0)
        shown = "".join(capfd.readouterr())
        assert ACCOUNT not in shown
        assert TOKEN not in shown
        return code, shown

    return run


def kept(floor: float, model: str = EMBEDDING_MODEL) -> dict[str, object]:
    return {
        "floor": floor,
        "embedding_model": model,
        "reranker": RERANKER,
        "pieces_sha256": "0" * 64,
    }


def test_it_shows_the_answer_with_the_words_of_the_database(run: Run) -> None:
    cloudflare = FakeCloudflare(chat=quoting_chat)
    code, shown = run(cloudflare)

    assert code == 0, shown
    assert "ANSWERED, for Commercial Banks on 2027-01-05" in shown
    assert 'cb-kyc-2025/2@v1: "The fee for a late book is cb coins."' in shown
    assert "THE PARAGRAPHS, from the database" in shown
    assert "\n2. The fee for a late book is cb coins.\n" in shown
    assert "2 calls to the language models" in shown
    assert "2,000 tokens in and 200 out" in shown
    assert "The floor isn't fixed yet" in shown
    assert "neurons, with the search" in shown
    assert "not affiliated with RBI" in shown
    # The estimate comes before anything is sent.
    assert shown.index("at most") < shown.index("ANSWERED")


def test_it_shows_what_was_dropped_and_why(run: Run) -> None:
    code, shown = run(FakeCloudflare(chat=quoting_chat), Q=f"Invent! {ASKED}")

    assert code == 0
    assert "REFUSED" in shown
    assert "Niyam found no paragraph that proves an answer well enough." in shown
    assert "- The fee is 900 coins.\n  by the verifier, draft 1" in shown
    assert "by the verifier, draft 2" in shown
    assert 'The claim says "900' in shown
    assert "THE CLOSEST PARAGRAPHS, from the database" in shown


def test_below_the_floor_the_writer_is_not_asked(run: Run) -> None:
    cloudflare = FakeCloudflare(chat=quoting_chat)
    code, shown = run(cloudflare, floor=kept(5.0))

    assert code == 0
    assert "The rules that Niyam holds don't cover this." in shown
    assert "The floor isn't fixed" not in shown
    assert cloudflare.asked == [EMBEDDING_MODEL, RERANKER]


@pytest.mark.parametrize(
    ("floor", "message"),
    [("{", "can't be read"), ({"floor": 1}, "can't be read"), (kept(0.1, "x"), "other models")],
)
def test_a_floor_that_doesnt_fit_stops_it(run: Run, floor: object, message: str) -> None:
    cloudflare = FakeCloudflare()
    code, shown = run(cloudflare, floor=floor)

    assert (code, cloudflare.asked) == (1, [])
    assert message in shown


def test_it_asks_which_type_of_institution_is_meant(run: Run) -> None:
    named = "What is the fee for a late book at an urban co-operative bank?"
    code, shown = run(FakeCloudflare(chat=quoting_chat), "2", "yes", Q=named)
    assert code == 0, shown
    assert "1. Commercial Banks\n  2. Urban Co-operative Banks" in shown
    assert "ucb-kyc-2025/2@v1" in shown

    cloudflare = FakeCloudflare()
    code, shown = run(cloudflare, "", Q=named)
    assert (code, cloudflare.asked) == (1, [])
    assert "Nothing was sent." in shown


@pytest.mark.parametrize(
    ("environment", "message"),
    [
        ({"ENTITY": "bank"}, "Give ENTITY as one of: commercial_bank"),
        ({"DATE": "24.12.2026"}, "Give DATE like"),
        ({"Q": ""}, "Nothing was sent."),
        ({"Q": "Is ABCDE1234F fine?"}, "Nothing was sent."),
    ],
)
def test_a_wrong_request_sends_nothing(run: Run, environment: dict[str, str], message: str) -> None:
    cloudflare = FakeCloudflare()
    code, shown = run(cloudflare, **environment)

    assert (code, cloudflare.asked) == (1, [])
    assert message in shown
    assert "ABCDE1234F" not in shown


def test_without_a_yes_nothing_is_sent(run: Run) -> None:
    cloudflare = FakeCloudflare()
    code, shown = run(cloudflare, "no")

    assert (code, cloudflare.asked) == (1, [])
    assert "Nothing was sent." in shown


def test_an_error_at_cloudflare_is_a_failure(run: Run) -> None:
    code, shown = run(FakeCloudflare(works_for=2, chat=quoting_chat))

    assert code == 1
    assert "FAILED" in shown
    assert "didn't work: refused. This is no answer and no refusal." in shown


def test_without_a_live_release_it_says_what_to_do(
    postgres: URL,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    @contextmanager
    def database() -> Iterator[Engine]:
        with new_database(postgres) as urls:
            upgrade(urls.owner)
            yield create_engine(urls.owner, poolclass=NullPool)

    monkeypatch.setattr(command, "require_terminal", lambda: None)
    given = {"ENTITY": "nbfc", "Q": ASKED}
    with pytest.raises(SystemExit):
        command.main(given, tmp_path / "x", lambda _: "yes", database, FixedClock(NOW))
    assert "No release is live. Use make release-build" in capsys.readouterr().err


@pytest.mark.parametrize("is_open", [False, True])
def test_only_a_problem_with_the_server_itself_is_explained(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, is_open: bool
) -> None:
    @contextmanager
    def server(_: Path) -> Iterator[None]:
        if not is_open:
            raise RuntimeError("another command uses it")
        yield

    class Urls:
        owner = "postgresql+psycopg://nobody@/nowhere"

    monkeypatch.setattr(command, "kept_postgres", server)
    monkeypatch.setattr(command, "kept_database", lambda _: Urls)
    monkeypatch.setattr(command, "upgrade", lambda _: None)
    expected = RuntimeError if is_open else SafeError
    with pytest.raises(expected), command.open_release(tmp_path):
        raise RuntimeError("something else")
