+++
repository = "https://github.com/microsoft/vcpkg"
registry = ""
feeds = []
publisher = "Microsoft"
license = "MIT"
reviewed = "d7174ea7ca8398c3aa270ce7d8e48470913fd71b"
checked = 2026-12-14
+++
The port scripts that download, verify (SHA-512) and build C and C++ libraries. Since 2016; 27.7k stars, 7.9k forks,
active (2026-12-14).

- Commit `d7174ea7` (2026-12-02): "[openssl] Switch back from EOL 3.6 to LTS 3.5 series (#54897)". At it: `openssl`
  3.5.10, `zlib` 1.4, `gperf` 3.3#1, `vcpkg-make` 2026-07-09#2, `vcpkg-cmake` 2026-11-09, `vcpkg-cmake-config`
  2026-07-21, `vcpkg-cmake-get-vars` 2025-05-29.
- The release tag `2026.10.16` pins OpenSSL 3.6.5 (end of life) and zlib 1.3.2 (CVE-2026-85091).
