+++
versions = [">=0.17.6,<0.18"]
scope = "tool"
status = "approved"
date = 2026-12-26
+++
Lints and formats plugpoints' code (ruff check, ruff format), in CI's lint job and by hand; development only, never in the package. Pinned by hash in requirements-dev.txt, its Windows and Linux wheels. Below 1.0 a minor release may change its rules: a new minor gets its own look.

**Approved 2026-12-26** on the owner's yes; the analysis reused from kept's, its age and advisories checked again that day.
