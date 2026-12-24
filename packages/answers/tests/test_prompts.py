"""Tests for the prompts. A changed prompt needs a new file and a new hash (PRD 7.5)."""

from niyam_answers.draft import MOST_CLAIMS, MOST_CONDITIONS, MOST_WORDS
from niyam_answers.prompts import PROMPTS, WRITER

HASHES = {
    "checker-v1": "674e7ab50db558b45c929a82422176d0a074746b856e8e2a57a96e655a251bd4",
    "writer-retry-v1": "238612bb779d893eacc72930d3e327218654137ae4b19c66953a6e9c4e32e346",
    "writer-v1": "95210e38db6e1a7f6cfc4e6b149c2c23b62ba0c6c1528b37d70cab3b2f95ad49",
}


def test_no_prompt_changes_without_a_new_version() -> None:
    assert {one.name: one.sha256 for one in PROMPTS} == HASHES


def test_the_writer_is_told_the_limits_that_code_checks() -> None:
    assert f"at most {MOST_CLAIMS} plain sentences of at most {MOST_WORDS} words" in WRITER.text
    assert f"at most {MOST_CONDITIONS} exceptions" in WRITER.text
