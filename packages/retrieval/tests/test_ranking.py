"""Tests for BM25 and the merging of rankings."""

from niyam_retrieval.ranking import fuse, words


def test_words_are_equal_whatever_their_form() -> None:
    assert words("The KYC limit: 50,000.") == ["the", "kyc", "limit", "50000"]
    assert words("...") == []


def test_a_piece_in_both_rankings_wins() -> None:
    assert fuse([[1, 2, 3], [3, 4]], 10) == [3, 1, 2, 4]
    assert fuse([[1, 2], [2, 1]], 1) == [1]
    assert fuse([[], []], 5) == []


def test_the_score_is_reciprocal() -> None:
    # 1/61 + 1/63 is more than 2/62.
    assert fuse([[7, 5, 6], [6, 5, 7]], 3) == [6, 7, 5]
