+++
repository = "https://sqlite.org/vec1.html"
registry = ""
feeds = []
publisher = "the SQLite developers"
license = "public domain"
reviewed = "3.54.1"
checked = 2026-12-15
+++
SQLite's own vector extension, the `vec1` virtual table: one C file, `ext/vec1/vec1.c` in SQLite's tree (begun
2026-02-04), under SQLite's blessing. Manual: https://sqlite.org/vec1doc.html.

- Not in SQLite's release notes, but shipped in the release source trees: 3.54.1 (2026-10-16) and 3.55.0 (2026-12-07)
  both carry `VEC1_VERSION "0.8"`. Young ("more and better testing" is on its roadmap).
- Exact search (no index or a flat one) or approximate (IVFADC with optional OPQ/PQ, trained with `vec1_train()`); L2
  or cosine; metadata columns filtered inside the search; float32 vectors only.
- The newest SQLite API it calls is `sqlite3_vtab_in` (3.38). OSV: none. Pulls in nothing.
