# Security exceptions

PRD 11.6 blocks a release for any of these:

- a known critical or high vulnerability that has a fix
- an unreviewed high-severity CodeQL or Semgrep finding
- any secret scanner match
- an undocumented OWASP ZAP baseline finding of medium or higher
- a failing access, filter, verifier or limit test
- any critical success in the red-team suite

An exception needs a written reason and an expiry date in this table. The maintainer approves it in a pull request. After the expiry date, the finding blocks releases again.

CI is stricter for dependencies: any known vulnerability in `uv.lock` or `package-lock.json` fails the pull request, whatever its severity.

| Finding | Reason | Owner | Expiry date |
|---|---|---|---|

There are no exceptions.
