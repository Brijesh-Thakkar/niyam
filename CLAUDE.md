# Niyam: working rules for Claude Code

Niyam answers questions about Reserve Bank of India (RBI) rules. Every sentence is tied to an exact paragraph, for the right type of bank, on the right date. It refuses when the evidence is weak, and shows what changed when a rule changes. It also compares a small fine-tuned model with large API models on accuracy and cost. `docs/PRD.md` is the source of truth. Refer to its requirement IDs (such as COR-23), and do only the task you were given.

## Ten non-negotiables (word for word from the PRD)

1. The model never supplies rule text, paragraph numbers or dates that the user sees as RBI's words. Those come from the database.
2. Filter by type of bank and date **before** searching, never after.
3. No answer without a paragraph that supports it. Refusing is a correct outcome.
4. Drafts, repealed rules and rules not yet in force are never presented as current law.
5. No change reaches the public corpus until a person has approved it.
6. Fine-tuning teaches behaviour (cite, compare, refuse). It is never used to teach the rules themselves.
7. The scoring code and baselines exist before the answering pipeline does.
8. Test questions are never used for tuning or training.
9. No secret in the repository, logs, prompts or results. No long-lived cloud keys where OIDC works.
10. The product says on every page that it is a student project, is not affiliated with RBI, and is not legal advice.

## Guard check: run at the start of every session, before anything else

```bash
pwd; git status --short; git log --oneline
echo "HOME:"; findmnt -no TARGET,FSTYPE,VFS-OPTIONS -T "$HOME"
echo "REAL WRITABLE LOCATIONS:"
findmnt -rn -o TARGET,FSTYPE,VFS-OPTIONS | awk '$3 ~ /^rw/ && $2 !~ /^(tmpfs|ramfs|proc|sysfs|devtmpfs|devpts|mqueue|cgroup2?|autofs|nsfs)$/ {print $1, $2}' | sort -u | while read -r target type; do
  case "$target" in /var/lib/docker/*) [ -x /var/lib/docker ] || continue ;; esac
  echo "WRITABLE: $target $type"
done
```

It is GUARD ON only if all of these are true:

- `pwd` is `/home/brijesh-thakkar/niyam`.
- HOME is `tmpfs`, or its options start with `ro`.
- There is at least one WRITABLE line, and every one is `/home/brijesh-thakkar/niyam`, a path inside it, or exactly `/home/brijesh-thakkar/.claude/tmp/claude-1000`.

Anything else, including an error or empty output, is GUARD OFF. Stop and show the output.

Other projects' containers may be running. The command skips `nsfs`, which holds no files, and mounts under `/var/lib/docker` while that folder can't be entered. Never use, stop or inspect those containers.

## Hard boundary

- Work only inside this repository. Never create, edit, move or delete anything outside it: no home folder files, no global git, npm or uv config, no other projects.
- No sudo and no global installs. If a tool is missing, stop and give the command for the builder to run.
- Never edit `.claude/settings.local.json` or weaken the sandbox. If the sandbox blocks something you need, stop and explain.
- Never use Docker, D-Bus, systemd, an SSH agent or any other local socket to do something outside this repository.
- Don't push, create a GitHub repository, or call `gh`. The builder does that.

## Commit rule

- Work on a branch, merge by pull request with a merge commit, never squash.
- Commit after every smallest complete change: one file, one function with its tests, or one config change. Never batch unrelated changes.
- Stage files by name. Never use `git add .` or `git add -A`.
- Before each commit, run `git diff --cached --name-only` and check that it lists only files you meant to commit.
- `make check` must pass before every commit. Put a function and its tests in the same commit so no commit is broken.
- The pre-commit hook scans staged changes for secrets. Never bypass it with `--no-verify`.
- If gitleaks, zizmor or OSV-Scanner reports something, fix the cause. Never add an ignore rule or an exception without asking.
- Conventional commit messages. Never amend, squash, rebase or force.
- No commit message or pull request text may contain a `Co-Authored-By` line, a "Generated with" line, or any mention of Claude as an author.

**Sandbox placeholders.** Files such as `.bashrc`, `.gitconfig`, `.gitmodules`, `.idea`, `.vscode`, `.mcp.json` and `.zshrc` appear in `git status` inside the sandbox. Never stage, edit, delete or add them to `.gitignore`. If you need to create a file with one of those names, stop and ask. To check for a clean tree, use `git status --short --untracked-files=no`, and list any untracked file that isn't a placeholder.

## Commands

```bash
make setup    # install the locked dependencies into .venv and node_modules
make fmt      # format and apply safe lint fixes (changes files)
make lint     # Ruff lint
make types    # mypy strict
make test     # pytest with branch coverage
make web-lint web-types web-test  # ESLint, tsc and Vitest for apps/edge and apps/web
make check    # lint, format check, types and tests, for Python and TypeScript; never changes files
make secrets  # scan the full git history with gitleaks
make workflows  # scan .github with zizmor, offline
make audit    # both security scans
make api-demo # run the API and Postgres briefly, and show signed and unsigned requests
make site-demo # run the page, Worker, API and Postgres briefly, and check them
make kaggle-notebook  # rebuild the Kaggle notebook after any change in packages/training
make ingest PAGE=name FILE=path  # keep an RBI page that the builder saved from a browser
make originals # list the RBI pages that we keep in data/, and check every hash
make parse    # parse those pages: text to data/parsed/, counts to results/v0.1/parse.json
make release-build  # make a candidate release in the local Postgres, in data/postgres
make release-review release-publish release-rollback release-status  # RELEASE=name if there are several
make show ID="cb-kyc-2025/42(1)" DATE=2026-12-24  # one paragraph with its status, dates and basis
make check-dates    # show the switch of 1 April 2027 on a fake clock, in a temporary database
make pgvector         # build pgvector for this processor into .cache/, if the packaged one crashes
make check-questions  # compare the draft questions with the corpus, and count them
make export-questions # write the approved ones to evals/v0.1/, with the hash of the test labels
make check-verifier   # run the verifier on its own invented test set, and list every miss
make dev      # run the same programs at http://127.0.0.1:8787 until Ctrl-C
```

For the builder only: `make switch MODEL_CALLS=on|off RULE_TEXT=on|off`. It changes the production database, so never run it. Without a token, `make dev` is a demo with invented rules. Never give it a token.

For the builder and CI only: `make rbi-access`. For the builder only: `make fetch PAGES="name name"` or `PAGES=all`. Both open RBI's site. Never run them, and never open an RBI page with any tool.

For the builder only: `make release-approve`. Only a person approves a release, so never run it on real data, and never get around it.

For the builder only: `make review-questions`. Only a person approves a test question, so never write to `data/questions/reviews.json`.

For the builder only: `make embed`, `make eval-search`, `make ask` and `make eval-answers`. They need the Workers AI token. Test them with `fake_workers_ai.py`.

For the builder only: `make try-workers-ai`, `production-database`, `cloudflare-login`, `cloudflare-logout`, `deploy-edge` and `smoke`. Never run them, except `deploy-edge` with `DRY_RUN=1` and a random key in a temporary file. Never read the file in `NIYAM_SECRETS_FILE`. Only CI builds the image.

The Makefile uses uv and gitleaks from `.cache/bin/` and Node from `.cache/node/bin/` if they exist, otherwise from PATH. Caches and Python stay in `.cache/`, which git ignores. Run npm through the Makefile, or put `.cache/node/bin` first on PATH and set `npm_config_cache` to `.cache/npm`.

Database tests start their own Postgres 18 under `.cache/postgres` and delete it afterwards. To use another server, set `NIYAM_TEST_DATABASE_URL` to its superuser URL. It must be version 18 too. The tests create and drop databases and roles there, so never point it at a real one.

## Coding rules

- Typed Python that passes mypy strict. No bare `except`.
- No naive datetimes. Business code never calls `datetime.now()` or `date.today()`: take a `Clock` from `niyam_core.clock`.
- Store and compare instants in UTC. A legal date starts at 00:00 IST, which is 18:30 UTC the day before.
- No network in unit tests. Database tests use real Postgres, never SQLite or mocks.
- Every API route needs a rule in `niyam_api/access.py` (SEC-04). A change to request signing must also change `contracts/request-signing/`.
- The Worker forwards only the routes it names, builds each request from scratch, and checks each response strictly. The security headers live only in `apps/edge/src/security-headers.ts` (SEC-17).
- TypeScript is strict. Never put a string into the page as HTML (SEC-07), and never load anything from another site.
- npm packages use exact versions and never run install scripts. If one needs its script, stop and ask.
- A command that handles secrets runs inside `PrivateErrors` and reads them through `secrets_file` (both in `apps/api/devtools/`). A secret is never an argument, and never printed.
- The Worker gets `API_ORIGIN` from `make deploy-edge`, never from `wrangler.jsonc`. The owner's database address never goes to Render (SEC-19).
- `niyam_corpus/proof.py` checks that the parser lost nothing, so it never imports the parser, and its 99.5% is never lowered (COR-13). IDs come only from printed numbers. Problems are reported, never repaired.
- Fetch RBI pages only through `niyam_corpus.fetch.Fetcher`. Test it with the local server in `packages/corpus/devtools/` and invented pages. Never weaken its pace, its hosts or its stop at a block (COR-01, COR-04).
- A paragraph's status is never stored: `niyam_corpus.dates.status` works it out from the dates and a day (COR-23). Dates come only from the page's own words, with their basis. Sources that disagree, or none, give an unknown date and a line in the review.
- Every search path takes a `Scope`, and only `niyam_retrieval.corpus.in_force` makes one (RET-05). Never add a path without it. The searches without filters stay in `niyam_evals.baselines`, which no product code may import.
- Never store or log a question's text (ANS-14). Limits are checked and booked in one transaction, in `niyam_api/answer_store.py` (SEC-26).
- The demo is `apps/api/devtools/demo_api.py`. Never add a setting that starts it from `niyam_api`.
- The page links only to RBI's home page (LAW-01). The only outside address that it loads is Turnstile's.
- If a model call fails, search raises an error. It never returns a worse result (RET-04).
- Words shown as RBI's come from the database, never from a model (ANS-12). The verifier is code. Its test set never loses a hard case, and `results/v0.1/verifier.json` is written by `make check-verifier`.
- A prompt is a versioned file. After a change, update its hash in `test_prompts.py`.
- What a release holds never changes, and triggers in the database refuse it. A correction is a new version in a new release.
- **`packages/training` must never read, import or load test questions** (PRD 5.4). `packages/evals/tests/test_training_is_apart.py` fails if it can. Never weaken it.
- `evals/v0.1/split.json` never changes. Scores are counted in code, and always reported as counts (PRD 10.2). Label questions by `docs/annotation-guide.md`.
- `packages/training` has no GPU library in `uv.lock`, and nobody installs torch or downloads a model here. Only the builder runs `packages/training/kaggle/`, on Kaggle. Its code must work on Python 3.11.
- A new package in the workspace needs its `pyproject.toml` in `.dockerignore`, or the API's image can't be built.
- Never log query strings, bodies, headers, signatures, full IP addresses or the text of an error (OPS-02).
- Write the tests first. Never weaken a check to make a test pass.
- `data/` holds RBI's original pages, and git ignores it. You may read it, but never copy its text into a tracked file, a commit message or a report (LAW-04). The only exception is short extracts for tests (COR-14).
- Never write RBI rule text from memory. It comes only from the stored corpus.
- Never invent results. Don't say something passed without showing its output.
- Look up current stable versions, and pin them in `uv.lock` or `package-lock.json`. Skip releases from the last 7 days unless they fix a security problem (SEC-23).

## Target layout (PRD 5.4)

Create a folder only when it has content.

```text
niyam/
  CLAUDE.md  README.md  SECURITY.md  LICENSE
  docs/            PRD.md  threat-model.md  annotation-guide.md  rbi-permission.md  adr/  learning/  runbooks/
  apps/
    api/           FastAPI service
    edge/          Cloudflare Worker
    web/           React app
    slm/           Modal app: vLLM behind a one-route proxy
  packages/
    core/          schemas, IDs, dates, canonical JSON
    corpus/        fetch, parse, version, compare, release
    retrieval/     filters, BM25, vectors, fusion, rerank
    answers/       question checks, prompts, writer, verifier, support check
    alerts/        change detection and change cards
    evals/         scoring, baselines, statistics, red team
    training/      dataset builder, LoRA training
  results/         committed evaluation results with metadata
  .github/workflows/
```
