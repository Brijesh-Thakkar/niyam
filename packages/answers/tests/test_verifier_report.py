"""Runs the verifier's whole test set, and compares it with the committed counts (ANS-13)."""

import json
from pathlib import Path

import pytest

import verifier_report
from verifier_set import cases


def test_the_committed_counts_are_the_real_ones(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "verifier.json"

    assert verifier_report.main(file) == 0
    assert "| all |" in capsys.readouterr().out
    committed = json.loads(verifier_report.RESULTS_FILE.read_text())
    assert json.loads(file.read_text()) == committed, "use make check-verifier, and read the misses"


@pytest.mark.parametrize("row", ["id", "quote", "scope"])
def test_an_invented_changed_or_foreign_quote_is_always_caught(row: str) -> None:
    outcomes = [verifier_report.run(case) for case in cases()]

    assert [one.case.draft for one in outcomes if one.case.row == row and one.is_wrong] == []
