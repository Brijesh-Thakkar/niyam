"""Tests for the calls to the models. A wrong answer always stops the search (RET-04)."""

from collections.abc import Mapping

import pytest

from fake_models import FakeModels, FakeReply, fake_vector
from niyam_core.embedding import BGE_M3, QWEN3
from niyam_corpus.pieces import pack_vector
from niyam_retrieval.corpus import SearchError
from niyam_retrieval.models import RERANKER, embed, rerank

GOOD = fake_vector("a book")


class Always:
    """Gives one result, whatever it is asked."""

    def __init__(self, result: object) -> None:
        self._result = result

    def run(self, model: str, body: Mapping[str, object]) -> FakeReply:
        return FakeReply(self._result)


def test_questions_and_documents_are_sent_as_each_model_wants() -> None:
    models = FakeModels()

    assert embed(models, BGE_M3, ["a book"]) == [pack_vector(GOOD)]
    embed(models, QWEN3, ["a book"])
    embed(models, QWEN3, ["a book"], is_question=True)

    assert [body for _, body in models.asked] == [
        {"text": ["a book"]},
        {"documents": ["a book"]},
        {"queries": ["a book"]},
    ]
    with pytest.raises(SearchError, match="isn't one of"):
        embed(models, "@cf/other", ["a book"])


@pytest.mark.parametrize(
    "result",
    [
        None,
        {},
        {"data": []},
        {"data": [GOOD, GOOD]},
        {"data": [GOOD[:-1]]},
        {"data": [[0.0] * 1024]},
        {"data": [["1"] * 1024]},
        {"data": [[float("nan")] * 1024]},
        {"data": [[1e9] * 1024]},
        {"data": ["text"]},
    ],
)
def test_a_wrong_vector_is_refused(result: object) -> None:
    with pytest.raises(SearchError):
        embed(Always(result), BGE_M3, ["a book"])


def test_scores_come_back_in_the_order_of_the_texts() -> None:
    first, second = rerank(FakeModels(), "a book", ["a shelf", "a book"])

    assert second > first
    assert rerank(Always(None), "a book", []) == []


@pytest.mark.parametrize(
    "response",
    [
        None,
        [],
        [{"id": 0, "score": 1.0}],
        [{"id": 0, "score": 1.0}, {"id": 0, "score": 1.0}],
        [{"id": 0, "score": 1.0}, {"id": 2, "score": 1.0}],
        [{"id": 0, "score": 1.0}, {"id": 1, "score": None}],
        [{"id": 0, "score": 1.0}, {"id": 1, "score": float("nan")}],
    ],
)
def test_a_missing_score_is_refused(response: object) -> None:
    with pytest.raises(SearchError, match="score for each text"):
        rerank(Always({"response": response}), "a book", ["one", "two"])


@pytest.mark.parametrize("model", [BGE_M3, RERANKER])
def test_a_failed_call_is_reported(model: str) -> None:
    models = FakeModels(broken=model)

    with pytest.raises(SearchError, match="didn't work: refused"):
        embed(models, BGE_M3, ["a"]) and rerank(models, "a", ["a"])
