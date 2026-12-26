+++
versions = ["[3.5.10, 3.6)"]
scope = "build"
status = "approved"
date = 2026-12-26
[early]
"3.5.10" = "approved 2026-12-14 before it was 14 days old (Q4)"
+++
TLS for TDLib, linked into `tdjson.dll`'s runtime (`libcrypto-3-x64.dll`, `libssl-3-x64.dll`), built by the pinned
vcpkg. 3.5 LTS only: the 3.6 that vcpkg's release tag pins is end of life.

- **Approved 2026-12-14 (Q4), before the two-week rule allowed** (3.5.10 passed on 2026-12-15).


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
