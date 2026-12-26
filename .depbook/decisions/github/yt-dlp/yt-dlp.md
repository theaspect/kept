+++
versions = ["[2026.12.06, 2027.12)"]
scope = "build"
status = "approved"
date = 2026-12-26
[accepted]
"GHSA-42h4-v29r-42qg" = { reason = "fixed in 2023.09.24, we use 2026.12.06; kept never passes --exec (Q240)" }
"GHSA-v8mc-9377-rwjj" = { reason = "fixed in 2023.07.06, we use 2026.12.06; no external downloader (Q240)" }
+++
Downloads the YouTube videos the archive links to that Telegram gave no file for (D202), run as its own program;
downloaded on demand into the data folder (D074), never packed. Cookies (Q200): none (the default), Firefox's, or a
cookies.txt file, chosen in Settings.

- The older advisories accepted: fixed in the pick, and kept uses none of those options (no `--exec`, no
  `--netrc-cmd`, no external downloader, its own output names).
- A later release gets the age and OSV checks, and its digest from GitHub, before it replaces this one.
- **Approved 2026-12-23 (Q199; Q200: "yes to all three downloads and all three cookie options").**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
