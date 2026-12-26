+++
versions = ["[1.9.6, 1.10)"]
scope = "tool"
status = "approved"
date = 2026-12-26
[accepted]
"CVE-2026-150756" = { reason = "only whisper-cli is built; whisper-server, the only way in, never is" }
+++
Transcribes videos without captions (D046, Q43): `whisper-cli` only, one WAV file per run, no network port. Built with
the installed MSVC, CMake and Ninja, with the Vulkan backend.

- CVE-2026-150756 excluded: the server is never built.
- **Approved 2026-12-14 (Q43).**


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
