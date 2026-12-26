# plugpoints - Development Guide

## What This Is

Extension points and plug-ins for Python, after Eclipse's platform: consumers declare points, plug-ins contribute by
id. One module, Python 3.12 or later, published on PyPI; Linux, macOS and Windows alike.

## Standard Library Only

plugpoints imports nothing but the standard library, and nothing of the projects that use it: a test checks both
(`test_it_imports_the_standard_library_alone`). Its build (`build_backend.py`) and upload (`publish.py`) are standard
library too, so building or publishing downloads nothing. A dependency needs the owner's yes first, with a trust
analysis.

## Layout

`src/plugpoints/__init__.py` the package; `tests/` one file per topic (the registry, the build, the upload);
`build_backend.py` the PEP 517 backend and build script; `publish.py` the upload; `.github/workflows/` CI and publish.

## Commands

- **Tests:** `python -m unittest` from the root.
- **Build:** `python build_backend.py --out dist`: the same bytes for the same tree.
- **Lint**, where the pinned tools are installed: `ruff check`, `ruff format --check`, `ty check src`.

## Rules

- **The README's example runs as written:** a test runs it; change both together.
- **A change to the API** (a method, a field) updates the README's tables in the same commit.
- **This repository is also a git subtree in kept** (`lib/plugpoints`): changes made there arrive as ordinary commits,
  each written to read well here.
- **After every push, watch its CI run to the end** and fix a red one at once.

## Dependencies

None, and its workflows use no action. A new one needs the owner's yes, with a trust analysis.

## Releases

The version is in `pyproject.toml` alone (Semantic Versioning). Push a tag `v<version>`: `publish.yml` checks the tag
against the version, tests, builds, and waits in the `pypi` environment for the owner's approval before uploading.

## Deliberate Differences

- **No dependency book:** it has no dependency and its workflows use no action, so there is nothing to approve or audit.
- **No lint job in CI yet:** it would install the linters here, which waits for the owner's yes.
