+++
versions = ["[9.0.1, 9.1)"]
scope = "build"
status = "approved"
date = 2026-12-26
+++
Joins the separate video and audio streams YouTube serves above 360p into one MP4 for yt-dlp (`--ffmpeg-location`,
the 720p cap, Q199): a copy, no re-encoding. Only `ffmpeg.exe` is taken out of the zip, downloaded on demand beside
yt-dlp, never packed. Reuses the global analysis of 2026-11-10, the age and OSV checks redone.

- **Approved 2026-12-23 (Q201, "b").**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
