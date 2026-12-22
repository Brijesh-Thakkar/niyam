# 0002: CI and supply chain checks

**Status:** accepted, 23 December 2026. **Requirements:** SEC-22, SEC-23, PRD 10.7, 11.6, 15.4.

## Context

The repository is public, so anyone can open a pull request and run code in our CI. A hijacked package or action could steal a token or change what we ship. A secret pushed once must be treated as leaked, even if a later commit deletes it.

## Decision

- **Least access.** Workflows start with `permissions: {}`, and each job adds only what it needs. They use no repository secrets and never use `pull_request_target`.
- **Pinned code.** Actions are pinned to full commit SHAs, Python packages to hashes in `uv.lock`, and the uv and gitleaks downloads to SHA-256 values.
- **Wait 7 days.** uv and Dependabot both ignore newer releases. Dependabot's wait doesn't apply to security updates.
- **Secrets are checked twice.** A pre-commit hook scans staged changes, and blocks the commit if gitleaks is missing. CI scans the full history, because a local hook can be bypassed.
- **Four CI jobs:** `check`, `secrets`, `workflows` (zizmor) and `dependencies` (OSV-Scanner). CodeQL runs separately. A weekly run repeats the secret and dependency scans.
- **Same commands everywhere.** CI calls the Makefile where it can, so a failure can be repeated locally.

## Alternatives rejected

- **Version tags for actions.** A tag can be moved to malicious code. A commit SHA can't.
- **gitleaks-action.** It adds third-party code around a program we can download and verify ourselves.
- **Caching in CI.** A poisoned cache could carry code between runs, and installs are fast.
- **Trivy now.** Its main job here is scanning container images, and there is no container yet. Add it with the first one.

## Consequences

- A newly published vulnerability can fail an unrelated pull request. Fix it, or record an exception.
- A security fix under 7 days old also needs an `exclude-newer-package` entry for uv.
- The OSV-Scanner action is pinned, but it runs a container image chosen by tag, not by digest. We accept this because the job can only read public code.
- The gitleaks version and hash appear in two workflows and the hook, and Dependabot doesn't update them.
- These checks block merging only if branch protection on `main` requires them.
