"""Tests for how the API's image is defined (SEC-21, SEC-25). Only CI can build it."""

import re
from pathlib import Path

import pytest

from answer_setup import FLOOR_FILE
from image_files import problems

REPOSITORY = Path(__file__).resolve().parents[3]
FLOOR = "config/answers-v0.1.json"
API = "opt/niyam/lib/python3.14/site-packages/niyam_api/app.py"


@pytest.fixture(scope="module")
def dockerfile() -> str:
    return (REPOSITORY / "apps/api/Dockerfile").read_text()


def test_every_stage_uses_the_pinned_base(dockerfile: str) -> None:
    images = re.findall(r"^FROM (\S+)", dockerfile, re.MULTILINE)

    assert len(images) == 3
    assert re.fullmatch(r"python:3\.14-slim-trixie@sha256:[0-9a-f]{64}", images[0])
    assert images[1:] == ["base", "base"]


def test_downloads_are_checked(dockerfile: str) -> None:
    downloads = re.findall(r"^ADD (.+)", dockerfile, re.MULTILINE)

    assert len(downloads) == 1
    assert downloads[0].startswith("--checksum=sha256:")
    assert "curl" not in dockerfile
    assert "wget" not in dockerfile


def test_the_image_runs_as_a_numeric_user(dockerfile: str) -> None:
    final = dockerfile.split("\nFROM base\n")[1]

    assert re.findall(r"^USER (.+)", final, re.MULTILINE) == ["10001:10001"]


def test_the_dockerfile_names_no_secret(dockerfile: str) -> None:
    assert not re.search(r"^ARG ", dockerfile, re.MULTILINE)
    assert not re.search(r"SIGNING_KEY|DATABASE_URL|PASSWORD|TOKEN", dockerfile)


def test_the_build_receives_only_the_files_it_needs() -> None:
    lines = (REPOSITORY / ".dockerignore").read_text().splitlines()
    rules = [line for line in lines if line and not line.startswith("#")]

    assert rules[0] == "*"
    allowed = [rule[1:] for rule in rules if rule.startswith("!")]
    assert allowed == [
        "pyproject.toml",
        "uv.lock",
        "apps/api/pyproject.toml",
        "apps/api/src",
        "packages/core/pyproject.toml",
        "packages/core/src",
        "packages/answers/pyproject.toml",
        "packages/answers/src",
        "packages/corpus/pyproject.toml",
        "packages/corpus/src",
        "packages/retrieval/pyproject.toml",
        "packages/retrieval/src",
        FLOOR,
        "packages/evals/pyproject.toml",
        "packages/training/pyproject.toml",
    ]
    # Rules after these could only remove files again.
    assert all((REPOSITORY / path).exists() for path in allowed if path != FLOOR)


def test_the_api_looks_for_the_floor_where_the_image_has_it(dockerfile: str) -> None:
    assert str(FLOOR_FILE.relative_to(REPOSITORY)) == FLOOR
    assert "COPY --from=build /build/config /opt/niyam-config\n" in dockerfile
    assert "ANSWER_FLOOR_FILE=/opt/niyam-config/answers-v0.1.json\n" in dockerfile


@pytest.mark.parametrize(
    "name",
    [
        "usr/local/bin/uv",
        "usr/local/bin/uvx",
        "usr/local/bin/pip",
        "usr/local/bin/pip3.14",
        "usr/local/lib/python3.14/site-packages/pip/__init__.py",
        "usr/local/lib/python3.14/site-packages/pip-26.1.dist-info/METADATA",
        "usr/local/lib/python3.14/ensurepip/_bundled/pip-26.1-py3-none-any.whl",
        "usr/bin/gcc",
        "usr/bin/cc",
        "usr/bin/x86_64-linux-gnu-gcc-14",
        "app/tests/test_app.py",
        "app/devtools/demo.py",
        "app/conftest.py",
        ".env",
        "app/.env.local",
        "app/.dev.vars",
    ],
)
def test_forbidden_files_are_found(name: str) -> None:
    assert problems([API, name])[0].endswith(name)


def test_ordinary_files_are_accepted() -> None:
    names = [
        API,
        "./usr/bin/python3",
        "usr/share/gcc/",
        "usr/share/gcc/python/libstdcxx/__init__.py",
        "usr/share/doc/gcc-14-base/copyright",
        "usr/bin/env",
        "opt/niyam/lib/python3.14/site-packages/uvicorn/__init__.py",
        "opt/niyam/lib/python3.14/site-packages/dotenv/main.py",
    ]

    assert problems(names) == []


def test_an_empty_list_is_not_a_pass() -> None:
    assert problems([]) != []
