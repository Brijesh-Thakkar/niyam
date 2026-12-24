"""The commands for test questions: `make review-questions` and `make export-questions`.

Only a person approves a question (EVL-02). An approval counts for exactly what that person saw: if
the question, its split or the text of its gold paragraph changes, the question comes back. The
review prints rule text, so its output must not go into a tracked file (LAW-04).
"""

import json
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from niyam_corpus.originals import Originals
from niyam_corpus.pages import RELEASED
from niyam_corpus.release import ReleaseError, assemble
from niyam_evals.facts import Fact
from niyam_evals.questions import (
    Draft,
    Question,
    Rules,
    Split,
    different_pairs,
    fingerprint,
    in_force,
    labels_sha256,
    problems_of,
    problems_of_set,
    read_rules,
    to_question,
)

REPOSITORY = Path(__file__).resolve().parents[4]
CREDIT = "Source of the rules: Reserve Bank of India. Quotes are given as SHA-256 only."


class QuestionError(Exception):
    """The questions can't be used. The message holds no rule text."""


class Decision(StrEnum):
    """What a person decided about a question."""

    APPROVED = "approved"
    REJECTED = "rejected"
    TO_CORRECT = "to correct"


class Review(BaseModel):
    """A decision about exactly one text of a question."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: Decision
    fingerprint: str
    correction: str = ""


_DRAFTS = TypeAdapter(tuple[Draft, ...])
_SPLIT = TypeAdapter(dict[str, Split])
_REVIEWS = TypeAdapter(dict[str, Review])


class Questions:
    """The private drafts and decisions, and the public split."""

    def __init__(self, data: Path, public: Path, rules: Rules) -> None:
        """Read the drafts, the split and the decisions so far."""
        self._reviews_file = data / "questions" / "reviews.json"
        self._public = public
        self.rules = rules
        try:
            text = (data / "questions" / "drafts.yaml").read_text()
            self.drafts = _DRAFTS.validate_python(yaml.safe_load(text))
            self.split = _SPLIT.validate_json((public / "split.json").read_text())
            stored = self._reviews_file.read_text() if self._reviews_file.exists() else "{}"
            self._reviews = _REVIEWS.validate_json(stored)
        except OSError as error:
            raise QuestionError(f"can't read {Path(str(error.filename)).name}") from None
        except ValidationError as error:
            first = error.errors(include_input=False)[0]
            where = ".".join(map(str, first["loc"]))
            raise QuestionError(f"{error.title}: {where}: {first['msg']}") from None
        if problems := problems_of_set(self.drafts, self.split):
            raise QuestionError("; ".join(problems))

    def review_of(self, draft: Draft) -> Review | None:
        """Return the decision, if it is about this text of the question."""
        review = self._reviews.get(draft.question_id)
        is_current = review and review.fingerprint == self._fingerprint(draft)
        return review if is_current else None

    def decide(self, draft: Draft, decision: Decision, correction: str = "") -> None:
        """Keep a decision at once, so that stopping never loses one."""
        if decision is Decision.APPROVED and problems_of(draft, self.rules):
            raise QuestionError("a question with a problem can't be approved")
        self._reviews[draft.question_id] = Review(
            decision=decision, fingerprint=self._fingerprint(draft), correction=correction
        )
        whole = {name: review.model_dump(mode="json") for name, review in self._reviews.items()}
        _write(self._reviews_file, whole)

    def approved(self, person: str) -> tuple[list[Question], list[str]]:
        """Return the approved questions, and the IDs of twins that lost their partner."""
        ready = [
            draft
            for draft in self.drafts
            if (review := self.review_of(draft)) and review.decision is Decision.APPROVED
        ]
        pairs = Counter(draft.pair_id for draft in ready if draft.pair_id)
        alone = [d.question_id for d in ready if d.pair_id and pairs[d.pair_id] != 2]
        kept = [d for d in ready if d.question_id not in alone]
        return [to_question(draft, self.rules, person) for draft in kept], alone

    def _fingerprint(self, draft: Draft) -> str:
        return fingerprint(draft, self.split[draft.question_id], self.rules)


def check(questions: Questions) -> int:
    """Say what the set holds, and list every problem that code can find."""
    drafts, split = questions.drafts, questions.split
    for side in Split:
        chosen = [draft for draft in drafts if split[draft.question_id] is side]
        families = Counter(draft.family.value for draft in chosen)
        print(f"{side.value}: {len(chosen)} ({_counts(families)})")
    print(f"types of institution: {_counts(Counter(d.entity_type.value for d in drafts))}")
    pairs = {draft.pair_id for draft in drafts if draft.pair_id}
    print(f"pairs whose answers differ: {len(different_pairs(drafts))} of {len(pairs)}")
    decisions = [review.decision.value for d in drafts if (review := questions.review_of(d))]
    print(f"reviewed: {len(decisions)} of {len(drafts)} ({_counts(Counter(decisions)) or 'none'})")
    found = [(d.question_id, p) for d in drafts for p in problems_of(d, questions.rules)]
    print(f"problems: {len(found)}")
    for name, problem in found:
        print(f"  {name}: {problem}")
    return 1 if found else 0


def review(questions: Questions, ask: Callable[[str], str]) -> int:
    """Show each question that has no decision yet, and ask for one."""
    waiting = [draft for draft in questions.drafts if not questions.review_of(draft)]
    print(f"{len(waiting)} of {len(questions.drafts)} questions wait for you.")
    print("Read docs/annotation-guide.md first. Type a letter, then Enter.")
    for place, draft in enumerate(waiting, 1):
        _show(draft, questions, f"{place} of {len(waiting)}")
        problems = problems_of(draft, questions.rules)
        while True:
            typed = ask("\na approve, r reject, e write a correction, q stop: ").strip().lower()
            if typed == "q":
                print("Stopped. Your decisions are kept. Continue with make review-questions")
                return 0
            if typed == "a" and problems:
                print("It has a problem, so it can't be approved. Use r or e.")
            elif typed in {"a", "r"}:
                chosen = Decision.APPROVED if typed == "a" else Decision.REJECTED
                questions.decide(draft, chosen)
                break
            elif typed == "e":
                if note := ask("What has to change? ").strip():
                    questions.decide(draft, Decision.TO_CORRECT, note)
                    print("Kept. It comes back here after drafts.yaml is corrected.")
                    break
                print("Nothing was written, so nothing changed.")
    print("\nNo question is waiting. Next: make export-questions")
    return 0


def export(questions: Questions, public: Path, person: str) -> int:
    """Write the approved questions, and the hash of the test labels."""
    approved, alone = questions.approved(person)
    if not approved:
        raise QuestionError("no question is approved yet. Use make review-questions")
    counts, hashes = {}, {}
    for side in Split:
        chosen = [q for q in approved if questions.split[q.question_id] is side]
        chosen.sort(key=lambda question: question.question_id)
        content = [question.model_dump(mode="json") for question in chosen]
        _write(public / f"{side.value}.json", {"credit": CREDIT, "questions": content})
        counts[side.value] = len(chosen)
        hashes[side.value] = labels_sha256(chosen)
        planned = sum(1 for one in questions.split.values() if one is side)
        print(f"{side.value}: {len(chosen)} of {planned} questions are approved")
    manifest = {"counts": counts, "test_labels_sha256": hashes[Split.TEST.value]}
    _write(public / "manifest.json", manifest)
    if alone:
        print(f"Left out, because the other twin isn't approved: {', '.join(alone)}")
    print(f"SHA-256 of the test labels: {hashes[Split.TEST.value]}")
    print("Commit evals/v0.1/manifest.json before the first test run (EVL-07).")
    return 0


def _show(draft: Draft, questions: Questions, place: str) -> None:
    side = questions.split[draft.question_id].value
    kind = draft.family.value + (f", pair {draft.pair_id}" if draft.pair_id else "")
    print(f"\n{'=' * 78}\n{place}: {draft.question_id} ({kind}, {side})")
    print(f"Asked by: {draft.entity_type.value}, on {draft.as_of}. Written by: {draft.written_by}")
    print(f"\nQUESTION: {draft.question}")
    print(f"EXPECTED: {draft.expected}" + (f" ({draft.reason.value})" if draft.reason else ""))
    for proof in draft.gold:
        number = in_force(questions.rules, proof.paragraph_id, draft.as_of)
        print(f"\nGOLD: {proof.paragraph_id}" + (f"@v{number}" if number else ""))
        print(questions.rules[proof.paragraph_id, number].text if number else "(not in force)")
        print(f'QUOTE: "{proof.quote}"')
    for title, facts in (("REQUIRED", draft.required_facts), ("FORBIDDEN", draft.forbidden_facts)):
        for fact in facts:
            print(f"{title}: {_describe(fact)}")
    for problem in problems_of(draft, questions.rules):
        print(f"PROBLEM: {problem}")


def _describe(fact: Fact) -> str:
    side = f"{fact.bound.value} " if fact.bound else ""
    why = f" ({fact.why})" if fact.why else ""
    return f"{fact.kind.value}: {side}{' | '.join(fact.accepted)}{why}"


def _counts(counted: Mapping[str, int]) -> str:
    return ", ".join(f"{count} {name}" for name, count in counted.items())


def _write(path: Path, value: object) -> None:
    """Replace a file in one step, so that a crash leaves the old one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.new")
    new.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    new.replace(path)


def _ask(question: str) -> str:
    """Ask in a real terminal, so that no script can approve a question."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise QuestionError("only a person can review. Run this yourself, in a real terminal")
    return input(question)


def main(
    arguments: Sequence[str],
    repository: Path = REPOSITORY,
    ask: Callable[[str], str] = _ask,
    read: Callable[[Path], Rules] | None = None,
) -> int:
    """Run one command."""
    data, public = repository / "data", repository / "evals" / "v0.1"
    command = arguments[0] if len(arguments) == 1 else ""
    if command not in {"check", "review", "export"}:
        print("Use make check-questions, make review-questions or make export-questions")
        return 2
    try:
        questions = Questions(data, public, (read or _read)(data))
        if command == "check":
            return check(questions)
        if command == "review":
            return review(questions, ask)
        return export(questions, public, "Brijesh")
    except (QuestionError, ReleaseError) as error:
        print(f"PROBLEM: {error}")
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Your decisions are kept.")
        return 1


def _read(data: Path) -> Rules:
    return read_rules(assemble(Originals(data / "originals"), RELEASED).versions)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
