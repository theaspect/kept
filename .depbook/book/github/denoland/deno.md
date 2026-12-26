+++
repository = "https://github.com/denoland/deno"
registry = ""
feeds = []
publisher = "Deno Land Inc."
license = "MIT"
reviewed = "v2.9.9"
checked = 2026-12-23
+++
A JavaScript runtime. Since 2018-05-15; 109k stars, many maintainers (2026-12-23).

- v2.9.9 released 2026-12-09: `deno-x86_64-pc-windows-msvc.zip`, 44,360,302 bytes, SHA-256
  `efdeb5d780faba02b4af2dddaaae6b360c188f97f0e43774df56e0240b7aeade` (GitHub's digest). Inside `deno.exe`,
  101,419,296 bytes, SHA-256 `0c4af03c7512cd49fb3133539a75d4df13359ea4dc60fbf0029c8303ec061b88`.
- OSV (2026-12-23): none for 2.9.9 (crates.io `deno`). 39 older entries, fixed by 2.8.1: permission bypasses, Windows
  command injection through `spawn`, sandbox escapes.
- Fetches nothing unless a script imports modules.
