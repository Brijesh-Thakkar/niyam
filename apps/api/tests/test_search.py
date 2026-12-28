"""Tests for the search in Postgres (RET-01 to RET-05, COR-15, COR-16). Every rule is invented."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import URL, Engine, create_engine

from fake_index import searchable
from fake_models import FakeModels
from invented_page import direction, marker, note, p
from local_postgres import check_pgvector, new_database
from niyam_api.migrate import upgrade
from niyam_core.clock import FixedClock
from niyam_core.embedding import BGE_M3, QWEN3
from niyam_corpus.dates import Status, status
from niyam_corpus.originals import Originals
from niyam_corpus.pages import PAGES
from niyam_corpus.release import assemble
from niyam_corpus.releases import Releases
from niyam_retrieval.corpus import Part, Scope, SearchError, in_force
from niyam_retrieval.models import RERANKER
from niyam_retrieval.search import KEPT, Evidence, Result, Search, Why
from niyam_retrieval.tokens import CONTEXT_LIMIT, QUESTION_LIMIT, at_most_tokens

NOW = datetime(2027, 1, 5, tzinfo=UTC)
BANKS, TOWN = "Commercial Banks", "Urban Co-operative Banks"
KYC, TOWN_KYC, OLD, NEW = "cb-kyc-2025", "ucb-kyc-2025", "cb-irac-2025", "cb-irac-2026"
TODAY, BEFORE, SWITCH = date(2027, 1, 5), date(2025, 5, 31), date(2027, 4, 1)
STARTS = "1. These Directions shall come into force with immediate effect."
LONG = "The librarian shall write the name of the reader in the register. "
RULES = (
    "2. In these Directions, unless the context otherwise requires:",
    '(1) "Late Book" means a book that comes back after its last day.',
    '(2) "Reader (RD)" means a person with a card.',
    "3. A reader may borrow {count} books.",
    f"(1) A late book costs a fee under paragraph 4 and clause (9) of paragraph 4. {LONG * 12}",
    f"(2) {LONG * 14}",
    "4. The fee is {fee} coins for a day.",
    "5. A lost card is replaced under paragraph 2 of the Cards Act.",
    f"6. {marker(1)}A shelf holds {{count}} atlases.",
)
LATER = note(1, "Inserted with effect from January 2, 2027 vide <a href='https://x'>Change</a>")
FROM_APRIL = "1. These Directions shall come into force with effect from April 1, 2027."
REPLACES = (
    "2. Banks shall continue to be governed by the Reserve Bank of India (Commercial Banks - Asset "
    "Classification) Directions, 2025 until the date of commencement of these Directions. On such "
    "commencement, the said Directions shall stand repealed."
)


def add(store: Originals, name: str, *texts: str, notes: str = "") -> None:
    kept = PAGES[name]
    body = p(*texts).replace("<p>2. In", "<p class='head'>B. Definitions</p><p>2. In")
    store.add_by_hand(kept, direction(kept.entity, kept.topic, name[-4:], body, notes=notes), NOW)


@pytest.fixture(scope="module")
def engine(postgres: URL, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    """A database with a release for each embedding model: 2027.01 and 2027.02."""
    folder = tmp_path_factory.mktemp("search")
    store = Originals(folder / "originals")
    for name, count, fee in ((KYC, "five", "10"), (TOWN_KYC, "three", "20")):
        texts = [text.format(count=count, fee=fee) for text in RULES]
        add(store, name, STARTS, *texts, notes=LATER)
    add(store, OLD, STARTS, "2. An old shelf holds nine atlases.")
    add(store, NEW, FROM_APRIL, REPLACES, "3. A new shelf holds ninety atlases.")
    content = assemble(store, [KYC, TOWN_KYC, OLD, NEW])
    check_pgvector(postgres)
    with new_database(postgres) as urls:
        upgrade(urls.owner)
        engine = create_engine(urls.owner)
        for model in (BGE_M3, QWEN3):
            made = searchable(content, model, folder / "vectors")
            Releases(engine, FixedClock(NOW)).build(lambda made=made: made)  # type: ignore[misc]
        yield engine
        engine.dispose()


@pytest.fixture(scope="module")
def search(engine: Engine) -> Search:
    return Search(engine, "2027.01", BGE_M3, FakeModels())


def found(result: Result, why: Why = Why.FOUND) -> list[str]:
    return [one.paragraph_id for one in result.evidence if one.why is why]


def test_each_type_of_institution_gets_its_own_rule(search: Search) -> None:
    question = "What is the fee for a day?"

    assert found(search.find(question, BANKS, TODAY))[0] == f"{KYC}/4"
    assert found(search.find(question, TOWN, TODAY))[0] == f"{TOWN_KYC}/4"


def test_a_split_paragraph_brings_its_parent_and_its_context(search: Search) -> None:
    result = search.find("What does a late book cost?", BANKS, TODAY)
    evidence = {one.paragraph_id: one for one in result.evidence}

    assert evidence[f"{KYC}/3(1)"].why is Why.FOUND
    assert f"{KYC}/3" in evidence
    assert evidence[f"{KYC}/3"].text == "3. A reader may borrow five books."
    assert f"{KYC}/4" in evidence
    assert any(f"{KYC}/2(1)" in one.covers for one in result.evidence)
    assert "clause (9) of paragraph 4" in result.unresolved
    assert sum(at_most_tokens(one.text) for one in result.evidence) <= CONTEXT_LIMIT


def test_a_reference_and_a_definition_are_added(search: Search) -> None:
    scope = in_force(search.corpus, BANKS, TODAY)
    result = search.with_context(scope, [scope.parts[f"{KYC}/3(1)"]])

    assert found(result) == [f"{KYC}/3(1)"]
    assert found(result, Why.PARENT) == [f"{KYC}/3"]
    assert found(result, Why.DEFINITION) == [f"{KYC}/2(1)", f"{KYC}/2(2)"]
    assert found(result, Why.REFERENCE) == [f"{KYC}/4"]
    assert result.unresolved == ("clause (9) of paragraph 4",)


def test_each_question_can_have_its_own_service(search: Search) -> None:
    models = FakeModels()
    own = search.with_service(models)

    assert own.corpus is search.corpus
    own.find("What is the fee for a day?", BANKS, TODAY)
    assert [model for model, _ in models.asked] == [BGE_M3, RERANKER]
    assert search.with_service(FakeModels(broken=BGE_M3)) is not search


def test_what_does_not_fit_is_named(search: Search, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("niyam_retrieval.search.CONTEXT_LIMIT", 5)
    scope = in_force(search.corpus, BANKS, TODAY)
    result = search.with_context(scope, [scope.parts[f"{KYC}/4"]])

    assert result.evidence == ()
    assert result.left_out == (f"{KYC}/4",)


def test_a_later_rule_gives_only_a_note(search: Search) -> None:
    before = search.find("How many atlases does an old shelf hold?", BANKS, TODAY)
    after = search.find("How many atlases does a new shelf hold?", BANKS, SWITCH)

    assert f"{OLD}/2" in found(before)
    assert not any("ninety" in one.text for one in before.evidence)
    notes = {change.paragraph_id: change.on for change in before.changes}
    assert notes[f"{OLD}/2"] == SWITCH
    assert f"{NEW}/3" in found(after)
    assert not any(one.paragraph_id.startswith(OLD) for one in after.evidence)
    assert after.changes == ()


def test_a_part_whose_earlier_text_is_unknown_is_never_evidence(search: Search) -> None:
    day = date(2027, 1, 1)
    part = next(one for one in search.corpus.parts.values() if one.paragraph_id == f"{KYC}/6")
    assert status(part.dates, day) is Status.UNKNOWN

    result = search.find("How many atlases does a shelf hold?", BANKS, day)

    assert f"{KYC}/6" not in [name for one in result.evidence for name in one.covers]
    assert f"{KYC}/6" in found(search.find("How many atlases, five?", BANKS, TODAY))


def test_the_words_of_a_part_that_starts_later_are_never_repeated(
    engine: Engine, search: Search, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Paragraph 3 repeats the text of 3(2). Here 3(2) starts only in April."""
    parts = {
        sha: replace(part, dates=replace(part.dates, valid_from=SWITCH))
        if part.paragraph_id == f"{KYC}/3(2)"
        else part
        for sha, part in search.corpus.parts.items()
    }
    corpus = replace(search.corpus, parts=parts)
    monkeypatch.setattr("niyam_retrieval.search.load_corpus", lambda *_: corpus)
    changed = Search(engine, "2027.01", BGE_M3, FakeModels())

    def shown(one: Search, day: date) -> list[str]:
        scope = in_force(one.corpus, BANKS, day)
        return [
            evidence.text for evidence in one._either(scope, scope.parts[f"{KYC}/3"], Why.FOUND)
        ]

    assert shown(search, TODAY)[0] == shown(changed, SWITCH)[0]
    assert "\n(2) " in shown(search, TODAY)[0]
    assert shown(changed, TODAY) == ["3. A reader may borrow five books."]


WORDS = ["fee", "late", "book", "reader", "atlas", "shelf", "card", "five", "ninety", "the"]
QUESTIONS = st.lists(st.sampled_from(WORDS), min_size=1, max_size=8).map(" ".join)
DAYS = st.sampled_from([BEFORE, date(2025, 6, 1), date(2027, 1, 1), TODAY, SWITCH])


@settings(max_examples=80, deadline=None)
@given(QUESTIONS, st.sampled_from([BANKS, TOWN]), DAYS)
def test_no_path_returns_another_type_or_date(
    search: Search, question: str, entity: str, day: date
) -> None:
    scope = in_force(search.corpus, entity, day)

    def is_right(part: Part) -> bool:
        return part.entity == entity and status(part.dates, day) is Status.IN_FORCE

    def is_allowed(one: Evidence) -> bool:
        """Also what a text repeats: every part that it covers, and no words of another."""
        parts = {(p.paragraph_id, p.version): p for p in search.corpus.parts.values()}
        return is_right(parts[one.paragraph_id, one.version]) and all(
            name in scope.parts and scope.parts[name].text in one.text for name in one.covers
        )

    by_vector = search.by_vector(scope, search.embed(question))
    by_words = search.by_words(scope, question)
    assert len(by_vector) == min(50, len(scope.places))
    for place in {*by_vector, *by_words}:
        assert is_right(search.corpus.parts[search.corpus.pieces[place].version_sha256])

    best = search.best(scope, question, by_vector)
    assert len(best) <= KEPT
    assert all(map(is_right, best))
    for part in scope.parts.values():
        evidence = Evidence(part.paragraph_id, part.version, part.text, (), Why.FOUND)
        assert all(map(is_right, search.parents(scope, part.paragraph_id)))
        assert all(map(is_right, search.definitions(scope, evidence)))
        assert all(map(is_right, search.references(scope, evidence)[0]))
    result = search.with_context(scope, best)
    assert all(map(is_allowed, result.evidence))
    assert all(change.on > day for change in result.changes)
    assert sum(at_most_tokens(one.text) for one in result.evidence) <= CONTEXT_LIMIT


def test_the_result_has_the_best_score_of_the_reranker(search: Search) -> None:
    near = search.find("What is the fee for a day?", BANKS, TODAY).best_score
    far = search.find("Who repairs the roof for a day?", BANKS, TODAY).best_score

    assert near is not None
    assert far is not None
    assert near > far
    scope = in_force(search.corpus, BANKS, TODAY)
    assert search.scored(scope, "fee", []) == ([], None)


def test_every_path_refuses_to_run_without_the_filter(search: Search) -> None:
    evidence = Evidence(f"{KYC}/4", 1, "x", (), Why.FOUND)
    nothing: Scope = None  # type: ignore[assignment]
    vector = search.embed("fee")

    for path in (
        lambda: search.by_vector(nothing, vector),
        lambda: search.by_words(nothing, "fee"),
        lambda: search.best(nothing, "fee", [0]),
        lambda: search.with_context(nothing, []),
        lambda: list(search.parents(nothing, f"{KYC}/4")),
        lambda: list(search.definitions(nothing, evidence)),
        lambda: search.references(nothing, evidence),
    ):
        with pytest.raises(TypeError, match="in_force"):
            path()


def test_a_piece_or_a_part_out_of_scope_is_refused(search: Search) -> None:
    scope = in_force(search.corpus, BANKS, TODAY)
    other = in_force(search.corpus, TOWN, TODAY)

    with pytest.raises(SearchError, match="piece is out of scope"):
        search.best(scope, "fee", other.places[:1])
    with pytest.raises(SearchError, match="paragraph is out of scope"):
        search.with_context(scope, [other.parts[f"{TOWN_KYC}/4"]])


@pytest.mark.parametrize("broken", [BGE_M3, RERANKER])
def test_if_a_model_fails_there_is_no_result(engine: Engine, broken: str) -> None:
    search = Search(engine, "2027.01", BGE_M3, FakeModels(broken=broken))

    with pytest.raises(SearchError, match="didn't work"):
        search.find("What is the fee?", BANKS, TODAY)


@pytest.mark.parametrize("question", ["", "  ", "word " * QUESTION_LIMIT])
def test_an_empty_or_long_question_is_refused(search: Search, question: str) -> None:
    with pytest.raises(SearchError, match="empty or too long"):
        search.find(question, BANKS, TODAY)


def test_nothing_in_force_gives_nothing(search: Search) -> None:
    assert search.find("What is the fee?", BANKS, BEFORE).evidence == ()
    assert search.by_words(in_force(search.corpus, BANKS, TODAY), "zebra") == []


def test_a_release_of_another_model_is_refused(engine: Engine) -> None:
    assert Search(engine, "2027.02", QWEN3, FakeModels()).corpus.model == QWEN3
    with pytest.raises(SearchError, match=f"was made with {QWEN3}, not {BGE_M3}"):
        Search(engine, "2027.02", BGE_M3, FakeModels())
    with pytest.raises(SearchError, match="no pieces"):
        Search(engine, "2027.03", BGE_M3, FakeModels())
