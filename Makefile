# Uses the project-local uv and gitleaks if they exist, otherwise the ones on PATH.
REPO := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
LOCAL_UV := $(REPO)/.cache/bin/uv
UV := $(if $(wildcard $(LOCAL_UV)),$(LOCAL_UV),uv)
LOCAL_GITLEAKS := $(REPO)/.cache/bin/gitleaks
GITLEAKS := $(if $(wildcard $(LOCAL_GITLEAKS)),$(LOCAL_GITLEAKS),gitleaks)

# Keep downloads and Python inside the repository unless the caller chose otherwise.
export UV_CACHE_DIR ?= $(REPO)/.cache/uv
export UV_PYTHON_INSTALL_DIR ?= $(REPO)/.cache/uv-python

# --locked fails if uv.lock is out of date, instead of changing it.
RUN := $(UV) run --locked --all-packages

.DEFAULT_GOAL := check
.PHONY: setup fmt lint format-check types test check secrets workflows audit api-demo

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
	@# Date logic (PRD 16) and request signing need 100% line and branch coverage.
	$(RUN) coverage report --include='*/niyam_core/clock.py,*/niyam_api/signing.py' --fail-under=100

check: lint format-check types test ## Everything that must pass before a commit; never changes files

secrets: ## Scan the full git history for secrets
	$(GITLEAKS) git --redact --verbose --no-banner $(REPO)

workflows: ## Scan the GitHub configuration, without network access
	$(RUN) zizmor --offline --strict-collection $(REPO)/.github

audit: secrets workflows ## Both security scans

api-demo: ## Run the API and Postgres for a moment, and show signed and unsigned requests
	$(RUN) python apps/api/devtools/demo.py
