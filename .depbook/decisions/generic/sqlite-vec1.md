+++
versions = ["3.54.1"]
scope = "build"
status = "approved"
date = 2026-12-26
[early]
"3.54.1" = "no registry gives its date; looked up: SQLite 3.54.1 released 2026-10-16, well past 14 days (Q229)"
+++
The vector store for search by meaning (D053, Q55), inline in the archive. Built from SQLite 3.54.1's `vec1.c` (378
KB) with the installed MSVC (`cl /O2 /DNDEBUG /arch:AVX2 vec1.c -link -dll`) and that release's headers. Chosen over
sqlite-vec: the SQLite team's own code, active, with an approximate index for a larger archive.

- **Approved 2026-12-15 (Q55).**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
