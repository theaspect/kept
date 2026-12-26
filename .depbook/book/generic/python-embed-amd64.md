+++
repository = "https://github.com/python/cpython"
registry = "https://www.python.org/downloads/windows/"
feeds = []
publisher = "the Python Software Foundation"
license = "PSF-2.0"
reviewed = "3.14.11"
checked = 2026-12-15
+++
python.org's embeddable package for Windows. CPython on GitHub since 2017-02 (Python since 1991), 76,760 stars, a
release team. Bundled: OpenSSL (Apache-2.0), SQLite (public domain), libffi, expat, zlib, zstd, bzip2, liblzma,
Microsoft's `vcruntime140.dll` under its redistribution terms.

- 3.14.11 released 2026-12-08: `python-3.14.11-embed-amd64.zip`, 12.1 MB, SHA-256
  `52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964`. Its `.exe` and `.dll` are Authenticode-signed
  by the PSF; Sigstore bundles exist.
- 3.14.11 fixes 15 security issues, among them `socket.getaddrinfo` truncating hosts at a null byte (CVE 2026-116566).
- 3.12 has no Windows binaries after 3.12.10 (2025-04). OSV indexes CPython by commit only.
- Lacks tkinter, pip, venv, ensurepip and the tests.
