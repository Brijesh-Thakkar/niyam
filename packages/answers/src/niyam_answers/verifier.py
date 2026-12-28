"""The verifier: the table of PRD 7.6 in code. No model decides anything here.

Every claim has to pass every row. The paragraphs go through the filter for the type of institution
and the date again, whatever the search gave.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from niyam_answers.draft import MOST_WORDS, Draft, DraftClaim
from niyam_answers.duty import wrong_duties
from niyam_answers.exact import Span, find
from niyam_answers.exceptions import missing_exceptions
from niyam_answers.rule_text import (
    around,
    introductions,
    narrowest,
    not_in_force,
    sentences,
)
from niyam_answers.stated_values import values_not_in
from niyam_retrieval.corpus import Corpus, Part, Scope, in_force


class Row(StrEnum):
    """The rows of the table, and the limit on words (PRD 7.5)."""

    ID = "id"
    QUOTE = "quote"
    SCOPE = "scope"
    NUMBERS = "numbers"
    DUTY = "duty"
    EXCEPTIONS = "exceptions"
    LENGTH = "length"


@dataclass(frozen=True)
class Failure:
    """One check that failed, with the exact reason for the writer."""

    row: Row
    reason: str


@dataclass(frozen=True)
class Passage:
    """A paragraph as the writer sees it."""

    paragraph_id: str
    version: int
    headings: tuple[str, ...]
    text: str

    @property
    def label(self) -> str:
        """The name that the writer has to copy."""
        return f"{self.paragraph_id}@v{self.version}"


@dataclass(frozen=True)
class Citation:
    """A place in the stored text of a paragraph."""

    part: Part
    span: Span

    @property
    def words(self) -> str:
        """RBI's words, from the database and never from the model (ANS-12)."""
        return self.span.of(self.part.text)


@dataclass(frozen=True)
class CheckedClaim:
    """A claim with the result of every check."""

    text: str
    is_essential: bool
    citations: tuple[Citation, ...]
    failures: tuple[Failure, ...]


@dataclass(frozen=True)
class Checked:
    """A whole answer after the verifier."""

    claims: tuple[CheckedClaim, ...]
    conditions: tuple[str, ...]
    """Those that passed."""
    wrong_conditions: tuple[tuple[str, Failure], ...]

    @property
    def is_good(self) -> bool:
        """Say whether nothing failed."""
        return not self.wrong_conditions and not any(one.failures for one in self.claims)


class Verifier:
    """Checks answers for one type of institution on one day."""

    def __init__(self, corpus: Corpus, entity: str, day: date) -> None:
        """Run the filter again. The scope of the search isn't trusted."""
        self._scope: Scope = in_force(corpus, entity, day)
        self._parts = {(part.paragraph_id, part.version): part for part in corpus.parts.values()}

    def check(self, draft: Draft, passages: Sequence[Passage]) -> Checked:
        """Check every claim and every condition."""
        given = {passage.label: passage for passage in passages}
        quotes = [self._quote(one.paragraph_id, one.text, given) for one in draft.quotes]
        cited = [self._cited(claim, quotes) for claim in draft.claims]
        rules = [
            (text, "")
            for citations, _ in cited
            for one in citations
            for text in self.surroundings(one)
        ]
        conditions, wrong = [], []
        for condition in draft.conditions:
            if absent := values_not_in(condition, rules):
                reason = f"The condition says {_list(absent)}, but the quoted paragraphs don't."
                wrong.append((condition, Failure(Row.NUMBERS, reason)))
            else:
                conditions.append(condition)
        claims = []
        for claim, (citations, failures) in zip(draft.claims, cited, strict=True):
            if not failures:
                failures = self._content(claim.text, citations, conditions)
            if len(claim.text.split()) > MOST_WORDS:
                reason = f"The claim has more than {MOST_WORDS} words."
                failures = [*failures, Failure(Row.LENGTH, reason)]
            claims.append(
                CheckedClaim(claim.text, claim.essential, tuple(citations), tuple(failures))
            )
        return Checked(tuple(claims), tuple(conditions), tuple(wrong))

    def exceptions(
        self, claim: str, citations: Sequence[Citation], conditions: Sequence[str]
    ) -> list[Failure]:
        """Look for exceptions that neither the claim nor the conditions mention."""
        answer = "\n".join((claim, *conditions))
        found = dict.fromkeys(
            (part.paragraph_id, words)
            for one in citations
            for part, text in around(self._scope, one.part, one.span)
            for words in missing_exceptions(text, answer)
        )
        return [
            Failure(
                Row.EXCEPTIONS,
                f'{name} has the exception "{words[:300]}". Neither the claim nor "conditions"'
                " mentions it.",
            )
            for name, words in found
        ]

    def introduction(self, citation: Citation) -> str:
        """Return the words that introduce a quote in the rule, or nothing."""
        leads = introductions(self._scope, citation.part, citation.span)
        return "\n".join(reversed(list(dict.fromkeys(leads))))

    def surroundings(self, citation: Citation) -> list[str]:
        """Return the words of the quoted part, and those of the parts around it."""
        return [text for _, text in around(self._scope, citation.part, citation.span)]

    def _quote(
        self, label: str, words: str, given: Mapping[str, Passage]
    ) -> tuple[Citation | None, Failure | None]:
        """Check the first three rows for one quote."""
        passage = given.get(label)
        if passage is None:
            reason = f'There is no paragraph "{label[:100]}" among those that you were given.'
            return None, Failure(Row.ID, reason)
        part = self._parts.get((passage.paragraph_id, passage.version))
        span = find(words, part.text) if part else None
        if part is None or span is None or find(words, passage.text) is None:
            reason = f'"{words[:300]}" isn\'t an exact part of {label}.'
            return None, Failure(Row.QUOTE, reason)
        if self._scope.parts.get(part.paragraph_id) != part or any(
            one.start < span.end and span.start < one.end for one in not_in_force(self._scope, part)
        ):
            reason = f"{label} isn't in force for this type of institution on this date."
            return None, Failure(Row.SCOPE, reason)
        return Citation(*narrowest(self._scope, part, span)), None

    def _cited(
        self, claim: DraftClaim, quotes: Sequence[tuple[Citation | None, Failure | None]]
    ) -> tuple[list[Citation], list[Failure]]:
        places = dict.fromkeys(claim.quote_indexes)
        if not places or not all(0 <= place < len(quotes) for place in places):
            return [], [Failure(Row.ID, "The claim doesn't point to a quote that exists.")]
        chosen = [quotes[place] for place in places]
        return (
            [citation for citation, _ in chosen if citation],
            [failure for _, failure in chosen if failure],
        )

    def _content(
        self, claim: str, citations: Sequence[Citation], conditions: Sequence[str]
    ) -> list[Failure]:
        """Check the last three rows for one claim."""
        failures = []
        sentence = [sentences(one.part.text, one.span) for one in citations]
        quotes = [
            (one.words, _before(whole, one.words))
            for one, whole in zip(citations, sentence, strict=True)
        ]
        if absent := values_not_in(claim, quotes):
            reason = f"The claim says {_list(absent)}, but its quotes don't."
            failures.append(Failure(Row.NUMBERS, reason))
        leads = [
            lead for one in citations for lead in introductions(self._scope, one.part, one.span)
        ]
        for said, rule in wrong_duties(claim, sentence, leads):
            reason = f'The claim says "{said}", but the rule says "{rule}" for this.'
            failures.append(Failure(Row.DUTY, reason))
        return failures + self.exceptions(claim, citations, conditions)


def _before(sentence: str, words: str) -> str:
    """Return the words of a sentence before a quote. "More than" can follow a "not"."""
    return sentence.partition(words)[0] if words in sentence else ""


def _list(words: Sequence[str]) -> str:
    return " and ".join(f'"{one}"' for one in words)
