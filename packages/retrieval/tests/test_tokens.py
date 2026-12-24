"""Tests for the upper limit of tokens (RET-02)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from niyam_retrieval.tokens import at_most_tokens


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("", 0),
        ("the", 1),
        ("bank", 2),
        ("verification", 4),
        ("KYC", 3),
        ("REs", 3),
        ("50,000", 6),
        ("(1) the", 5),
        ("\N{EM DASH}", 2),
        ("a\N{EM DASH}b", 3),
    ],
)
def test_the_count(text: str, count: int) -> None:
    assert at_most_tokens(text) == count


@given(st.text(max_size=80), st.text(max_size=80))
def test_no_sign_is_free_and_joined_texts_never_cost_more(one: str, other: str) -> None:
    together = at_most_tokens(f"{one}\n{other}")

    assert together == at_most_tokens(one) + at_most_tokens(other)
    assert bool(at_most_tokens(one)) == bool(one.strip())
