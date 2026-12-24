"""Tests for the verifier (ANS-10, ANS-12, ANS-13). Every rule is invented."""

from dataclasses import replace
from datetime import date

import pytest

from niyam_answers.draft import Draft
from niyam_answers.verifier import Checked, Passage, Row, Verifier
from niyam_corpus.dates import Basis, BasisKind, Dates
from niyam_retrieval.corpus import SearchError, in_force
from verifier_set import ENTITIES, invented_corpus

DAY = date(2027, 1, 5)
TOWN = ENTITIES["town"]
CORPUS = invented_corpus()


def check(quotes: list[tuple[str, str]], *claims: str, conditions: tuple[str, ...] = ()) -> Checked:
    scope = in_force(CORPUS, TOWN, DAY)
    passages = [
        Passage(one.paragraph_id, one.version, one.headings, one.text)
        for one in scope.parts.values()
    ]
    draft = Draft.model_validate(
        {
            "quotes": [
                {"paragraph_id": f"town-2025/{name}", "text": words} for name, words in quotes
            ],
            "claims": [
                {"text": one, "quote_indexes": list(range(len(quotes))), "essential": True}
                for one in claims
            ],
            "conditions": list(conditions),
            "missing": None,
        }
    )
    return Verifier(CORPUS, TOWN, DAY).check(draft, passages)


REPAIR = [("4(3)@v1", "repair a damaged book within 15 working days")]


def test_a_good_claim_keeps_the_words_of_the_database() -> None:
    checked = check([("23@v1", 'The library\'s "quiet  hour"')], "The library has a quiet hour.")
    (citation,) = checked.claims[0].citations

    assert checked.is_good
    assert citation.words == (
        "The library\N{RIGHT SINGLE QUOTATION MARK}s \N{LEFT DOUBLE QUOTATION MARK}quiet hour"
        "\N{RIGHT DOUBLE QUOTATION MARK}"
    )


def test_a_quote_from_a_whole_paragraph_cites_the_smallest_part() -> None:
    checked = check([("4@v1", "keep a copy of the letter")], "A library must keep a copy.")

    assert checked.is_good
    assert checked.claims[0].citations[0].part.paragraph_id == "town-2025/4(2)"


def test_a_condition_can_name_the_exception() -> None:
    claim = "A library must repair a damaged book within 15 working days."

    assert check(REPAIR, claim, conditions=("Not if the owner asks for it back.",)).is_good
    (failure,) = check(REPAIR, claim).claims[0].failures
    assert failure.row is Row.EXCEPTIONS
    assert "unless its owner asks for it back" in failure.reason


def test_a_condition_with_a_wrong_number_is_dropped_and_mentions_nothing() -> None:
    claim = "A library must repair a damaged book within 15 working days."
    checked = check(REPAIR, claim, conditions=("Not if its owner asks it back in 3 days.",))

    assert checked.conditions == ()
    assert checked.wrong_conditions[0][1].row is Row.NUMBERS
    assert [one.row for one in checked.claims[0].failures] == [Row.EXCEPTIONS]


def test_a_long_claim_fails() -> None:
    checked = check([("3@v1", "A library shall keep")], "A library must keep " + "very " * 40)

    assert [one.row for one in checked.claims[0].failures] == [Row.LENGTH]


def test_one_bad_claim_does_not_touch_another() -> None:
    checked = check([("2@v1", "not more than twelve books")], "At most 12.", "At most 13.")

    assert [bool(one.failures) for one in checked.claims] == [False, True]
    assert not checked.is_good


def test_a_quote_from_an_inner_part_that_starts_later_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claim, quote = "A library must keep a copy.", [("4@v1", "keep a copy of the letter")]
    assert check(quote, claim).is_good

    inner = next(one for one in CORPUS.parts.values() if one.paragraph_id == "town-2025/4(2)")
    later = replace(inner, dates=Dates(date(2030, 1, 1), Basis(BasisKind.STATED, ())))
    corpus = replace(CORPUS, parts={**CORPUS.parts, inner.sha256: later})
    monkeypatch.setitem(globals(), "CORPUS", corpus)

    assert [one.row for one in check(quote, claim).claims[0].failures] == [Row.SCOPE]


def test_an_unknown_type_of_institution_is_an_error() -> None:
    with pytest.raises(SearchError):
        Verifier(CORPUS, "Village Libraries", DAY)
