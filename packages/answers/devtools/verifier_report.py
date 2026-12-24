"""Counts what the verifier catches in its own test set: `make check-verifier` (ANS-13)."""

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from niyam_answers.verifier import Checked, Failure, Passage, Verifier
from verifier_set import FILE, ROWS, Case, cases, invented_corpus

RESULTS_FILE = Path(__file__).resolve().parents[3] / "results" / "v0.1" / "verifier.json"


@dataclass(frozen=True)
class Outcome:
    """What the verifier said about one case."""

    case: Case
    failures: tuple[Failure, ...]

    @property
    def is_wrong(self) -> bool:
        """Say whether a broken answer passed, or a correct one was rejected."""
        return self.case.is_broken != bool(self.failures)

    @property
    def by_its_row(self) -> bool:
        """Say whether the row that the case is about found something."""
        return any(one.row.value == self.case.row for one in self.failures)


def run(case: Case) -> Outcome:
    """Check one answer."""
    passages = [
        Passage(part.paragraph_id, part.version, part.headings, part.text) for part in case.evidence
    ]
    verifier = Verifier(invented_corpus(), case.entity, case.day)
    return Outcome(case, _failures(verifier.check(case.draft, passages)))


def _failures(checked: Checked) -> tuple[Failure, ...]:
    return (
        *(failure for claim in checked.claims for failure in claim.failures),
        *(failure for _, failure in checked.wrong_conditions),
    )


def count(outcomes: Sequence[Outcome]) -> dict[str, dict[str, int]]:
    """Count for each row."""
    table = {}
    for row in ROWS:
        broken = [one for one in outcomes if one.case.row == row and one.case.is_broken]
        correct = [one for one in outcomes if one.case.row == row and not one.case.is_broken]
        table[row] = {
            "broken": len(broken),
            "caught": sum(not one.is_wrong for one in broken),
            "caught_by_this_row": sum(one.by_its_row for one in broken),
            "correct": len(correct),
            "rejected": sum(one.is_wrong for one in correct),
        }
    table["all"] = {name: sum(counts[name] for counts in table.values()) for name in table[ROWS[0]]}
    return table


def main(file: Path = RESULTS_FILE) -> int:
    """Print the table and every miss, and write the counts."""
    outcomes = [run(case) for case in cases()]
    table = count(outcomes)
    print("| Row | Broken answers caught | By this row | Correct answers rejected |")
    print("| --- | --- | --- | --- |")
    for row, one in table.items():
        print(
            f"| {row} | {one['caught']} of {one['broken']} | {one['caught_by_this_row']}"
            f" | {one['rejected']} of {one['correct']} |"
        )
    for outcome in outcomes:
        if outcome.is_wrong:
            kind = "MISSED" if outcome.case.is_broken else "REJECTED"
            about = f"{outcome.case.row}, batch {outcome.case.batch}"
            print(f"\n{kind} ({about}): {outcome.case.draft.claims[0].text}")
            for quote in outcome.case.draft.quotes:
                print(f'  {quote.paragraph_id}: "{quote.text}"')
            for failure in outcome.failures:
                print(f"  {failure.row}: {failure.reason}")
    results = {
        "what_this_is": "The verifier on its own test set of invented rules. It says nothing about"
        " how often a real answer is wrong.",
        "cases_sha256": sha256(FILE.read_bytes()).hexdigest(),
        "rows": table,
        "by_batch": {
            str(batch): count([one for one in outcomes if one.case.batch == batch])["all"]
            for batch in (1, 2)
        },
    }
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
