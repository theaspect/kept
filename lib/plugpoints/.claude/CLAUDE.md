# plugpoints - Development Guide

## What This Is

Extension points and plug-ins for Python, after Eclipse's platform and OSGi (what is alike and what differs:
`.claude/specs/30-OSGI.md`): consumers declare points, plug-ins contribute by id. One module, Python 3.12 or later,
published on PyPI; Linux, macOS and Windows alike.

## Standard Library Only

plugpoints imports nothing but the standard library, and nothing of the projects that use it: a test checks both
(`test_it_imports_the_standard_library_alone`). Its build (`build_backend.py`) and upload (`publish.py`) are standard
library too, so building or publishing downloads nothing. A dependency needs the owner's yes first, with a trust
analysis.

## Layout

`src/plugpoints/__init__.py` the package; `tests/` one file per topic (the registry, the build, the upload);
`build_backend.py` the PEP 517 backend and build script; `publish.py` the upload; `.github/workflows/` CI and publish;
`.claude/specs/20-DECISIONS.md` the decisions, newest on top: log a new one there, never in kept's log.

## Commands

- **Tests:** `python -m unittest` from the root.
- **Build:** `python build_backend.py --out dist`: the same bytes for the same tree.
- **Lint, as CI does:** once, `python -m venv .venv` and `.venv/Scripts/python -m pip install --require-hashes
  --no-deps --only-binary :all: -r requirements-dev.txt`; then `ruff check`, `ruff format --check`, `ty check src`,
  `python -m coverage run -m unittest` with `.venv`'s tools, never the PATH's.

## Rules

- **The README's example runs as written:** a test runs it; change both together.
- **A change to the API** (a method, a field) updates the README's tables in the same commit.
- **This repository is also a git subtree in kept** (`lib/plugpoints`): changes made there arrive as ordinary commits,
  each written to read well here.
- **After every push, watch its CI run to the end** and fix a red one at once.

## Dependencies

None in the package, and its workflows use no action. The development tools (ruff, ty, coverage) are approved in
depbook (`.depbook/`; its copy in `.claude/skills/depbook/` is changed only in its own repository, theaspect/depbook):
CI runs `depbook lint` and `depbook audit`, and `depbook.yml` runs `stale` and `advisories --used` each week. A new
one needs the owner's yes, with a trust analysis.

## Releases

The version is in `pyproject.toml` alone (Semantic Versioning). Push a tag `v<version>`: `publish.yml` checks the tag
against the version, tests, builds, and waits in the `pypi` environment for the owner's approval before uploading.
