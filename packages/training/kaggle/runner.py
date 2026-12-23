"""Run the whole test on Kaggle, one step at a time. The notebook has one cell for each method.

It needs only Python. Each step is a process of its own, so its GPU memory is free before the next
one. After a failure the other steps do nothing, and the result still says what is known.
"""

import contextlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from niyam_training import versions
from niyam_training.base_model import MODEL, REVISION

NOTE = (
    "20 training examples and 6 questions show only that the route works. "
    "They say nothing about how good the model is."
)
BEGIN, END = "===== BEGIN phase0-small-model.json =====", "===== END phase0-small-model.json ====="
LOG_LINES = 60
MINUTE = 60.0
HOSTS = (
    "https://pypi.org/simple/uv/",
    f"https://huggingface.co/{MODEL}/raw/{REVISION}/config.json",
)
PRIVATE_NAME = re.compile("TOKEN|SECRET|PASSWORD|CREDENTIAL|KEY|^KAGGLE_|^PYTHONPATH$")


class StopRunError(Exception):
    """The run can't go on. The message says why."""


def reachable(url: str) -> bool:
    """Say whether a site answers."""
    try:
        with urllib.request.urlopen(url, timeout=20) as response:  # noqa: S310 - fixed addresses
            return bool(response.status == 200)
    except (urllib.error.URLError, OSError):
        return False


def output_of(command: Sequence[str]) -> str | None:
    """Return what a program prints, or None if it can't run."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=True, timeout=60)  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout


class Runner:
    """Holds the folders, the settings of the steps, and everything that is known so far."""

    def __init__(self, sources: Path, scratch: Path, output: Path) -> None:
        """Use ``scratch`` for large files, and ``output`` for what is kept."""
        self.sources, self.scratch, self.output = sources, scratch, output
        self.logs = output / "logs"
        self.model, self.adapter = scratch / "model", output / "adapter"
        self.training, self.serving = scratch / "training-env", scratch / "serving-env"
        self.uv = scratch / "uv" / "bin" / "uv"
        self.result: dict[str, Any] = {
            "date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "note": NOTE,
            "route_works": False,
            "failed": None,
            "steps": {},
        }
        for folder in (scratch, self.logs):
            folder.mkdir(parents=True, exist_ok=True)
        self.save()

    @property
    def stopped(self) -> bool:
        """Say whether an earlier step failed."""
        return self.result["failed"] is not None

    def save(self) -> None:
        """Write the result as it is now."""
        text = json.dumps(self.result, indent=2, ensure_ascii=False)
        (self.output / "phase0-small-model.json").write_text(text + "\n")

    def fail(self, step: str, why: str) -> None:
        """Record why the run stops here."""
        print(f"\nSTOPPED at {step}: {why}")
        self.result["failed"] = {"step": step, "why": why}
        self.save()

    def environment(self) -> dict[str, str]:
        """Return the variables for every step. Nothing that looks like a secret goes along."""
        kept = {name: value for name, value in os.environ.items() if not PRIVATE_NAME.search(name)}
        return kept | {
            "PYTHONPATH": str(self.sources),
            "PYTHONUNBUFFERED": "1",
            "CUDA_VISIBLE_DEVICES": "0",
            "UV_CACHE_DIR": str(self.scratch / "uv-cache"),
            "UV_PYTHON_INSTALL_DIR": str(self.scratch / "python"),
            "HF_HOME": str(self.scratch / "huggingface"),
            # These kernels are compiled code that we haven't pinned (DATA-01), and the offline
            # steps can't fetch them.
            "USE_HUB_KERNELS": "NO",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "DO_NOT_TRACK": "1",
            "VLLM_NO_USAGE_STATS": "1",
            "TOKENIZERS_PARALLELISM": "false",
        }

    def step(
        self, name: str, command: Sequence[str | Path], minutes: float, *, offline: bool = False
    ) -> bool:
        """Run one process with a time limit. Return whether it worked."""
        if self.stopped:
            print(f"{name}: not run, because an earlier step failed.")
            return False
        print(f"{name}: running, for at most {minutes:g} minutes ...", flush=True)
        environment = self.environment() | ({"HF_HUB_OFFLINE": "1"} if offline else {})
        log = self.logs / f"{name}.log"
        start = time.monotonic()
        why = None
        with log.open("wb") as file:
            try:
                process = subprocess.Popen(  # noqa: S603 - fixed commands
                    [str(part) for part in command],
                    stdin=subprocess.DEVNULL,
                    stdout=file,
                    stderr=subprocess.STDOUT,
                    env=environment,
                    start_new_session=True,
                )
            except OSError as error:
                why = f"it couldn't start: {error}"
            else:
                try:
                    code = process.wait(minutes * MINUTE)
                    why = f"exit code {code}" if code else None
                except subprocess.TimeoutExpired:
                    why = f"it took longer than {minutes:g} minutes"
                finally:
                    self._end(process)
        seconds = round(time.monotonic() - start, 1)
        self.result["steps"][name] = {"seconds": seconds, "worked": why is None}
        if why is None:
            print(f"{name}: done in {seconds} seconds.")
            self.save()
            return True
        lines = log.read_text(errors="replace").splitlines()[-LOG_LINES:]
        print(f"----- the last {len(lines)} lines of {log.name} -----", *lines, sep="\n")
        self.fail(name, why)
        return False

    @staticmethod
    def _end(process: subprocess.Popen[bytes], patience: float = 90) -> None:
        """Stop the process politely if it still runs, then everything that it started."""
        if process.poll() is None:
            process.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(patience)
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()

    def _part(self, name: str) -> Path:
        return self.scratch / f"{name}.json"

    def _keep(self, name: str) -> None:
        self.result[name] = json.loads(self._part(name).read_text())
        self.save()

    def look(self) -> None:
        """Print what this computer has, and stop if it can't run the test."""
        smi = output_of(["nvidia-smi"])
        fields = "name,driver_version,memory.total,compute_cap"
        gpus = output_of(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader"]) or ""
        cuda = versions.read_cuda_version(smi or "")
        free = {
            str(folder): round(shutil.disk_usage(folder).free / 2**30, 1)
            for folder in (self.scratch, self.output)
        }
        hardware = {
            "gpus": gpus.splitlines(),
            "highest_cuda": ".".join(map(str, cuda)) if cuda else None,
            "free_disk_gib": free,
            "python": platform.python_version(),
            "system": platform.platform(),
        }
        self.result["hardware"] = hardware
        print(smi or "nvidia-smi doesn't work here.")
        print(json.dumps(hardware, indent=2))
        try:
            self._check_computer(gpus)
            choice = versions.choose(cuda)
        except (StopRunError, versions.DriverTooOldError) as error:
            self.fail("look", str(error))
            return
        self.choice = choice
        self.result["choice"] = vars(choice)
        print(f"vLLM {choice.vllm}, because {choice.why}.")
        self.save()

    @staticmethod
    def _check_computer(gpus: str) -> None:
        if not gpus.strip():
            raise StopRunError("There is no GPU. In Settings, choose the accelerator GPU T4 x2.")
        # vLLM needs compute capability 7.5. Kaggle's P100 has 6.0.
        capability = gpus.splitlines()[0].rsplit(",", 1)[-1].strip()
        if re.fullmatch(r"\d+\.\d+", capability) and float(capability) < 7.5:
            raise StopRunError(f"This GPU is too old for vLLM ({capability}). Choose GPU T4 x2.")
        closed = [url for url in HOSTS if not reachable(url)]
        if closed:
            raise StopRunError(
                f"No answer from {' or '.join(closed)}. Turn internet on in Settings."
            )

    def install(self) -> None:
        """Make the two environments, and record every version in them."""
        target = self.scratch / "uv"
        pip: list[str | Path] = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--target",
            target,
        ]
        if not self.step("install-uv", [*pip, f"uv=={versions.UV}"], 5):
            return
        choice = self.choice
        index = ["--extra-index-url", choice.serving_index] if choice.serving_index else []
        plans = (
            ("training", self.training, choice.training_backend, [*versions.TRAINING_PACKAGES]),
            ("serving", self.serving, choice.serving_backend, [f"vllm=={choice.vllm}", *index]),
        )
        self.result["versions"] = {}
        for name, folder, backend, packages in plans:
            python = folder / "bin" / "python"
            install: list[str | Path] = [
                self.uv,
                "pip",
                "install",
                "--python",
                python,
                f"--torch-backend={backend}",
            ]
            see_gpu = "import torch; print(torch.__version__, torch.ones(1, device='cuda'))"
            ready = (
                self.step(f"{name}-env", [self.uv, "venv", "--python", versions.PYTHON, folder], 10)
                and self.step(f"{name}-install", [*install, *packages], 40)
                and self.step(f"{name}-gpu", [python, "-c", see_gpu], 5)
                and self.step(f"{name}-freeze", [self.uv, "pip", "freeze", "--python", python], 2)
            )
            if not ready:
                return
            log = self.logs / f"{name}-freeze.log"
            frozen = [line for line in log.read_text().splitlines() if "==" in line]
            (self.output / f"{name}-freeze.txt").write_text("\n".join(frozen) + "\n")
            self.result["versions"][name] = frozen
            self.save()

    def _script(self, env: Path, name: str) -> list[str | Path]:
        return [env / "bin" / "python", self.sources / f"{name}.py"]

    def download(self) -> None:
        """Fetch the base model, and check its hashes."""
        command = [*self._script(self.training, "download"), self.model, self._part("base_model")]
        if self.step("download", command, 40):
            self._keep("base_model")

    def train(self) -> None:
        """Train the adapter."""
        command = [*self._script(self.training, "train"), self.model, self.adapter]
        if self.step("train", [*command, self._part("training")], 90, offline=True):
            self._keep("training")

    def serve(self) -> None:
        """Serve the base model and the adapter, and ask both."""
        options = {
            "vllm": self.serving / "bin" / "vllm",
            "model": self.model,
            "adapter": self.adapter,
            "result": self._part("serving"),
        }
        command = self._script(self.serving, "serve_and_check")
        for name, value in options.items():
            command += [f"--{name}", value]
        if self.step("serve", command, 60, offline=True):
            self._keep("serving")

    def finish(self) -> None:
        """Decide whether the route works, and print the result to copy."""
        if not self.stopped:
            answers = self.result["serving"]["answers"]
            good = [
                answer
                for name in ("adapter_with_schema", "adapter_without_schema")
                for answer in answers[name]
                if answer["schema_valid"] and answer["quotes_exact"]
            ]
            if not self.result["serving"]["adapter_proof"]["used"]:
                self.fail("finish", "nothing shows that the adapter was used")
            elif not good:
                self.fail("finish", "no adapter answer was valid JSON with exact quotes")
            else:
                self.result["route_works"] = True
        self.save()
        print("THE ROUTE WORKS." if self.result["route_works"] else "THE ROUTE DOESN'T WORK YET.")
        print(BEGIN)
        print(json.dumps(self.result, indent=2, ensure_ascii=False))
        print(END)
