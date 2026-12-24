"""Tests for the prompts. A changed prompt needs a new file and a new hash (PRD 7.5)."""

from niyam_answers.draft import MOST_CLAIMS, MOST_WORDS
from niyam_answers.prompts import PROMPTS, WRITER

HASHES = {
    "checker-v1": "674e7ab50db558b45c929a82422176d0a074746b856e8e2a57a96e655a251bd4",
    "writer-retry-v1": "54a8ddb37235f79fe0fa5152ee38ed5cc0e28ed8923e4e29cde09d6dfba4758e",
    "writer-v1": "16cce1d38bfb90da14c746e2028b567f66ac9d31cb495415fc07993c5f18a636",
}


def test_no_prompt_changes_without_a_new_version() -> None:
    assert {one.name: one.sha256 for one in PROMPTS} == HASHES


def test_the_writer_is_told_the_limits_that_code_checks() -> None:
    assert f"at most {MOST_CLAIMS} plain sentences of at most {MOST_WORDS} words" in WRITER.text
