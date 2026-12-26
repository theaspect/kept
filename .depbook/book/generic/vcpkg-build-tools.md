+++
repository = ""
registry = ""
feeds = []
publisher = "various"
license = "various: Perl Artistic or GPL, NASM BSD-2-Clause, jom and MSYS2 GPL family"
reviewed = "d7174ea7ca8398c3aa270ce7d8e48470913fd71b"
checked = 2026-12-14
+++
Tools vcpkg downloads on its own while building, each pinned by SHA-512 at that vcpkg commit:

| Tool | Version | Source | Released |
| --- | --- | --- | --- |
| Strawberry Perl (portable) | 5.42.2.1 | github.com/StrawberryPerl/Perl-Dist-Strawberry | 2026-04-07 |
| NASM | 3.01 | nasm.us (mirrors nasm.dev, vcpkg.github.io) | 2025-10-10 |
| jom | 1.1.7 | download.qt.io (Qt) | 2026-03-31 |
| MSYS2: autoconf-wrapper, automake-wrapper, autoconf-archive, binutils, libtool, make, which, and their dependencies | as pinned | mirror.msys2.org | as pinned |

Licences not read for Perl and the MSYS2 packages.
