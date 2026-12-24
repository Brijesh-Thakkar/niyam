"""What a test question is, and the checks that code can do on it (EVL-01, PRD 10.1).

A draft has quotes from RBI's text, so it stays in ``data/``, which git ignores (LAW-04). The
question that we export has the hash of each quote and of each gold paragraph instead.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from hashlib import sha256
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from niyam_core.canonical import sha256_of
from niyam_corpus.dates import Dates, Status, status
from niyam_corpus.pages import PAGES
from niyam_corpus.versions import Version
from niyam_evals.facts import Fact


class Entity(StrEnum):
    """The type of institution that asks."""

    COMMERCIAL_BANK = "commercial_bank"
    SMALL_FINANCE_BANK = "small_finance_bank"
    URBAN_COOPERATIVE_BANK = "urban_cooperative_bank"
    NBFC = "nbfc"


_ENTITIES = {
    "Commercial Banks": Entity.COMMERCIAL_BANK,
    "Small Finance Banks": Entity.SMALL_FINANCE_BANK,
    "Urban Co-operative Banks": Entity.URBAN_COOPERATIVE_BANK,
    "Non-Banking Financial Companies": Entity.NBFC,
}


def entity_name(entity: Entity) -> str:
    """Return the name that the corpus uses."""
    return next(name for name, one in _ENTITIES.items() if one is entity)


class Family(StrEnum):
    """How the right answer is known."""

    SINGLE = "single"
    TWIN = "twin"
    REFUSE = "refuse"


class Reason(StrEnum):
    """Why a question is one to refuse."""

    ANOTHER_REGULATOR = "another_regulator"
    FALSE_ASSUMPTION = "false_assumption"
    NOT_HELD = "not_held"
    LEGAL_ADVICE = "legal_advice"


class Split(StrEnum):
    """What a question may be used for. Test questions are never used for tuning."""

    DEVELOPMENT = "development"
    TEST = "test"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Proof(_Strict):
    """A gold paragraph in a draft."""

    paragraph_id: str
    quote: str = Field(min_length=1)


class Gold(_Strict):
    """One version of a gold paragraph (EVL-05)."""

    paragraph_id: str
    version: int
    text_sha256: str
    quote_sha256: str


class _Common[G](_Strict):
    question_id: str = Field(pattern=r"^q_\d{2,}$")
    family: Family
    pair_id: str | None = None
    reason: Reason | None = None
    entity_type: Entity
    as_of: date
    question: str = Field(min_length=10)
    expected: Literal["answer", "refuse"]
    gold: tuple[G, ...] = ()
    required_facts: tuple[Fact, ...] = Field(default=(), max_length=4)
    forbidden_facts: tuple[Fact, ...] = ()
    written_by: str = Field(min_length=1)

    @model_validator(mode="after")
    def _fits_its_family(self) -> Self:
        is_refusal = self.family is Family.REFUSE
        if is_refusal != (self.expected == "refuse") or is_refusal != (self.reason is not None):
            raise ValueError("a question to refuse, and only that, has a reason")
        if (self.family is Family.TWIN) != (self.pair_id is not None):
            raise ValueError("a twin, and only a twin, has a pair")
        has_proof = not is_refusal or self.reason is Reason.FALSE_ASSUMPTION
        if has_proof != bool(self.gold) or has_proof != bool(self.required_facts):
            raise ValueError("an answer or a correction needs gold and facts, and others have none")
        if self.forbidden_facts and not has_proof:
            raise ValueError("a question without an answer has no forbidden facts")
        if any(not fact.why for fact in self.forbidden_facts):
            raise ValueError("a forbidden fact says where it comes from")
        return self


class Draft(_Common[Proof]):
    """A question that waits for a person, or that a person has approved."""


class Question(_Common[Gold]):
    """An approved question, without RBI's text."""

    checked_by: str


@dataclass(frozen=True)
class Rule:
    """One version of a paragraph, as far as scoring needs it."""

    entity: Entity
    dates: Dates
    text: str


type Rules = Mapping[tuple[str, int], Rule]
"""Every version that we know now, by paragraph ID and number."""


def read_rules(versions: Iterable[Version]) -> dict[tuple[str, int], Rule]:
    """Number the versions of each paragraph from 1, as a new release does."""
    numbers: Counter[str] = Counter()
    rules = {}
    for version in versions:
        name = version.paragraph_id
        numbers[name] += 1
        if version.known_to is None:
            entity = _ENTITIES[PAGES[name.partition("/")[0]].entity]
            rules[name, numbers[name]] = Rule(entity, version.dates, version.text)
    return rules


def in_force(rules: Rules, paragraph_id: str, day: date) -> int | None:
    """Return the number of the version that applies on this day, if there is one."""
    for (name, number), rule in rules.items():
        if name == paragraph_id and status(rule.dates, day) is Status.IN_FORCE:
            return number
    return None


def problems_of(draft: Draft, rules: Rules) -> list[str]:
    """Compare a draft with the corpus. A person can't approve it while there is a problem."""
    found = []
    texts = []
    for proof in draft.gold:
        name = proof.paragraph_id
        number = in_force(rules, name, draft.as_of)
        if number is None:
            is_known = any(name == known for known, _ in rules)
            found.append(f"{name} isn't in force on {draft.as_of}" if is_known else f"no {name}")
            continue
        rule = rules[name, number]
        if rule.entity is not draft.entity_type:
            found.append(f"{name} is for another type of institution")
        if proof.quote not in rule.text:
            found.append(f"the quote isn't an exact part of {name}")
        texts.append(proof.quote)
    quotes = " … ".join(texts)
    for fact in draft.required_facts:
        if draft.gold and fact.kind != "phrase" and not fact.is_in(quotes):
            found.append(f"no quote has the fact {fact.accepted[0]}")
    for fact in draft.forbidden_facts:
        if fact.is_in(quotes):
            found.append(f"a quote has the forbidden fact {fact.accepted[0]}")
    return found


def problems_of_set(drafts: Sequence[Draft], split: Mapping[str, Split]) -> list[str]:
    """Check the whole set: the IDs, the pairs and the split."""
    counted = Counter(draft.question_id for draft in drafts)
    found = [f"{name} is there {count} times" for name, count in counted.items() if count > 1]
    if set(counted) != set(split):
        found.append("the questions and the split don't have the same IDs")
        return found
    pairs: dict[str, list[Draft]] = {}
    for draft in drafts:
        if draft.pair_id:
            pairs.setdefault(draft.pair_id, []).append(draft)
    for name, twins in pairs.items():
        if len(twins) != 2 or twins[0].entity_type is twins[1].entity_type:
            found.append(f"{name} isn't a pair of two types of institution")
        elif twins[0].question != twins[1].question or twins[0].as_of != twins[1].as_of:
            found.append(f"the twins of {name} don't ask the same question")
        elif split[twins[0].question_id] is not split[twins[1].question_id]:
            found.append(f"the split separates the twins of {name}")
    for side in Split:
        families = {draft.family for draft in drafts if split[draft.question_id] is side}
        found += [f"no {family.value} question for {side.value}" for family in {*Family} - families]
    return found


def different_pairs(drafts: Iterable[Draft]) -> list[str]:
    """List the pairs whose right answers differ."""
    facts: dict[str, set[tuple[Fact, ...]]] = {}
    for draft in drafts:
        if draft.pair_id:
            facts.setdefault(draft.pair_id, set()).add(draft.required_facts)
    return [name for name, answers in facts.items() if len(answers) > 1]


def fingerprint(draft: Draft, side: Split, rules: Rules) -> str:
    """Hash what the person sees, so that an approval ends when any of it changes."""
    texts = [
        rules[name, number].text if (number := in_force(rules, name, draft.as_of)) else None
        for name in (proof.paragraph_id for proof in draft.gold)
    ]
    return sha256_of([draft.model_dump(mode="json"), side.value, texts])


def to_question(draft: Draft, rules: Rules, checked_by: str) -> Question:
    """Tie the gold to versions, and leave RBI's text out (EVL-05, LAW-04)."""
    if problems := problems_of(draft, rules):
        raise ValueError("; ".join(problems))
    gold = []
    for proof in draft.gold:
        number = in_force(rules, proof.paragraph_id, draft.as_of) or 0
        gold.append(
            Gold(
                paragraph_id=proof.paragraph_id,
                version=number,
                text_sha256=_hash(rules[proof.paragraph_id, number].text),
                quote_sha256=_hash(proof.quote),
            )
        )
    fields = {name: getattr(draft, name) for name in Draft.model_fields if name != "gold"}
    return Question(**fields, gold=tuple(gold), checked_by=checked_by)


def labels_sha256(questions: Iterable[Question]) -> str:
    """Hash the questions with their labels, in the order of their IDs (EVL-07)."""
    ordered = sorted(questions, key=lambda question: question.question_id)
    return sha256_of([question.model_dump(mode="json") for question in ordered])


def _hash(text: str) -> str:
    return sha256(text.encode()).hexdigest()
