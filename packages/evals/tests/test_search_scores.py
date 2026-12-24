"""Tests for the counts and the choice of the embedding model (RET-03)."""

import pytest

from niyam_core.embedding import BGE_M3, QWEN3
from niyam_corpus.pages import PAGES, RELEASED
from niyam_evals.baselines import Hit, System
from niyam_evals.questions import Entity, entity_name
from niyam_evals.scoring import Count
from niyam_evals.search_scores import Tally, choose


def tallies(right: int, other_system: int = 0) -> dict[System, Tally]:
    def tally(count: int) -> Tally:
        names = tuple(f"q_{number:02}" for number in range(9))
        return Tally(names[:count], names[count:], Count(0, 72))

    return {System.R3: tally(other_system), System.R4: tally(right)}


@pytest.mark.parametrize(
    ("bge", "qwen", "chosen"), [(7, 6, BGE_M3), (6, 7, QWEN3), (6, 6, BGE_M3), (0, 0, BGE_M3)]
)
def test_the_most_right_paragraphs_win_and_bge_if_equal(bge: int, qwen: int, chosen: str) -> None:
    # R3 never decides.
    assert choose({BGE_M3: tallies(bge, 0), QWEN3: tallies(qwen, 9)}) == chosen
    assert choose({QWEN3: tallies(qwen, 9), BGE_M3: tallies(bge, 0)}) == chosen


def test_a_paragraph_is_found_by_its_name_or_inside_a_larger_one() -> None:
    hit = Hit("lib/2", 1, ("lib/2", "lib/2(1)"), "Libraries")

    assert hit.has("lib/2")
    assert hit.has("lib/2(1)")
    assert not hit.has("lib/2(3)")


def test_the_names_are_those_of_the_corpus() -> None:
    assert {entity_name(one) for one in Entity} == {PAGES[name].entity for name in RELEASED}
