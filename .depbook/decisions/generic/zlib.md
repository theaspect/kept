+++
versions = ["[1.4, 1.5)"]
scope = "build"
status = "approved"
date = 2026-12-26
[early]
"1.4" = "no registry gives its date; looked up: tagged 2026-11-05, well past 14 days (Q229)"
+++
TDLib uses it in `tdutils/td/utils/Gzip.cpp`: in-memory `deflate`/`inflate` only, never the `gz*` file API, so
CVE-2026-85091 would not reach us even in 1.3.2 (read from the code at TDLib `65497f38`). Built by the pinned vcpkg.

- **Approved 2026-12-14.**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
