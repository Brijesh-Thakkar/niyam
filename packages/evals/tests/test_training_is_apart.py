"""The training package can't read, import or load a test question (PRD 5.4, non-negotiable 8)."""

import ast
import json
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[3]
TRAINING = REPOSITORY / "packages" / "training"
PRIVATE = ("niyam_evals", "niyam-evals", "evals/", "data/questions", "drafts.yaml")
WORDS = {"evals", "questions"}


def reaches_questions(source: str) -> list[str]:
    """List the imports and the texts in the code that lead to the test questions."""
    found = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or "", *(alias.name for alias in node.names)]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names = [node.value]
        found += [n for n in names if n in WORDS or any(part in n for part in PRIVATE)]
    return found


def training_code() -> Iterator[tuple[str, str]]:
    for path in sorted(TRAINING.rglob("*.py")):
        yield str(path.relative_to(TRAINING)), path.read_text()
    for path in sorted(TRAINING.rglob("*.ipynb")):
        for number, cell in enumerate(json.loads(path.read_text())["cells"]):
            text = "".join(cell["source"])
            if cell["cell_type"] == "code" and not text.lstrip().startswith(("%", "!")):
                yield f"{path.name}, cell {number}", text


def test_training_never_reaches_the_test_questions() -> None:
    code = dict(training_code())

    assert len(code) > 5
    assert {name: found for name, text in code.items() if (found := reaches_questions(text))} == {}


def test_training_does_not_depend_on_the_evals_package() -> None:
    lock = tomllib.loads((REPOSITORY / "uv.lock").read_text())
    needs = {
        package["name"]: {need["name"] for need in package.get("dependencies", [])}
        for package in lock["package"]
    }
    reached, waiting = set(), ["niyam-training"]
    while waiting:
        name = waiting.pop()
        if name not in reached:
            reached.add(name)
            waiting += needs[name]

    assert "niyam-evals" in needs
    assert "niyam-evals" not in reached


@pytest.mark.parametrize(
    "source",
    [
        "import niyam_evals",
        "import niyam_evals.questions as q",
        "from niyam_evals import scoring",
        "def late():\n    from niyam_evals.questions import Draft",
        "import importlib\nimportlib.import_module('niyam_evals.facts')",
        "open('evals/v0.1/test.json')",
        "from pathlib import Path\nPath('..') / 'evals' / 'v0.1'",
        "open(f'{root}/data/questions/drafts.yaml')",
    ],
)
def test_the_check_would_find_it(source: str) -> None:
    assert reaches_questions(source)
