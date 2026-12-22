# Niyam

Niyam is a copilot for Reserve Bank of India (RBI) rules. It is designed to answer a question with the exact paragraph that applies, for the right type of bank, on the right date, and to refuse when the evidence is weak.

> **Notice:** This is a student project. It is not affiliated with RBI, and it is not legal advice.

**Status: in development.** There is no public site and there are no results yet. The full plan is in [docs/PRD.md](docs/PRD.md).

## Run the checks

You need `make` and [uv](https://docs.astral.sh/uv/). To install uv inside this repository only, run these two lines from its root:

```bash
mkdir -p .cache/bin
curl -LsSf https://astral.sh/uv/0.13.15/install.sh | env UV_UNMANAGED_INSTALL="$PWD/.cache/bin" sh
```

Then:

```bash
make setup    # install the locked dependencies
make check    # lint, format check, types and tests
```

The Makefile uses `.cache/bin/uv` if it exists, otherwise `uv` on your PATH. Downloads stay in `.cache/`, which git ignores.

## Licence

The [MIT licence](LICENSE) covers the source code in this repository only. It does not cover text published by the Reserve Bank of India or any other third party.
