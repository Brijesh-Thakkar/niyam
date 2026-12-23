"""Tests for the committed Kaggle notebook."""

import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from build_notebook import NOTEBOOK, build, save_cell, sources

TEXT = NOTEBOOK.read_text(encoding="utf-8")
CELLS: list[dict[str, Any]] = json.loads(TEXT)["cells"]
CODE = {cell["id"]: "".join(cell["source"]) for cell in CELLS if cell["cell_type"] == "code"}


def test_the_notebook_is_up_to_date() -> None:
    assert build() == build()
    assert build() == TEXT, "run: make kaggle-notebook"


def test_it_has_no_outputs() -> None:
    for cell in CELLS:
        assert not cell.get("outputs")
        assert cell.get("execution_count") is None


@pytest.mark.parametrize("name", CODE)
def test_every_code_cell_is_valid_python(name: str) -> None:
    ast.parse(CODE[name], feature_version=(3, 11))


def test_the_cells_write_exactly_the_source_files(tmp_path: Path) -> None:
    written: dict[str, str] = {}
    names: dict[str, Any] = {"save": written.__setitem__}
    for text in CODE.values():
        if text.startswith("save("):
            exec(compile(text, "cell", "exec"), names)  # noqa: S102 - our own notebook

    assert written == sources()
    # The first cell's function writes the same bytes.
    start = CODE["start"].replace("/tmp/niyam/sources", str(tmp_path)).split("sys.path")[0]  # noqa: S108
    exec(compile(start, "cell", "exec"), names)  # noqa: S102
    for name, text in written.items():
        names["save"](name, text)
        assert (tmp_path / name).read_text(encoding="utf-8") == text


def test_the_steps_run_in_order_and_need_no_input() -> None:
    called = [re.findall(r"run\.(\w+)\(\)", text) for name, text in CODE.items() if "run-" in name]

    assert called == [["look"], ["install"], ["download"], ["train"], ["serve"], ["finish"]]
    assert not re.search(r"\binput\(|kaggle_secrets|UserSecretsClient|/kaggle/input", TEXT)


def test_without_a_gpu_it_stops_early_and_still_prints_the_result(tmp_path: Path) -> None:
    script = tmp_path / "notebook.py"
    code = "\n\n".join(CODE.values())
    for folder in ("/tmp/niyam", "/kaggle/working"):  # noqa: S108 - replaced here
        code = code.replace(folder, str(tmp_path / folder.rsplit("/", 1)[1]))
    script.write_text(code)
    empty = {"PATH": str(tmp_path)}  # so that nvidia-smi can't be found

    done = subprocess.run(  # noqa: S603 - our own notebook
        [sys.executable, "-I", script], capture_output=True, text=True, env=empty, check=True
    )

    assert "There is no GPU" in done.stdout
    result = json.loads(done.stdout.split("json =====")[1].split("===== END")[0])
    assert result["route_works"] is False
    assert result["steps"] == {}
    assert result == json.loads((tmp_path / "working/phase0-small-model.json").read_text())


def test_each_cell_has_its_own_valid_id() -> None:
    ids = [cell["id"] for cell in CELLS]

    assert len(set(ids)) == len(ids)
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name) for name in ids)


@pytest.mark.parametrize("text", ["x = '''y'''\n", "no newline"])
def test_a_file_that_would_break_the_cell_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="marks"):
        save_cell("a.py", text)
