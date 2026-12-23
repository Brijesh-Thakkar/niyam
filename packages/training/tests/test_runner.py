"""Tests for the runner. No step here needs a GPU, a network or a package."""

import json
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import runner
from runner import Runner

SMI = "| NVIDIA-SMI 580.1   Driver Version: 580.1   CUDA Version: {cuda} |"
T4 = "Tesla T4, 580.1, 15360 MiB, 7.5\nTesla T4, 580.1, 15360 MiB, 7.5\n"


@pytest.fixture
def run(tmp_path: Path) -> Runner:
    return Runner(tmp_path / "sources", tmp_path / "scratch", tmp_path / "working")


def saved(run: Runner) -> dict[str, Any]:
    result: dict[str, Any] = json.loads((run.output / "phase0-small-model.json").read_text())
    return result


def computer(
    monkeypatch: pytest.MonkeyPatch, *, cuda: str = "13.0", gpus: str = T4, internet: bool = True
) -> None:
    def output_of(command: Sequence[str]) -> str | None:
        if not gpus:
            return None
        return gpus if len(command) > 1 else SMI.format(cuda=cuda)

    monkeypatch.setattr(runner, "output_of", output_of)
    monkeypatch.setattr(runner, "reachable", lambda _: internet)


def python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_a_good_computer_is_described(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    computer(monkeypatch)
    run.look()

    found = saved(run)
    assert not run.stopped
    assert found["hardware"]["highest_cuda"] == "13.0"
    assert len(found["hardware"]["gpus"]) == 2
    assert found["choice"]["vllm"] == "0.35.0"
    assert "only that the route works" in found["note"]


@pytest.mark.parametrize(
    ("problem", "message"),
    [
        ({"gpus": ""}, "There is no GPU"),
        ({"gpus": "Tesla P100-PCIE-16GB, 580.1, 16384 MiB, 6.0"}, "too old for vLLM"),
        ({"internet": False}, "Turn internet on"),
        ({"cuda": "11.4"}, r"only supports CUDA 11.4"),
    ],
)
def test_a_computer_that_cannot_do_it_stops_the_run(
    run: Runner, monkeypatch: pytest.MonkeyPatch, problem: dict[str, Any], message: str
) -> None:
    computer(monkeypatch, **problem)
    run.look()

    assert saved(run)["failed"]["step"] == "look"
    assert message in saved(run)["failed"]["why"]


def test_a_failed_step_shows_60_lines_and_stops_the_rest(
    run: Runner, capsys: pytest.CaptureFixture[str]
) -> None:
    code = (
        "import sys; [print('line', n, flush=True) for n in range(100)]; sys.exit('out of memory')"
    )

    assert not run.step("train", python(code), 1)
    assert not run.step("serve", python("open('never', 'w')"), 1)

    shown = capsys.readouterr().out
    assert "out of memory" in shown
    assert "line 41\n" in shown
    assert "line 40\n" not in shown
    assert saved(run)["failed"] == {"step": "train", "why": "exit code 1"}
    assert list(saved(run)["steps"]) == ["train"]
    assert not Path("never").exists()


def gone(pid: int) -> bool:
    """Wait a moment for a killed process to disappear."""
    for _ in range(50):
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (FileNotFoundError, ProcessLookupError):
            return True
        if state == "Z":
            return True
        time.sleep(0.1)
    return False


@pytest.mark.parametrize(("end", "worked"), [("time.sleep(60)", False), ("pass", True)])
def test_nothing_is_left_running_after_a_step(
    run: Runner, tmp_path: Path, end: str, worked: bool
) -> None:
    child = tmp_path / "child"
    code = f"""
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
open({str(child)!r}, "w").write(str(child.pid))
{end}
"""
    assert run.step("serve", python(code), 2 / 60) is worked

    assert gone(int(child.read_text()))
    assert worked or "longer than" in saved(run)["failed"]["why"]


def test_a_program_that_is_missing_is_reported(run: Runner) -> None:
    assert not run.step("serve", ["/nowhere/vllm"], 1)
    assert "couldn't start" in saved(run)["failed"]["why"]


def test_no_secret_reaches_a_step(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HF_TOKEN", "KAGGLE_USER_SECRETS_TOKEN", "WANDB_API_KEY", "MY_PASSWORD"):
        monkeypatch.setenv(name, "private")

    code = "import os, json; print(json.dumps(dict(os.environ)))"
    assert run.step("show", python(code), 1, offline=True)

    seen = json.loads((run.logs / "show.log").read_text())
    assert "private" not in seen.values()
    assert seen["PATH"] == os.environ["PATH"]
    assert seen["CUDA_VISIBLE_DEVICES"] == "0"
    assert seen["HF_HUB_OFFLINE"] == "1"


@pytest.mark.parametrize("offline", [True, False])
def test_no_step_loads_kernels_from_hugging_face(
    run: Runner, monkeypatch: pytest.MonkeyPatch, offline: bool
) -> None:
    monkeypatch.setenv("USE_HUB_KERNELS", "YES")

    code = "import os; print(os.environ['USE_HUB_KERNELS'])"
    assert run.step("show", python(code), 1, offline=offline)

    assert (run.logs / "show.log").read_text() == "NO\n"


class PretendRunner(Runner):
    """Records each command, and writes what the real step would have written."""

    def __init__(self, folder: Path, serving: dict[str, Any]) -> None:
        super().__init__(folder / "sources", folder / "scratch", folder / "working")
        self.commands: dict[str, list[str]] = {}
        self.parts = {"download": {"model": "m"}, "train": {"steps": []}, "serve": serving}

    def step(
        self, name: str, command: Sequence[str | Path], minutes: float, *, offline: bool = False
    ) -> bool:
        if self.stopped:
            return False
        self.commands[name] = [str(part) for part in command]
        if name.endswith("-freeze"):
            (self.logs / f"{name}.log").write_text("Using Python 3.12\ntorch==2.14.0+cu130\n")
        if name in self.parts:
            Path(self.commands[name][-1]).write_text(json.dumps(self.parts[name]))
        return minutes > 0


def serving(*, valid: bool = True, exact: bool = True, used: bool = True) -> dict[str, Any]:
    bad = {"schema_valid": False, "quotes_exact": False}
    answer = {"schema_valid": valid, "quotes_exact": exact}
    return {
        "adapter_proof": {"used": used},
        "answers": {"adapter_with_schema": [bad, answer], "adapter_without_schema": [bad]},
    }


def whole_run(run: Runner) -> None:
    run.look()
    run.install()
    run.download()
    run.train()
    run.serve()
    run.finish()


def test_the_whole_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    computer(monkeypatch)
    run = PretendRunner(tmp_path, serving())
    whole_run(run)

    shown = capsys.readouterr().out
    copied = json.loads(shown.split(runner.BEGIN)[1].split(runner.END)[0])
    assert copied == saved(run)
    assert copied["route_works"] is True
    assert copied["versions"]["training"] == ["torch==2.14.0+cu130"]
    assert (run.output / "serving-freeze.txt").read_text() == "torch==2.14.0+cu130\n"
    assert "THE ROUTE WORKS." in shown
    assert "--torch-backend=auto" in run.commands["training-install"]
    assert "torch==2.14.0" in run.commands["training-install"]
    assert run.commands["serving-install"][-2:] == ["--torch-backend=auto", "vllm==0.35.0"]


def test_an_older_driver_gets_the_older_builds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    computer(monkeypatch, cuda="12.8")
    run = PretendRunner(tmp_path, serving())
    whole_run(run)

    assert "--torch-backend=cu126" in run.commands["training-install"]
    assert run.commands["serving-install"][-4:] == [
        "--torch-backend=cu129",
        "vllm==0.32.0",
        "--extra-index-url",
        "https://wheels.vllm.ai/0.32.0/cu129",
    ]


@pytest.mark.parametrize(
    ("answers", "message"),
    [
        (serving(used=False), "adapter was used"),
        (serving(valid=False), "no adapter answer"),
        (serving(exact=False), "no adapter answer"),
    ],
)
def test_the_run_only_passes_with_a_good_adapter_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: dict[str, Any], message: str
) -> None:
    computer(monkeypatch)
    run = PretendRunner(tmp_path, answers)
    whole_run(run)

    assert saved(run)["route_works"] is False
    assert message in saved(run)["failed"]["why"]


def test_the_result_is_printed_after_a_failure_too(
    run: Runner, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    computer(monkeypatch, gpus="")
    whole_run(run)

    shown = capsys.readouterr().out
    assert json.loads(shown.split(runner.BEGIN)[1].split(runner.END)[0])["route_works"] is False
    assert "DOESN'T WORK YET" in shown


def test_output_of_a_program(tmp_path: Path) -> None:
    assert runner.output_of([sys.executable, "-c", "print(1)"]) == "1\n"
    assert runner.output_of([str(tmp_path / "nothing")]) is None
    assert runner.output_of([sys.executable, "-c", "raise SystemExit(3)"]) is None
