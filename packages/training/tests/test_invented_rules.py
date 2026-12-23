"""Tests for the invented training examples and check questions."""

import json
import re

import pytest

from niyam_training.answer_format import check
from niyam_training.invented_rules import (
    CHECK_KINDS,
    CHECK_LIBRARIES,
    TRAINING_KINDS,
    TRAINING_LIBRARIES,
    TRAINING_SHA256,
    Example,
    as_bytes,
    check_questions,
    sha256_of,
    training_examples,
)

TRAINING = training_examples()
CHECKS = check_questions()


def test_the_same_seed_gives_the_same_bytes() -> None:
    assert as_bytes(training_examples()) == as_bytes(TRAINING)
    assert as_bytes(check_questions()) == as_bytes(CHECKS)
    assert as_bytes(training_examples(seed=1)) != as_bytes(TRAINING)
    assert sha256_of(TRAINING) == TRAINING_SHA256


@pytest.mark.parametrize(("examples", "answerable", "missing"), [(TRAINING, 14, 6), (CHECKS, 4, 2)])
def test_the_mix_is_right(examples: list[Example], answerable: int, missing: int) -> None:
    refusals = [example.must_refuse for example in examples]

    assert (refusals.count(False), refusals.count(True)) == (answerable, missing)
    assert len({example.example_id for example in examples}) == len(examples)
    assert len({as_bytes([example]) for example in examples}) == len(examples)


@pytest.mark.parametrize("example", [*TRAINING, *CHECKS], ids=lambda example: example.example_id)
def test_every_answer_passes_the_check(example: Example) -> None:
    verdict = check(example.answer, example.paragraphs, must_refuse=example.must_refuse)

    assert verdict.good
    assert verdict.quotes_exact is not example.must_refuse
    for claim in json.loads(example.answer)["claims"]:
        assert len(claim["text"].split()) <= 40


@pytest.mark.parametrize("example", [*TRAINING, *CHECKS], ids=lambda example: example.example_id)
def test_a_rule_of_another_library_is_there_to_mislead(example: Example) -> None:
    kind = next(
        kind
        for kind in (*TRAINING_KINDS, *CHECK_KINDS)
        if kind.question.format(library=example.library) == example.question
    )
    same_kind = [text for text in example.paragraphs.values() if kind.extra in text]
    own = [text for text in same_kind if example.library in text]

    assert len(same_kind) - len(own) == 1
    assert len(own) == (0 if example.must_refuse else 1)
    # The two rules give different numbers, so the wrong one gives a wrong answer.
    numbers = [re.findall(r"\d+", text) for text in same_kind]
    assert len({tuple(found) for found in numbers}) == len(same_kind)


def test_no_check_question_rule_or_library_is_in_the_training() -> None:
    training = as_bytes(TRAINING).decode()

    assert not set(CHECK_LIBRARIES) & set(TRAINING_LIBRARIES)
    assert not set(CHECK_KINDS) & set(TRAINING_KINDS)
    for library in CHECK_LIBRARIES:
        assert library.removesuffix(" Library") not in training
        assert library.removesuffix(" Library").lower().replace(" ", "-") not in training
    for example in CHECKS:
        assert example.question not in training
        for paragraph_id, text in example.paragraphs.items():
            assert paragraph_id not in training
            assert text not in training
    for kind in CHECK_KINDS:
        for template in (kind.rule, kind.extra, kind.question, kind.claim, kind.topic):
            # The words between the blanks, so that another library or number doesn't hide a copy.
            for piece in re.split(r"\{\w+\}", template):
                assert len(piece.split()) < 3 or piece.strip(" .") not in training


def test_no_example_mentions_rbi_or_a_bank() -> None:
    everything = as_bytes([*TRAINING, *CHECKS]).decode()

    assert not re.search(r"\b(RBI|Reserve Bank|banks?|KYC|NBFC)\b", everything, re.IGNORECASE)
