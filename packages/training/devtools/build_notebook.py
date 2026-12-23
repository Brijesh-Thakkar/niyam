"""Build the Kaggle notebook from the source files: ``make kaggle-notebook``.

The notebook holds a copy of every file that it needs, so it is one file to upload. The same
sources always give the same bytes.
"""

import json
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
NOTEBOOK = PACKAGE / "kaggle" / "phase0-small-model.ipynb"

INTRODUCTION = """\
# Niyam: does the small-model route work?

This trains a LoRA adapter for Qwen3-4B on 20 invented examples, serves it with vLLM, and checks 6
answers. It shows only whether the route works, not whether the model is good. The rules in it are
invented.

Before you start, choose **GPU T4 x2** and turn **internet on**. Then use **Save & Run All**.

`make kaggle-notebook` writes this file. Don't edit it here: change the sources instead. Niyam is a
student project. It isn't affiliated with RBI, and it isn't legal advice."""

START = '''\
import sys
from pathlib import Path

SOURCES = Path("/tmp/niyam/sources")


def save(name: str, text: str) -> None:
    """Write one source file."""
    path = SOURCES / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


sys.path.insert(0, str(SOURCES))'''

RUN = (
    (
        "look",
        'from runner import Runner\n\nrun = Runner(SOURCES, Path("/tmp/niyam"), '
        'Path("/kaggle/working"))\nrun.look()',
    ),
    ("install", "run.install()"),
    ("download", "run.download()"),
    ("train", "run.train()"),
    ("serve", "run.serve()"),
    ("finish", "run.finish()"),
)


def sources() -> dict[str, str]:
    """Return every file that goes into the notebook, by the name that it gets on Kaggle."""
    library = sorted((PACKAGE / "src" / "niyam_training").glob("*.py"))
    scripts = sorted((PACKAGE / "kaggle").glob("*.py"))
    files = {f"niyam_training/{path.name}": path for path in library}
    files |= {path.name: path for path in scripts}
    return {name: path.read_text(encoding="utf-8") for name, path in files.items()}


def save_cell(name: str, text: str) -> str:
    """Return the code that writes one file. The text stays readable in the notebook."""
    if "'''" in text or not text.endswith("\n"):
        raise ValueError(f"{name} can't be put between ''' marks")
    return f"save(\"{name}\", r'''{text}''')"


def cell(name: str, kind: str, text: str) -> dict[str, object]:
    """Return one cell. Its ID comes from its name, so it never changes by itself."""
    code: dict[str, object] = {"execution_count": None, "outputs": []} if kind == "code" else {}
    return {
        "cell_type": kind,
        "id": name.replace("/", "-").replace(".", "-"),
        "metadata": {},
        "source": text.splitlines(keepends=True),
        **code,
    }


def build() -> str:
    """Return the text of the notebook."""
    cells = [
        cell("introduction", "markdown", INTRODUCTION),
        cell("start", "code", START),
        *(cell(name, "code", save_cell(name, text)) for name, text in sources().items()),
        *(cell(f"run-{name}", "code", text) for name, text in RUN),
    ]
    notebook = {
        "cells": cells,
        "metadata": {
            "kaggle": {
                "accelerator": "nvidiaTeslaT4",
                "isGpuEnabled": True,
                "isInternetEnabled": True,
                "language": "python",
                "sourceType": "notebook",
            },
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    return json.dumps(notebook, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


if __name__ == "__main__":
    NOTEBOOK.write_text(build(), encoding="utf-8")
    print(f"Wrote {NOTEBOOK.relative_to(PACKAGE.parents[1])}.")
