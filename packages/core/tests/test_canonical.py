"""Tests for canonical JSON."""

import hashlib

import pytest

from niyam_core.canonical import canonical_json, sha256_of


def test_equal_content_has_one_spelling() -> None:
    assert canonical_json({"b": [1, None], "a": "é"}) == '{"a":"é","b":[1,null]}'
    assert canonical_json({"a": 1, "b": 2}) == canonical_json({"b": 2, "a": 1})


def test_the_hash_is_of_the_utf8_text() -> None:
    assert sha256_of(["é"]) == hashlib.sha256('["é"]'.encode()).hexdigest()
    assert sha256_of([1, 2]) != sha256_of([2, 1])


def test_numbers_that_json_does_not_have_are_refused() -> None:
    with pytest.raises(ValueError, match="Out of range"):
        canonical_json(float("nan"))
