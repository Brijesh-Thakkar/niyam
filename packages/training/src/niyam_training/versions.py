"""The versions that Kaggle installs, and how the GPU driver decides between them.

vLLM 0.33 and later is only built for CUDA 13, and 0.32.0 is the last one with a build for CUDA
12.9: https://docs.vllm.ai/en/v0.35.0/getting_started/installation/gpu.html. PyTorch 2.14.0 has no
build for CUDA 12.9, but it has one for 12.6: https://download.pytorch.org/whl/cu126/torch/.
Both pages were read on 23 December 2026.
"""

import re
from dataclasses import dataclass

UV = "0.13.15"
PYTHON = "3.12"
TRAINING_PACKAGES = (
    "torch==2.14.0",
    "transformers==5.25.1",
    "trl==1.20.0",
    "peft==0.22.0",
    "accelerate==1.16.0",
    "datasets==5.2.0",
)


@dataclass(frozen=True)
class Choice:
    """What to install on this computer."""

    vllm: str
    training_backend: str
    """For uv's --torch-backend."""
    serving_backend: str
    serving_index: str | None
    """Where the wheel is, if it isn't the one on PyPI."""
    why: str


class DriverTooOldError(Exception):
    """No version that we can use supports this driver."""


def read_cuda_version(nvidia_smi: str) -> tuple[int, int] | None:
    """Return the highest CUDA version that the driver supports, from what nvidia-smi prints."""
    found = re.search(r"CUDA(?: UMD)? Version\s*:\s*(\d+)\.(\d+)", nvidia_smi)
    return (int(found[1]), int(found[2])) if found else None


def choose(cuda: tuple[int, int] | None) -> Choice:
    """Choose the builds for this CUDA version."""
    if cuda and cuda[0] >= 13:
        return Choice("0.35.0", "auto", "auto", None, f"the driver supports CUDA {cuda[0]}")
    if cuda and cuda[0] < 12:
        raise DriverTooOldError(f"The driver only supports CUDA {cuda[0]}.{cuda[1]}.")
    # A driver for CUDA 13 also runs programs for CUDA 12, so this is the safe choice when in doubt.
    # "auto" isn't: it could look for PyTorch 2.14.0 among the builds for 12.9, where it is missing.
    why = f"the driver supports CUDA 12.{cuda[1]}, not 13" if cuda else "nvidia-smi wasn't readable"
    index = "https://wheels.vllm.ai/0.32.0/cu129"
    return Choice("0.32.0", "cu126", "cu129", index, why)
