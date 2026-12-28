# Uses the project-local uv, gitleaks and Node if they exist, otherwise the ones on PATH.
REPO := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
LOCAL_UV := $(REPO)/.cache/bin/uv
UV := $(if $(wildcard $(LOCAL_UV)),$(LOCAL_UV),uv)
LOCAL_GITLEAKS := $(REPO)/.cache/bin/gitleaks
GITLEAKS := $(if $(wildcard $(LOCAL_GITLEAKS)),$(LOCAL_GITLEAKS),gitleaks)
LOCAL_NODE := $(REPO)/.cache/node/bin
NPM := $(if $(wildcard $(LOCAL_NODE)/npm),$(LOCAL_NODE)/npm,npm)
# npm and the tools it starts look for `node` on PATH.
export PATH := $(if $(wildcard $(LOCAL_NODE)/node),$(LOCAL_NODE):)$(PATH)

# Keep downloads and Python inside the repository unless the caller chose otherwise.
export UV_CACHE_DIR ?= $(REPO)/.cache/uv
export UV_PYTHON_INSTALL_DIR ?= $(REPO)/.cache/uv-python

# The same for npm and wrangler: their caches, settings and logs. Neither may call home.
export npm_config_cache := $(REPO)/.cache/npm
export npm_config_userconfig := $(REPO)/.cache/npm/npmrc
export npm_config_update_notifier := false
export npm_config_fund := false
export WRANGLER_CACHE_DIR := $(REPO)/.cache/wrangler/cache
export WRANGLER_LOG_PATH := $(REPO)/.cache/wrangler/logs
export WRANGLER_REGISTRY_PATH := $(REPO)/.cache/wrangler/registry
export WRANGLER_SEND_METRICS := false
export WRANGLER_SEND_ERROR_REPORTS := false

# --locked fails if uv.lock is out of date, instead of changing it.
RUN := $(UV) run --locked --all-packages

.DEFAULT_GOAL := check
.PHONY: setup setup-python setup-web fmt lint format-check types test \
	web-lint web-format-check web-types web-test check secrets workflows audit \
	api-demo web-build site-demo dev \
	production-database switch cloudflare-login cloudflare-logout deploy-edge smoke \
	rbi-access fetch ingest originals parse \
	release-build release-review release-approve release-publish release-rollback release-status \
	show check-dates check-questions review-questions export-questions try-workers-ai kaggle-notebook \
	pgvector embed eval-search check-verifier ask eval-answers

setup: setup-python setup-web ## Install the locked dependencies into .venv and node_modules

setup-python:
	$(UV) sync --locked --all-packages

setup-web:
	$(NPM) ci

fmt: ## Format and apply safe lint fixes (changes files)
	$(RUN) ruff check --fix .
	$(RUN) ruff format .
	$(NPM) run --silent format

lint:
	$(RUN) ruff check .

format-check:
	$(RUN) ruff format --check .

types:
	$(RUN) mypy

test:
	$(RUN) pytest --cov
	@# Date logic and the verifier (PRD 16), the filter (RET-05) and request signing need 100% line and branch coverage.
	$(RUN) coverage report --include='*/niyam_core/clock.py,*/niyam_api/signing.py,*/niyam_corpus/dates.py,*/niyam_corpus/direction_dates.py,*/niyam_corpus/versions.py,*/niyam_retrieval/corpus.py,*/niyam_answers/verifier.py,*/niyam_answers/exact.py,*/niyam_answers/rule_text.py,*/niyam_answers/stated_values.py,*/niyam_answers/duty.py,*/niyam_answers/exceptions.py,*/niyam_answers/plain_words.py,*/niyam_answers/question.py,*/niyam_answers/draft.py' --fail-under=100

web-lint:
	$(NPM) run --silent lint

web-format-check:
	$(NPM) run --silent format:check

web-types:
	$(NPM) run --silent types

web-test:
	$(NPM) run --silent test

# Everything that must pass before a commit. It never changes files.
check: lint format-check types test web-lint web-format-check web-types web-test

secrets: ## Scan the full git history for secrets
	$(GITLEAKS) git --redact --verbose --no-banner $(REPO)

workflows: ## Scan the GitHub configuration, without network access
	$(RUN) zizmor --offline --strict-collection $(REPO)/.github

audit: secrets workflows ## Both security scans

api-demo: ## Run the API and Postgres for a moment, and show signed and unsigned requests
	$(RUN) python apps/api/devtools/demo.py

web-build:
	$(NPM) run --silent build

# Where the invented rules and the fake model are.
site-demo dev: export PYTHONPATH := packages/corpus/devtools:packages/retrieval/devtools

site-demo: web-build ## Run the page, Worker, API and Postgres for a moment, and check them
	$(RUN) python apps/api/devtools/site_demo.py

dev: web-build ## Run the same programs at http://127.0.0.1:8787 until Ctrl-C
	$(RUN) python apps/api/devtools/dev.py

# The next commands are for the builder only. They need NIYAM_SECRETS_FILE, the path of a file
# outside this repository. See docs/runbooks/first-deployment.md.

production-database: ## Prepare the production database, in your own terminal
	@$(RUN) python apps/api/devtools/production_database.py

# Both names are passed through the environment, so nothing typed becomes part of a command.
switch: export MODEL_CALLS := $(value MODEL_CALLS)
switch: export RULE_TEXT := $(value RULE_TEXT)
switch: ## Turn MODEL_CALLS=on|off or RULE_TEXT=on|off in production, or show both
	@$(RUN) python apps/api/devtools/switch.py

cloudflare-login: ## Let this repository's wrangler deploy to your Cloudflare account
	@$(RUN) python apps/api/devtools/edge.py login

cloudflare-logout: ## Take that right away again
	@$(RUN) python apps/api/devtools/edge.py logout

# make passes API_ORIGIN and DRY_RUN on as environment variables, so no shell reads them.
deploy-edge: web-build ## Deploy the site: API_ORIGIN=https://..., and DRY_RUN=1 to only check
	@$(RUN) python apps/api/devtools/edge.py deploy

smoke: web-build ## Check the live site: SITE=https://... API=https://...
	@$(RUN) python apps/api/devtools/smoke.py

# This one needs no secret, but only the builder and CI may run it: it opens RBI's site.
rbi-access: ## Check whether this computer can open RBI's pages, slowly and once each
	@$(RUN) python -m niyam_corpus.access_check

# Only the builder may run this one: it opens RBI's site. The pages go to data/, which git ignores.
fetch: ## Fetch and keep RBI's pages, slowly: PAGES="name name", or PAGES=all
	@$(RUN) python -m niyam_corpus.keep fetch

# These three never use the network.
ingest: ## Keep a page that you saved from a browser as .html: PAGE=name FILE=path
	@$(RUN) python -m niyam_corpus.keep ingest

originals: ## List the pages that we keep, and check every hash
	@$(RUN) python -m niyam_corpus.keep originals

parse: ## Parse the pages that we keep: text to data/parsed/, counts to results/v0.1/parse.json
	@$(RUN) python -m niyam_corpus.parse_pages

# Releases live in a Postgres on this computer, in data/postgres. None of these touches production.
# They print RBI's text, so never copy their output into a tracked file.
RELEASES := $(RUN) python apps/api/devtools/release_commands.py

release-build: ## Make a candidate release from the 8 Directions of v0.1
	@$(RELEASES) build

release-review: ## Show its dates with their basis, and what a person has to check: RELEASE=name
	@$(RELEASES) review

release-approve: ## For the builder only: show the review, and approve by typing the name
	@$(RELEASES) approve

release-publish: ## Make the approved release live: RELEASE=name
	@$(RELEASES) publish

release-rollback: ## Go back to the release before, or to another online one: RELEASE=name
	@$(RELEASES) rollback

release-status: ## List the releases
	@$(RELEASES) status

show: ## Show one paragraph on a day: ID="cb-kyc-2025/42(1)" DATE=2026-12-24
	@$(RELEASES) show

check-dates: ## Show how the asset classification rules switch on 1 April 2027, with a fake clock
	@$(RELEASES) check-dates

# The drafts and your decisions are in data/questions/, which git ignores.
QUESTIONS := $(RUN) python -m niyam_evals.question_commands

check-questions: ## Compare the test questions with the corpus, and count them
	@$(QUESTIONS) check

review-questions: ## For the builder only: approve, reject or correct one question at a time
	@$(QUESTIONS) review

export-questions: ## Write the approved questions to evals/v0.1/, with the hash of the test labels
	@$(QUESTIONS) export

# This one asks for a Cloudflare account ID and token, and needs your own terminal.
try-workers-ai: ## Check that the Workers AI calls work: one call for each case, not a benchmark
	@$(RUN) python apps/api/devtools/try_workers_ai.py

pgvector: ## Build pgvector for this computer, if its processor can't run the packaged one
	@$(RUN) python apps/api/devtools/build_pgvector.py

# These four ask for the same account ID and token. They show the estimated neurons, and ask before they send anything.
embed: ## For the builder only: embed the new pieces with both models, into data/vectors/
	@$(RUN) python apps/api/devtools/embed_pieces.py

eval-search: ## For the builder only: compare R0 to R4 on the development questions
	@$(RUN) python apps/api/devtools/eval_search.py

ask: ## For the builder only: answer ENTITY=commercial_bank Q="..." from the live local release, with an optional DATE
	@$(RUN) python apps/api/devtools/ask.py

eval-answers: ## For the builder only: score the full system and plain RAG. SPLIT=development or SPLIT=test
	@$(RUN) python apps/api/devtools/eval_answers.py

check-verifier: ## Run the verifier on its own test set of invented answers, and list every miss
	@$(RUN) python packages/answers/devtools/verifier_report.py

kaggle-notebook: ## Build the Kaggle notebook from packages/training. Commit the result
	@$(RUN) python packages/training/devtools/build_notebook.py
