# Uses the project-local uv if it exists, otherwise uv on PATH (for example in CI).
REPO := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
LOCAL_UV := $(REPO)/.cache/bin/uv
UV := $(if $(wildcard $(LOCAL_UV)),$(LOCAL_UV),uv)

# Keep downloads and Python inside the repository unless the caller chose otherwise.
export UV_CACHE_DIR ?= $(REPO)/.cache/uv
export UV_PYTHON_INSTALL_DIR ?= $(REPO)/.cache/uv-python

# --locked fails if uv.lock is out of date, instead of changing it.
RUN := $(UV) run --locked --all-packages

.DEFAULT_GOAL := check
.PHONY: setup fmt lint format-check types test check

setup: ## Install the locked dependencies into .venv
	$(UV) sync --locked --all-packages

fmt: ## Format and apply safe lint fixes (changes files)
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

lint:
	$(RUN) ruff check .

format-check:
	$(RUN) ruff format --check .

types:
	$(RUN) mypy

test:
	$(RUN) pytest --cov
	@# PRD 16: date logic needs 100% line and branch coverage.
	$(RUN) coverage report --include='*/niyam_core/clock.py' --fail-under=100

check: lint format-check types test ## Everything that must pass before a commit; never changes files
