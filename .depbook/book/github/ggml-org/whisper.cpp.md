+++
repository = "https://github.com/ggml-org/whisper.cpp"
registry = ""
feeds = []
publisher = "ggml-org (Georgi Gerganov and team)"
license = "MIT"
reviewed = "v1.9.6"
checked = 2026-12-14
+++
Speech-to-text in C and C++. Since 2022-09-25; 56,165 stars, 6,423 forks, 100+ contributors, active (2026-12-14).
Release binaries downloaded about 290k to 520k times each. No package registry.

- `v1.9.6`: commit `96ec4d9823e9d0211944172da35f9f29134af990`, released 2026-11-23.
- OSV (by commit): CVE-2026-150756 (published 2026-12-13), an out-of-bounds read in `whisper_encode_internal`
  reached through **whisper-server**'s `offset_t` request parameter; CVSS 4.0 availability low (a crash); every
  version up to v1.9.6; no fix yet (issue 4213).
- Pulls in nothing: its `ggml` is vendored.
