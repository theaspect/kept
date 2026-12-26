+++
repository = "https://github.com/madler/zlib"
registry = ""
feeds = []
publisher = "Mark Adler"
license = "Zlib"
reviewed = "1.4"
checked = 2026-12-14
+++
Compression. Since 1995. https://zlib.net.

- 1.4 tagged 2026-11-05. It holds the upstream fix of CVE-2026-85091: a heap buffer overflow in `gz_write` after a
  failed `write()` (CVSS 4.0: integrity and availability high, attack complexity high), in 1.3.2.
- OSV: none for `v1.4`.
