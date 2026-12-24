"""A search without filters exists only for the baselines. The API can't reach it (PRD 10.3)."""

import ast
import tomllib
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[3]
FOLDERS = (
    "apps/api/src",
    "packages/answers/src",
    "packages/core/src",
    "packages/corpus/src",
    "packages/retrieval/src",
)


def reaches_the_baselines(source: str) -> list[str]:
    """List what leads to niyam_evals, also when the name is in a text."""
    found = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names = [node.value]
        found += [name for name in names if "niyam_evals" in name or "baselines" in name.split(".")]
    return found


def docstrings(source: str) -> set[str]:
    return {
        ast.get_docstring(node, clean=False) or ""
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
    }


@pytest.mark.parametrize("folder", FOLDERS)
def test_no_code_of_the_product_reaches_the_baselines(folder: str) -> None:
    files = sorted((REPOSITORY / folder).rglob("*.py"))

    assert files
    for file in files:
        source = file.read_text()
        assert set(reaches_the_baselines(source)) <= docstrings(source), file


@pytest.mark.parametrize(
    "source",
    [
        "import niyam_evals.baselines",
        "from niyam_evals.baselines import Baselines",
        "def late():\n    from niyam_evals import baselines",
        "import importlib\nimportlib.import_module('niyam_evals.baselines')",
    ],
)
def test_the_check_would_find_it(source: str) -> None:
    assert reaches_the_baselines(source)


@pytest.mark.parametrize(
    "package", ["niyam-api", "niyam-answers", "niyam-retrieval", "niyam-corpus"]
)
def test_no_package_of_the_product_depends_on_them(package: str) -> None:
    lock = tomllib.loads((REPOSITORY / "uv.lock").read_text())
    needs = {
        one["name"]: {need["name"] for need in one.get("dependencies", [])}
        for one in lock["package"]
    }
    reached, waiting = set(), [package]
    while waiting:
        name = waiting.pop()
        if name not in reached:
            reached.add(name)
            waiting += needs[name]

    assert "niyam-evals" in needs
    assert "niyam-evals" not in reached
