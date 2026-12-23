"""Checks on the package itself."""

import tomllib
from importlib.resources import files
from pathlib import Path


def test_package_ships_its_type_marker() -> None:
    assert (files("niyam_training") / "py.typed").is_file()


def test_no_gpu_library_is_locked() -> None:
    lock = tomllib.loads((Path(__file__).resolve().parents[3] / "uv.lock").read_text())
    names = {package["name"] for package in lock["package"]}

    assert "niyam-training" in names
    assert not names & {"torch", "transformers", "trl", "peft", "accelerate", "datasets", "vllm"}
    assert not {name for name in names if name.startswith(("nvidia-", "cuda-"))}
