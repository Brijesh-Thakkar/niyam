"""Tests for the test set itself (ANS-13): its size, its rows, and that nothing in it is real."""

from collections import Counter

from niyam_core.entities import ENTITIES
from verifier_set import ROWS, cases, invented_corpus


def test_it_has_enough_answers_for_every_row() -> None:
    broken = Counter(case.row for case in cases() if case.is_broken)
    correct = Counter(case.row for case in cases() if not case.is_broken)

    assert broken.total() >= 150
    assert correct.total() >= 50
    assert min(broken[row] for row in ROWS) >= 20
    assert min(correct[row] for row in ROWS) >= 5


def test_every_rule_is_about_a_library_and_not_a_bank() -> None:
    corpus = invented_corpus()

    assert not corpus.entities & set(ENTITIES)
    for part in corpus.parts.values():
        words = part.text.casefold()
        assert not any(word in words for word in ("bank", "nbfc", "customer", "reserve")), words
