"""Tests for choosing the vLLM version from what nvidia-smi prints."""

import pytest

from niyam_training.versions import DriverTooOldError, choose, read_cuda_version

SMI = """\
+-----------------------------------------------------------------------------------------+
| NVIDIA-SMI 580.65.06              Driver Version: 580.65.06      CUDA Version: {cuda}     |
|-----------------------------------------+------------------------+----------------------+
|   0  Tesla T4                       Off |   00000000:00:04.0 Off |                    0 |
"""


@pytest.mark.parametrize(
    ("cuda", "read", "vllm", "backends"),
    [
        ("12.8", (12, 8), "0.32.0", ("cu126", "cu129")),
        ("13.0", (13, 0), "0.35.0", ("auto", "auto")),
        ("13.2", (13, 2), "0.35.0", ("auto", "auto")),
        ("N/A", None, "0.32.0", ("cu126", "cu129")),
    ],
)
def test_the_driver_decides(
    cuda: str, read: tuple[int, int] | None, vllm: str, backends: tuple[str, str]
) -> None:
    found = read_cuda_version(SMI.format(cuda=cuda))
    choice = choose(found)

    assert found == read
    assert choice.vllm == vllm
    assert (choice.training_backend, choice.serving_backend) == backends
    assert (choice.serving_index is None) == (vllm == "0.35.0")


@pytest.mark.parametrize("text", ["", "command not found", "CUDA Version: soon"])
def test_text_that_cannot_be_read_gives_the_build_that_every_driver_runs(text: str) -> None:
    assert read_cuda_version(text) is None
    assert choose(read_cuda_version(text)).vllm == "0.32.0"


def test_the_newer_name_of_the_field_is_read_too() -> None:
    assert read_cuda_version("Driver Version: 595.1  CUDA UMD Version: 13.2 |") == (13, 2)


def test_a_driver_that_is_too_old_is_refused() -> None:
    with pytest.raises(DriverTooOldError, match=r"11\.4"):
        choose((11, 4))
