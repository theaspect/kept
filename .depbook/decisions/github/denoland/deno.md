+++
versions = ["[2.9.9, 3.0)"]
scope = "build"
status = "approved"
date = 2026-12-26
[accepted]
"GHSA-4c96-w8v2-p28j" = { reason = "not affected: the repository's advisory gives no upper bound, GitHub's reviewed one says >= 2.7.0, < 2.7.2; fixed in 2.7.2, we use 2.9.9 (Q229)" }
+++
Runs yt-dlp-ejs's challenge solver (yt-dlp's recommended runtime), downloaded on demand beside yt-dlp, never packed.

- The older advisories accepted: fixed in the pick; Deno runs only the solver script yt-dlp hands it, which imports
  nothing.
- **Approved 2026-12-23 (Q199, Q200).**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
