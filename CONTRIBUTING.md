# Contributing to GENESIS CORE

Thanks for helping improve GENESIS CORE.

## Before making changes

1. Read the [README](README.md) and the relevant guides in [docs](docs/README.md).
2. Check the [roadmap](ROADMAP.md) and existing issues or pull requests to avoid duplicating work.
3. Keep the project local-first. Network services and remote providers should remain optional unless a change explicitly documents otherwise.
4. Preserve clear permission boundaries. New tools or actions that can modify files, run commands or access external services must have appropriate safeguards and tests.

## Development setup

GENESIS CORE supports Python 3.11 and newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[web,dev]"
```

## Validation

Before opening a pull request, run:

```bash
pytest -q
node --check src/genesis_core/static/studio/studio.js
```

If your change affects setup, tools, permissions, persistence, or user-facing workflows, add or update focused tests. Do not claim hardware or provider compatibility based only on mocks; document what was actually tested.

## Pull requests

- Keep each pull request focused on one coherent change.
- Explain the user-visible behavior and relevant design decisions.
- Link related issues and update documentation when behavior or setup changes.
- Include test results and mention any checks you could not run.
- Avoid committing credentials, local databases, model weights, virtual environments or generated build output.

## Code and documentation style

- Prefer small, readable Python modules and explicit interfaces.
- Keep optional dependencies optional.
- Use descriptive names and type hints where they improve clarity.
- Keep documentation paths, CLI commands and configuration examples synchronized with the implementation.
