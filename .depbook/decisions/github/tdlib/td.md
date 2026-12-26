+++
versions = ["[1.8.70, 1.9)"]
scope = "build"
status = "approved"
date = 2026-12-26
[early]
"v1.8.71" = "approved 2026-12-14 at 13 days old (Q4)"
+++
Telegram's own client library (D002), built from source into `tdjson.dll` and called through `ctypes` (D003): no
Windows binaries exist. Why the tag: the maintainers' own "known good" point.

- **Approved 2026-12-14 (Q4), before the two-week rule allowed:** `v1.8.71` was 13 days old.
- Built with one local patch (D020, `patches/tdlib-photo-preview-keeps-video.patch`): re-check it at every update.


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
