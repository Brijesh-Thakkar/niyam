"""Reads the verifier's own test set, verifier_cases.yaml (ANS-13). Every rule in it is invented."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from functools import cache
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

from niyam_answers.draft import Draft
from niyam_corpus.dates import Basis, BasisKind, Dates
from niyam_retrieval.corpus import Corpus, Part, in_force

FILE = Path(__file__).with_name("verifier_cases.yaml")
ROWS = ("id", "quote", "scope", "numbers", "duty", "exceptions")
"""The rows of the table in PRD 7.6."""
ENTITIES = {"town": "Town Libraries", "school": "School Libraries"}
FIRST_DAY = date(2025, 11, 28)


@dataclass(frozen=True)
class Case:
    """One answer with one claim, and what the search gave for it."""

    row: str
    """What the case is about."""
    is_broken: bool
    entity: str
    day: date
    evidence: tuple[Part, ...]
    draft: Draft
    batch: int
    """The second batch was written after the first version of the verifier."""


@cache
def invented_corpus() -> Corpus:
    """Return the rules of the test set, as a release in memory."""
    parts = [
        part
        for page, rules in _read()["rules"].items()
        for number, rule in rules.items()
        for part in _parts(f"{page}/{number}", rule)
    ]
    return Corpus("invented", "none", {part.sha256: part for part in parts}, (), ())


def cases() -> Iterator[Case]:
    """Return every case, the broken ones first."""
    content = _read()
    for is_broken, name in ((True, "broken"), (False, "correct")):
        for one in content[name]:
            yield _case(one, content["day"], is_broken=is_broken)


@cache
def _read() -> dict[str, Any]:
    content: dict[str, Any] = yaml.safe_load(FILE.read_text(encoding="utf-8"))
    return content


def _case(one: Mapping[str, Any], day: date, *, is_broken: bool) -> Case:
    if one["r"] not in ROWS or not set(one) <= {"b", "r", "q", "c", "k", "e", "o", "i", "d"}:
        raise ValueError(f"a case can't be read: {one}")
    corpus, day, entity = invented_corpus(), one.get("d", day), ENTITIES["town"]
    scope = in_force(corpus, entity, day)
    known = {f"{part.paragraph_id}@v{part.version}": part for part in corpus.parts.values()}
    given = [known[_label(name, day)] for name in one["o"]] if "o" in one else scope.parts.values()
    more = [known[_label(name, day)] for name in one.get("e", ())]
    quotes = [{"paragraph_id": _label(name, day), "text": words} for name, words in one["q"]]
    return Case(
        one["r"],
        is_broken,
        entity,
        day,
        (*given, *more),
        Draft.model_validate(
            {
                "quotes": quotes,
                "claims": [
                    {
                        "text": one["c"],
                        "quote_indexes": one.get("i", list(range(len(quotes)))),
                        "essential": True,
                    }
                ],
                "conditions": one.get("k", []),
                "missing": None,
            }
        ),
        one.get("b", 1),
    )


def _label(name: str, day: date) -> str:
    """Write "3" as town-2025/3@v1, with the version of the day. Leave anything else alone."""
    if "/" in name or "@" in name or " " in name:
        return name
    kind, number = ("school", name[1:]) if name.startswith("s") else ("town", name)
    part = in_force(invented_corpus(), ENTITIES[kind], day).parts[f"{kind}-2025/{number}"]
    return f"{part.paragraph_id}@v{part.version}"


def _parts(name: str, rule: Mapping[str, Any]) -> Iterator[Part]:
    versions: Sequence[Mapping[str, Any]] = rule.get("versions", [rule])
    for number, version in enumerate(versions, 1):
        inner: Mapping[str, str] = version.get("parts", {})
        text = "\n".join(filter(None, (version["own"], *inner.values(), version.get("after"))))
        ends = BasisKind.NEW_TEXT if number < len(versions) else BasisKind.REPLACEMENT
        until = version.get("until")
        dates = Dates(
            version.get("from", FIRST_DAY),
            Basis(BasisKind.STATED, ()),
            until,
            Basis(ends, ()) if until else None,
        )
        yield _part(name, number, None, text, dates)
        for label, words in inner.items():
            yield _part(f"{name}{label}", number, name, words, dates)


def _part(name: str, version: int, parent: str | None, text: str, dates: Dates) -> Part:
    entity = ENTITIES[name.partition("-")[0]]
    sha = sha256(f"{name}@v{version}".encode()).hexdigest()
    return Part(name, version, sha, entity, parent, ("Chapter I", "Lending"), text, dates)
