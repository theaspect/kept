# Allowlist: third-party tools, plugins and packages

Approved items for this project, each with a version range and a dated trust analysis. A version inside the range is
pre-approved; anything else goes through the global CLAUDE.md §New dependencies first. Inside a range, the version
actually picked still gets the age check (at least two weeks old) and an [OSV](https://osv.dev) query, for it and for
everything it resolves to.

**Status** is *approved* or *proposed*. *Proposed* means awaiting the user's yes: do not fetch, build or run it.
**Scope** is *build* (compiled into what we ship: `tdjson.dll` and the DLLs beside it) or *tool* (runs only on the
developer machine during the build).

| Item | Versions | Scope | Status | License |
| --- | --- | --- | --- | --- |
| [TDLib](#tdlib) | `[1.8.70, 1.9)`, pick: tag `v1.8.71` | build | approved 2026-12-14, before the two-week rule allowed (Q4) | BSL-1.0 |
| [vcpkg registry](#vcpkg-registry) (port scripts, by commit) | commit `d7174ea7` (2026-12-02) or later | tool | approved 2026-12-14, before the two-week rule allowed (Q4) | MIT |
| [vcpkg tool](#vcpkg-tool) (`vcpkg.exe`) | `2026-11-30` or later | tool | approved 2026-12-14, before the two-week rule allowed (Q4) | MIT |
| [OpenSSL](#openssl) (3.5 LTS only) | `[3.5.10, 3.6)` | build | approved 2026-12-14, before the two-week rule allowed (Q4) | Apache-2.0 |
| [zlib](#zlib) | `[1.4, 1.5)` | build | approved 2026-12-14 | Zlib |
| [gperf](#gperf) | `[3.3, 3.4)` | tool | approved 2026-12-14 | GPL-3.0-or-later |
| [vcpkg-fetched build tools](#vcpkg-fetched-build-tools) (Strawberry Perl, NASM, jom, MSYS2 packages) | as the vcpkg commit pins them, by SHA-512 | tool | approved 2026-12-14 | various, see entry |
| [whisper.cpp](#whispercpp) (`whisper-cli` only) | `[1.9.6, 1.10)`, pick: tag `v1.9.6` | tool | approved 2026-12-14 (Q43) | MIT |
| [Whisper model](#whisper-model) (`ggml-large-v3-turbo-q5_0.bin`) | as pinned by SHA-256 | tool | approved 2026-12-14 (Q43) | MIT |
| [llama.cpp](#llamacpp) (`llama.dll`, `llama-embedding`, `llama-server`) | pick: tag `b12870` | tool | approved 2026-12-15 (Q55) | MIT |
| [Embedding model](#embedding-model) (`Qwen3-Embedding-0.6B-Q8_0.gguf`) | as pinned by SHA-256 | tool | approved 2026-12-15 (Q55) | Apache-2.0 |
| [Larger embedding model](#larger-embedding-model) (`Qwen3-Embedding-4B-Q4_K_M.gguf`) | as pinned by SHA-256 | tool | approved 2026-12-15 (Q56), the default; the 0.6B selectable | Apache-2.0 |
| [vec1](#vec1) (SQLite's own vector extension, `ext/vec1/vec1.c`) | as released with SQLite, pick: SQLite 3.54.1's (vec1 0.8) | build | approved 2026-12-15 (Q55) | public domain |
| [sqlite-vec](#sqlite-vec) (loadable extension, built from the amalgamation) | `[0.1.9, 0.2)`, pick: `v0.1.9` | build | alternative, not proposed (vec1 chosen, Q55) | Apache-2.0 / MIT |
| [Tesseract OCR](#tesseract-ocr) (Linux image: OCR) | Debian trixie `tesseract-ocr` 5.5.0-1+b1, `tesseract-ocr-rus`/`-eng` 1:4.1.0-2 | build (Docker) | approved 2026-12-15 (Q71) | Apache-2.0 |
| [FFmpeg](#ffmpeg) (Linux image: decoding) | Debian trixie-security `ffmpeg` 7:7.1.6-0+deb13u1 | build (Docker) | approved 2026-12-15 (Q71) | GPL-2+ (Debian's build) |
| [Vision models](#vision-models) (`Qwen3.5-4B-Q4_K_M` + `mmproj-F16`, `Qwen3.5-0.8B-Q8_0` + `mmproj-F16`) | as pinned by SHA-256 | tool | approved 2026-12-15 (Q72), for the comparison with Windows OCR | Apache-2.0 |
| [Lit](#lit) (`lit` 3.3.3, `lit-html` 3.3.3, `lit-element` 4.2.2, `@lit/reactive-element` 2.1.2) | exact versions, by npm integrity | build (vendored) | approved 2026-12-15 (Q74) | BSD-3-Clause |
| [Web Awesome](#web-awesome) (`@awesome.me/webawesome` 3.15.0, `dist-cdn/` only) | exact version, by npm integrity | build (vendored) | approved 2026-12-15 (Q74) | MIT |
| [Python, embeddable](#python-embeddable) (python.org `embed-amd64` zip) | `[3.14.11, 3.15)`, pick 3.14.11 | build (shipped in the Windows app) | approved 2026-12-15, the two-week rule waived (Q82) | PSF-2.0 |
| [ONNX Runtime](#onnx-runtime) (`onnxruntime.dll` from Microsoft's CPU zip) | `[1.32.0, 1.33)`, pick: `v1.32.0` | tool (downloaded on demand) | approved 2026-12-20 (Q163) | MIT |
| [Face models](#face-models) (YuNet `face_detection_yunet_2026may.onnx`, SFace `face_recognition_sface_2021dec.onnx`) | as pinned by SHA-256 | tool (downloaded on demand) | approved 2026-12-20 (Q163) | MIT / Apache-2.0 |
| [Vulkan build pieces](#vulkan-build-pieces) (vcpkg ports: vulkan-headers, vulkan-loader, shaderc, glslang, spirv-tools, spirv-headers) | as the vcpkg commit pins them (1.4.363.0 set, shaderc 2026.2) | tool | approved 2026-12-14 (Q44) | Apache-2.0 / BSD / MIT |
| [ruff](#ruff) | `>=0.17.6,<0.18`, pick 0.17.6 | tool (development only, never in the app) | approved 2026-12-21 (Q182) | MIT |
| [coverage.py](#coveragepy) | `>=7.18.0,<8`, pick 7.18.0 | tool (development only, never in the app) | approved 2026-12-21 (Q182) | Apache-2.0 |
| [GitHub Actions: checkout, cache, upload-artifact](#github-actions) | by commit SHA: checkout v7.0.1, cache v6.1.0, upload-artifact v7.0.2 | tool (CI only) | approved 2026-12-21 (Q182) | MIT |
| [ty](#ty) | `>=1.2.0,<2`, pick 1.2.0 | tool (development only, never in the app) | approved 2026-12-21 (Q187) | MIT |
| [yt-dlp](#yt-dlp) (`yt-dlp.exe`, the Windows standalone; bundles yt-dlp-ejs) | `[2026.12.06, 2027.12)`, pick: `2026.12.06` | tool (downloaded on demand) | approved 2026-12-23 (Q199, Q200) | Unlicense; the exe as built GPL-3.0-or-later |
| [Deno](#deno) (`deno.exe`, runs yt-dlp-ejs's challenge solver) | `[2.9.9, 3.0)`, pick: `v2.9.9` | tool (downloaded on demand) | approved 2026-12-23 (Q199, Q200) | MIT |
| [FFmpeg for yt-dlp](#ffmpeg-for-yt-dlp) (Windows: `ffmpeg.exe` from Gyan's essentials build) | `[9.0.1, 9.1)`, pick: `9.0.2` | tool (downloaded on demand) | approved 2026-12-23 (Q201) | GPL-3.0-or-later (Gyan's build) |

**Licenses read from the license file at the picked version (2026-12-14):** TDLib `LICENSE_1_0.txt` (Boost 1.0),
vcpkg `LICENSE.txt` (MIT), OpenSSL `LICENSE.txt` (Apache-2.0), zlib `LICENSE` (zlib), NASM `LICENSE` (BSD-2-Clause),
jom `LICENSE.GPL` (GPL). gperf: GPL v3, read from the copyright file vcpkg installed
(`installed/x64-windows/share/gperf/copyright`) after the build (savannah returned HTML instead of `COPYING`). Strawberry Perl and the MSYS2 packages
not read (build-time tools).

**Python side:** standard library only (`ctypes`, `json`, `sqlite3`). No pip packages.

## Why this set

TDLib is Telegram's own client library (decision D002). Python talks to its JSON interface through `ctypes` (D003),
so no third-party Python wrapper. TDLib has no official Windows binaries: it is built from source with the MSVC,
CMake 3.31.6 and Ninja that Visual Studio 2022 already has, and OpenSSL, zlib and gperf come from vcpkg (TDLib's
documented Windows route).

**The two-week rule (checked 2026-12-14):** every pick passes by **2026-12-16**, the day the vcpkg commit turns 14
days old. TDLib `v1.8.71` and OpenSSL 3.5.10 pass on 2026-12-15. **The user approved the set on 2026-12-14, before
those dates (Q4):** an exception for TDLib, the vcpkg commit, the vcpkg tool and OpenSSL.

## TDLib

The client library: MTProto, encryption, local database, updates. Built into `tdjson.dll`.

**Why tag `v1.8.71`:** TDLib tags rarely (`v1.8.0`, then `v1.8.71`); the tag is the maintainers' own "known good"
point. Commit `b04fce43724cbbe58646f8a1966bb8fc9c3c2a6d`, 2026-12-01, 13 days old on 2026-12-14. Fallback today:
the last commit of 1.8.70, `65497f383db83e9ef9ab70df2527f12c54918e2e` (2026-11-21, before "Update version to 1.8.71").
Versions bump every 2 to 3 weeks (1.8.68 on 10-08, 1.8.69 on 10-20, 1.8.70 on 11-07, 1.8.71 on 11-21, 1.8.72 on
12-08); master is at 1.8.72.

**Trust analysis (2026-12-14):** the `tdlib` organization (Telegram), https://github.com/tdlib/td,
https://core.telegram.org/tdlib. Since 2017-12-31, 9.4k stars, 2.3k forks, 95 contributors, not archived, last push
2026-12-10. **One main developer:** `levlam` has 18,150 of about 18,900 commits and all of the last 100 (2026-12-04
to 12-10); the next is `arseny30` with 545. Same single-person shape as Telethon, but inside Telegram's organization.
No package registry, so no download counts.
- OSV: none for `v1.8.71` or the 1.8.70 commit (ecosystem GIT and by commit); no TDLib entry at all.
- Pulls in: OpenSSL, zlib (linked), gperf (build time only).
- **Built with one local patch** (D020): `patches/tdlib-photo-preview-keeps-video.patch`, our own code; re-check it
  at every TDLib update.

## vcpkg registry

`microsoft/vcpkg`: the port scripts that download, verify (SHA-512) and build OpenSSL, zlib and gperf. Used as a
local clone pinned to one commit, so the versions below are fixed by that commit.

**Why commit `d7174ea7ca8398c3aa270ce7d8e48470913fd71b` (2026-12-02):** "[openssl] Switch back from EOL 3.6 to LTS
3.5 series (#54897)". The newest release tag, `2026.10.16`, pins OpenSSL 3.6.5 (out of support, below) and zlib
1.3.2 (CVE-2026-85091, below). At this commit: `openssl` 3.5.10, `zlib` 1.4, `gperf` 3.3#1, `vcpkg-make`
2026-07-09#2, `vcpkg-cmake` 2026-11-09, `vcpkg-cmake-config` 2026-07-21, `vcpkg-cmake-get-vars` 2025-05-29. No later
commit has changed openssl, zlib or gperf (checked 2026-12-14).

**Trust analysis (2026-12-14):** Microsoft, https://github.com/microsoft/vcpkg. Since 2016, 27.7k stars, 7.9k
forks, MIT, active (last push 2026-12-12).

## vcpkg tool

`vcpkg.exe` from https://github.com/microsoft/vcpkg-tool. The registry commit expects release `2026-11-30`
(`scripts/vcpkg-tool-metadata.txt`). Visual Studio bundles `2025-11-19`, a year older: try it first, and use
`bootstrap-vcpkg.bat` (which downloads `2026-11-30`) only if it fails.

**Trust analysis (2026-12-14):** Microsoft, MIT. Release `2026-11-30` published 2026-11-30T19:47Z. The metadata pins
SHA-512 sums for the macOS and Linux binaries but **not for Windows**: the bootstrap downloads `vcpkg.exe`
unverified, relying on HTTPS from GitHub and Microsoft's Authenticode signature (check it with
`Get-AuthenticodeSignature`).

## OpenSSL

TLS and crypto for TDLib. Linked into `tdjson.dll`'s runtime (`libcrypto-3-x64.dll`, `libssl-3-x64.dll`).

**Why 3.5.10, not 3.6.5:** openssl-library.org/source lists 3.5 (LTS, supported to **2030-04-08**), 4.0 and 4.1 as
supported, and states that unlisted series are out of support: **3.6 is end of life**. OpenSSL does not assess EOL
series, so the 12 advisories published 2026-11-10 to 12-01 against 3.5 (all *Low*) most likely affect 3.6.5 too and
will never be fixed there. 3.5.10 was released 2026-12-01.

**Trust analysis (2026-12-14):** OpenSSL Foundation and Corporation, https://github.com/openssl/openssl,
https://openssl-library.org. Since 1998, Apache-2.0.
- OSV: none for `openssl-3.5.10`. openssl-library.org's list: every 2026 advisory affecting 3.5 is fixed in 3.5.10;
  the newest entries are dated 2026-12-01.

## zlib

Compression. TDLib uses it in `tdutils/td/utils/Gzip.cpp` (in-memory `deflate`/`inflate` only).

**Why 1.4:** vcpkg's 1.3.2 port carried CVE-2026-85091 until a patch on 2026-11-04; 1.4 contains the upstream fix.
zlib 1.4 was tagged 2026-11-05; vcpkg moved to it on 2026-11-13.

**Trust analysis (2026-12-14):** Mark Adler, https://github.com/madler/zlib, https://zlib.net. Since 1995, Zlib
license. OSV: none for `v1.4`.

| Package (version) | Advisory | What it lets an attacker do | How it reaches us | Real risk | Fix | Fix age | OSV of fix |
| --- | --- | --- | --- | --- | --- | --- | --- |
| zlib (1.3.2, in vcpkg `2026.10.16`) | CVE-2026-85091, heap buffer overflow in `gz_write` after a failed `write()` (CVSS 4.0: integrity and availability high, attack complexity high) | Corrupt heap memory when a gz file write fails and the caller writes again | Not reached: TDLib's zlib wrapper calls only `deflate*`/`inflate*` (`Gzip.cpp`, read from the code at `65497f38`), not the `gz*` file API | None for us | zlib 1.4 (minor) | 39 days | none |

## gperf

GNU perfect hash generator. TDLib's build runs it to generate lookup tables (MIME types); nothing of gperf is linked.

**Trust analysis (2026-12-14):** GNU project, https://www.gnu.org/software/gperf/,
https://ftp.gnu.org/gnu/gperf/. Since 1989, GPL-3.0-or-later. 3.3 released 2025-04-20. OSV: none for `v3.3`.
- Building it on Windows needs `vcpkg-make`, which fetches MSYS2 packages (next entry).

## vcpkg-fetched build tools

vcpkg downloads these on its own while building the ports above, each pinned by SHA-512 in the registry commit.
They run only on this machine during the build.

| Tool | Version | Source | Released | Needed by |
| --- | --- | --- | --- | --- |
| Strawberry Perl (portable) | 5.42.2.1 | github.com/StrawberryPerl/Perl-Dist-Strawberry | 2026-04-07 | OpenSSL's `Configure` |
| NASM | 3.01 | nasm.us (mirrors nasm.dev, vcpkg.github.io) | 2025-10-10 | OpenSSL's assembly |
| jom | 1.1.7 | download.qt.io (Qt) | 2026-03-31 | OpenSSL's parallel `nmake` |
| MSYS2: `autoconf-wrapper`, `automake-wrapper`, `autoconf-archive`, `binutils`, `libtool`, `make`, `which`, plus their MSYS2 dependencies | as pinned | mirror.msys2.org | as pinned | gperf's autotools build |

Licenses not yet read (Perl: Artistic or GPL; NASM: BSD-2-Clause; jom and MSYS2 packages: various GPL family; all
build-time only).

## whisper.cpp

Speech-to-text for videos without captions (D046, Q43): `whisper-cli` transcribes one WAV file per run.

**Trust analysis (2026-12-14):** ggml-org (Georgi Gerganov and team), https://github.com/ggml-org/whisper.cpp; no
package registry (GitHub source releases). Since 2022-09-25, 56,165 stars, 6,423 forks, 100+ contributors (the
maintainer list is not public), not archived, last push 2026-12-11. Release binaries downloaded about 290k to 520k
times per release. MIT.
- **Pick: tag `v1.9.6`**, commit `96ec4d9823e9d0211944172da35f9f29134af990`, released 2026-11-23 (21 days old).
- **OSV (by commit):** one hit, [CVE-2026-150756](https://nvd.nist.gov/vuln/detail/CVE-2026-150756), published
  2026-12-13: an out-of-bounds read in `whisper_encode_internal` reached through **whisper-server**'s `offset_t`
  request parameter; CVSS 4.0 availability-low (a crash), affects every version up to v1.9.6, no fix yet
  ([issue 4213](https://github.com/ggml-org/whisper.cpp/issues/4213)). **Verdict: excluded, not accepted:** only the
  `whisper-cli` target is built and run (one file per run, no network port); the server is never built.
- Pulls in: nothing; its `ggml` library is vendored in the source. Built with the installed MSVC, CMake and Ninja,
  CPU only (no CUDA, no Vulkan).

## Whisper model

The weights `whisper-cli` reads.

**Trust analysis (2026-12-14):** ggerganov, https://huggingface.co/ggerganov/whisper.cpp: OpenAI's Whisper weights
converted to ggml. Repository since 2023-03-22, 1,724 likes; files unchanged since 2024-10-29. MIT.
- **Pick: `ggml-large-v3-turbo-q5_0.bin`**, 574 MB, SHA-256
  `394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2` (published in the repository; checked after the
  download). Data, not code: read by whisper.cpp.
- OSV: not applicable (no package); none for the repository.

## Vulkan build pieces

**Trust analysis (2026-12-14):** the build-time pieces of whisper.cpp's Vulkan backend (`GGML_VULKAN`), so
`whisper-cli` runs on the RTX 3050 Ti through its own Vulkan driver, without NVIDIA's CUDA toolkit. Built from source
by the pinned vcpkg (commit `d7174ea7`, already approved), each source checked by the SHA-512 in its port; installed
only under `third_party/vcpkg/installed/`. At run time `whisper-cli` uses the drivers' own `vulkan-1.dll`.

| Port | Version at d7174ea7 | Upstream | License |
| --- | --- | --- | --- |
| vulkan-headers | 1.4.363.0 (tag dated 2026-09-18) | KhronosGroup/Vulkan-Headers, since 2018, 1.1k stars | Apache-2.0 / MIT |
| vulkan-loader | 1.4.363.0 | KhronosGroup/Vulkan-Loader | Apache-2.0 |
| shaderc (`glslc`) | 2026.2 | google/shaderc, since 2015, 2.2k stars | Apache-2.0 |
| glslang | 16.6.0 | KhronosGroup/glslang, 3.6k stars | BSD-3-Clause and others |
| spirv-tools | 1.4.363.0 | KhronosGroup/SPIRV-Tools | Apache-2.0 |
| spirv-headers | 1.4.363.0 | KhronosGroup/SPIRV-Headers | MIT-like (Khronos) |

- **Age:** the 1.4.363.0 set dates from 2026-09 (about three months).
- **OSV (OSS-Fuzz):** glslang 2 entries (2024), spirv-tools 10 (newest 2025-06), shaderc 8 (newest OSV-2026-1137,
  an invalid free in glslang's preprocessor, fixed upstream 2026-11-27, probably still in this version),
  vulkan-loader 1 (2023). All are crashes on malformed shader input found by fuzzing. **Verdict: accepted:** `glslc`
  only compiles whisper.cpp's own shader sources, once, at build time; no outside input reaches it.
- Pulls in: nothing beyond the six ports (and vcpkg's own CMake helper ports).

## llama.cpp

Embeddings for search by meaning (D053): `llama.dll` loaded into the viewer through ctypes (mode `load`), the
`llama-embedding` tool (mode `cli`), `llama-server` (mode `server`). The same pinned build for all three.

**Trust analysis (2026-12-15):** ggml-org (Georgi Gerganov and team), https://github.com/ggml-org/llama.cpp; no
package registry (GitHub source releases, a numbered `bNNNNN` tag per merge). Since 2023-03-10, 139,245 stars, 27,179
forks, hundreds of contributors (top: ggerganov 2,143 commits, ngxson 740, JohannesGaessler 414, CISC 411, slaren
362), not archived, last push 2026-12-14. MIT.
- **Pick: tag `b12870`**, commit `c2d2fc6a1066f773b57ff63d4aaec32132240186`, released 2026-11-30 (15 days old). The
  newest is `b13267` (2026-12-14).
- **Its build fetched an unapproved web UI (found 2026-12-15, fixed):** with `LLAMA_BUILD_UI=OFF`, a second switch,
  `LLAMA_USE_PREBUILT_UI` (on by default), still made CMake download a prebuilt chat UI (`dist.tar.gz`, 2.7 MB) from
  Hugging Face (`ggml-org/llama-ui`) and compile it into `llama-server`. Never served (kept starts it with
  `--no-webui`), but not approved and not checked. `build-llama.cmd` now passes `-DLLAMA_USE_PREBUILT_UI=OFF`; the
  fetched files were deleted and llama-server rebuilt with an empty UI (checked: no UI assets in the binary). A new
  llama.cpp pin: check its CMake for other build-time downloads (`file(DOWNLOAD`, `FetchContent`) before building.
- **OSV (by commit):** none. **GitHub advisories** of the repository, 13 in all; the four from 2026 are fixed before
  `b12870`: GHSA-3p4r-fq3f-q74v (GGUF `mem_size` overflow, high, fixed in b8146), GHSA-96jg-mvhq-q7q7 (GGUF tensor
  parsing, high, fixed in b7824), GHSA-8947-pfff-2f3c (llama-server out-of-bounds write, low, fixed in c78fb90);
  GHSA-j8rj-fmpv-wcxw (unauthenticated RCE in the **RPC backend**, critical, versions up to b7991, no patched version
  listed). **Verdict: accepted, the RPC backend excluded:** `GGML_RPC` stays off (its default), so it is never built.
  The older ones (2024-2025: GGUF parsing, tokenizer, RPC) are all fixed long before. Most concern malicious model
  files: we load only the one model pinned by SHA-256 below.
- Pulls in: `ggml` (in the source tree), and for `llama-server` its vendored cpp-httplib and nlohmann/json; Vulkan
  through the approved [Vulkan build pieces](#vulkan-build-pieces). Built with the installed MSVC, CMake and Ninja;
  `LLAMA_CURL` off (no downloads by the tools).
- The ctypes binding follows `llama.h` of this exact tag (structs by value): every upgrade re-checks it.

## Embedding model

`Qwen3-Embedding-0.6B-Q8_0.gguf` from https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF (Qwen, Alibaba's own
release), 639,150,592 bytes, SHA-256 `06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439`. Apache
2.0. Repository created 2025-06-05, last changed 2025-07-14; about 270k downloads a month, 588 likes (2026-12-15).
1024-dimension vectors, multilingual (Russian and English mixed), up to 32k tokens per input. Data, not code; loaded
only by the pinned llama.cpp, checked against its SHA-256 before use.

## Larger embedding model

`Qwen3-Embedding-4B-Q4_K_M.gguf` from https://huggingface.co/Qwen/Qwen3-Embedding-4B-GGUF (Qwen's own release),
2.50 GB, SHA-256 `2b0cf8f17b4c723c27303015383c27ec4bf2d8314bb677d05e920dd70bb0f16b`. Apache 2.0. Repository created
2025-06-05, last changed 2025-08-03; about 88k downloads a month (2026-12-15). 2560-dimension vectors (Matryoshka:
the first 1024 are a usable vector on their own), 32k tokens. MTEB multilingual, from the model card: mean 69.45
against 64.33 for the 0.6B (retrieval 69.60 against 64.64). Fits the 4 GB RTX 3050 Ti at Q4_K_M with room for its
buffers (Q5_K_M 2.89 GB is tighter, Q8_0 4.28 GB does not fit); the 8B does not fit (4.68 GB at Q4_K_M). Data, not
code; loaded only by the pinned llama.cpp, checked against its SHA-256 before use.

## vec1

Vector store (D053, Q55): SQLite's own vector extension, the `vec1` virtual table, a loadable extension built from one
C file, inline in the archive by default.

**Trust analysis (2026-12-15):** the SQLite developers (https://sqlite.org/vec1.html, manual
https://sqlite.org/vec1doc.html); the source is in SQLite's own tree, `ext/vec1/vec1.c` (begun 2026-02-04), under
SQLite's blessing (public domain). Not announced in SQLite's release notes, but shipped in the release source trees:
3.54.1 (2026-10-16) and 3.55.0 (2026-12-07) both carry `VEC1_VERSION "0.8"`. SQLite: since 2000, the most widely
deployed database, three core developers, tested far beyond most C code; vec1 itself is young ("more and better
testing" is on its roadmap).
- **Pick: vec1.c of SQLite 3.54.1** (tag `version-3.54.1`, 378 KB, 2 months old). 3.55.0's is 8 days old today (it
  passes the two-week rule on 2026-12-21). Built with the installed MSVC (`cl /O2 /DNDEBUG /arch:AVX2 vec1.c -link
  -dll`), with `sqlite3.h` and `sqlite3ext.h` of the same release.
- **Runs on this Python's SQLite (3.49.1):** the newest API it calls is `sqlite3_vtab_in` (3.38).
- **OSV:** none (no package; SQLite's own entries concern the library, not this extension).
- Pulls in: nothing (it uses the host SQLite through the extension API).
- **What it offers:** exact search (no index or a flat one; the manual suggests it below about 5,000 vectors) or
  approximate search (IVFADC with optional OPQ/PQ quantization, trained with `vec1_train()` and rebuilt as the data
  grows); L2 or cosine distance; metadata columns (chat id, date) filtered inside the search; float32 vectors only,
  in machine byte order; partition keys only on its roadmap. Query: `SELECT rowid FROM t(:v, '{K: 50}')`.
- **Why over sqlite-vec:** the SQLite team's own code under SQLite's licence, active (last change 2026-12-11), with an
  approximate index for a larger archive; sqlite-vec has one developer and no change since 2026-05.

## sqlite-vec

The alternative to vec1 (not proposed since Q55): the `vec0` virtual table, a loadable SQLite extension.

**Trust analysis (2026-12-15):** Alex Garcia (asg017), https://github.com/asg017/sqlite-vec; also published to PyPI
and npm as `sqlite-vec` (not used: we build the C source). Since 2024-04-20, 8,300 stars, 376 forks; **one main
developer** (asg017: 441 commits; the next has 5). Not archived; last push 2026-05-18 (quiet for seven months).
Apache-2.0 or MIT, at our choice.
- **Pick: `v0.1.9`** (commit `e9f598abfa0c06b328d8fe5da9c3760cce74be10`, 2026-03-31, the newest stable; later tags
  are `0.1.10-alpha.*`). Built from `sqlite-vec-0.1.9-amalgamation.zip` (54 KB: one C file and a header) with the
  installed MSVC into a DLL, rather than the release's prebuilt `loadable-windows-x86_64` (143 KB, sha256
  `51581189…5983`).
- **OSV:** none (PyPI and npm `sqlite-vec` 0.1.9); no GitHub advisories.
- Pulls in: nothing (it uses the host SQLite through the extension API).

## Tesseract OCR

OCR for the Linux image (Q69), in place of Windows' own OCR; called as a command (`tesseract <image> - -l rus+eng tsv`).
**Approved 2026-12-15 (Q71).** Research only so far: nothing downloaded or run.

**Trust analysis (2026-12-15):** tesseract-ocr organisation (begun at HP, then Google; community-maintained),
https://github.com/tesseract-ocr/tesseract; Debian https://tracker.debian.org/pkg/tesseract. Repository since 2014,
77.9k stars; 2-3 active maintainers (stweil 2,696 commits, zdenop 1,467, egorpugin 982). Apache-2.0 (LICENSE at 5.5.5).
- **Pick: Debian trixie's 5.5.0-1+b1** (upstream 5.5.0, 2024-11-10), with `tesseract-ocr-rus` and `-eng` 1:4.1.0-2
  (tessdata_fast models, about 4 MB each; models 4.1.0 of 2021-02-16, Apache-2.0), from the signed archive. Upstream
  5.5.5 (2026-11-26) would need a source build for no reachable fix.
- **OSV (Debian:13, 5.5.0-1): 14 hits**, fixed in 5.5.4-1, not yet rated by Debian: 13 are crafted `.traineddata`
  model files (out-of-bounds write, crash), and CVE-2026-119338 is in the PAGE XML renderer. **Verdict: accepted:**
  models come only from the signed package (or a file pinned by SHA-256), and only txt/tsv output is asked for.
- **Pulls in:** libtesseract5, libleptonica6 with the image decoders (libpng, libjpeg, libtiff, libwebp, libopenjp2,
  libgif: these parse the untrusted pictures, updated by Debian security), libarchive, libcurl, ICU, cairo, pango,
  harfbuzz, fontconfig, glib; about 80-120 MB installed (*unverified*).

## FFmpeg

Video and audio decoding for the Linux image (Q69), in place of Media Foundation: a video's sound as 16 kHz WAV for
Whisper, frames at given seconds for OCR. Called as a command. **Approved 2026-12-15 (Q71).** Research only so far.

**Trust analysis (2026-12-15):** the FFmpeg project, https://git.ffmpeg.org/ffmpeg.git (mirror github.com/FFmpeg/FFmpeg);
Debian https://tracker.debian.org/pkg/ffmpeg. Since 2000; 69.5k stars; dozens of active developers (michaelni 31,225
commits). LGPL-2.1+; Debian's build links x264, x265 and xvid, so it is GPL-2+ (a subprocess: our code is unaffected;
the image distributes GPL binaries, whose source Debian publishes).
- **Pick: Debian trixie-security 7:7.1.6-0+deb13u1** (upstream 7.1.6, 2026-12-01, 14 days old: passes the rule exactly).
  Rejected: BtbN static builds (one maintainer, no signatures, daily rebuilds always under two weeks old, bundled
  libraries OSV cannot see); johnvansickle (stale, MD5 only).
- **OSV (Debian:13, 7.1.6): 52 open hits, unrated.** Grouped: about 30 in filters we never use (accept, and allow only
  `aresample`, `scale`, `fps`); network protocols, IMF, DASH (exclude: `-protocol_whitelist file`); hardware back-ends,
  muxers, encoders (not used); reachable by our files: CVE-2025-52290 (h264 NULL dereference, a crash),
  CVE-2026-125224 (Vorbis CPU exhaustion), CVE-2026-125243 (JPEG-LS uninitialised memory in our own frame),
  CVE-2026-150003 (swscale, 8.0+ only). **Verdict: accepted with limits:** `-nostdin -protocol_whitelist file
  -format_whitelist mov,mp4,matroska,webm,ogg,mp3,wav,flac,aac,gif,image2 -codec_whitelist h264,hevc,vp8,vp9,av1,
  mpeg4,aac,opus,vorbis,mp3,flac,pcm_s16le,mjpeg,png,gif`, a timeout and a memory cap per call, a non-root user, no
  network, `--cap-drop=ALL`; the image rebuilt on every Debian security advisory.
- **Pulls in:** libavcodec61 (about 35 codec libraries), libavfilter10, libavdevice61 (SDL2, PulseAudio, ALSA, X11,
  Mesa); about 350-500 MB installed (*unverified*); `--no-install-recommends` keeps it to the minimum.

## Vision models

OCR and a short description of pictures through llama.cpp's multimodal tool (`llama-mtmd-cli`, from the approved
llama.cpp source), compared with Windows OCR on a sample of the archive (Q72). Research: TODO "Vision models".

**Trust analysis (2026-12-15):** Qwen (Alibaba) made the models, https://huggingface.co/Qwen/Qwen3.5-4B (Apache-2.0,
created 2026-02-27, 3.5 M downloads a month). Qwen publishes no GGUF files for Qwen3.5, so the files are **unsloth's
conversions** (https://huggingface.co/unsloth; https://github.com/unslothai/unsloth, since 2023-11, 84k stars,
Apache-2.0), unchanged since 2026-03-02 (nine months). llama.cpp b12870 knows the architecture (`qwen35`).
- `unsloth/Qwen3.5-4B-GGUF` (1.77 M downloads a month): `Qwen3.5-4B-Q4_K_M.gguf` 2.74 GB, SHA-256
  `00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4`; `mmproj-F16.gguf` 0.67 GB, SHA-256
  `cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864`.
- `unsloth/Qwen3.5-0.8B-GGUF` (0.70 M): `Qwen3.5-0.8B-Q8_0.gguf` 0.81 GB, SHA-256
  `0ad885ffd4bb022fc4f0d33a3308fa108ef8613159d3b3a67e23abca056b7a6c`; `mmproj-F16.gguf` 0.20 GB, SHA-256
  `56e4c6cfe73b0c82e3e82bc518d7591997e61d81f723fc41a586f4fa69ea2453`.
- Data, not code; read only by the pinned llama.cpp, checked against these hashes. **Untrusted pictures:** llama.cpp
  decodes pictures with its bundled stb_image; pictures are re-encoded to plain BMP by Windows first, so stb only reads
  a trivial format.
- OSV: no advisory on llama.cpp's image path at b12870.

## Lit

Web Components for the viewer's frontend ([60-FRONTEND](specs/20-technical/60-FRONTEND.md)), vendored, mapped by an import
map, no build step. **Approved 2026-12-15 (Q74)**; vendored by `scripts/vendor_web.py` (integrity pinned there).

**Trust analysis (2026-12-15):** the Lit team at Google, https://github.com/lit/lit (monorepo, since 2017, 21.9k stars,
last push 2026-12-08); npm `lit`, `lit-html`, `lit-element`, `@lit/reactive-element` (8 to 13 maintainers; top
contributor justinfagnani); about 12 M downloads a week each. BSD-3-Clause (LICENSE at 3.3.3, Google LLC).
- **Pick:** `lit` 3.3.3 and `lit-html` 3.3.3 (2026-05-14, 215 days), `lit-element` 4.2.2 and `@lit/reactive-element`
  2.1.2 (2025-12-23, 357 days); each tarball checked against its npm integrity before extracting.
- **OSV:** none for these versions; none ever for `lit` or `lit-html`.
- **Vendored:** the minified production modules at each package's root with `decorators/` and `directives/` (about 91
  files, 45 KB); not `development/`, `node/`, typings or maps. They import each other by name: four import-map entries
  (name and `name/` prefix each). Not needed in the browser: `@lit-labs/ssr-dom-shim`, `@types/trusted-types`.

## Web Awesome

Ready-made components (buttons, dialogs, inputs, menus, tabs) for the frontend; the successor of Shoelace (archived).
**Approved 2026-12-15 (Q74); vendored (3.15.0, dist-cdn) and in use.**

**Trust analysis (2026-12-15):** Fonticons (the Font Awesome company), https://github.com/shoelace-style/webawesome
(since 2023-08, 1,431 stars; Shoelace 13.8k); npm `@awesome.me/webawesome` (first published 2025-06-30, 4 maintainers,
top contributor claviska), about 224k downloads a week. MIT (`LICENSE.md`, 2025 Fonticons). The free package has 78
components; combobox, date and file inputs, rich-text editor, video and the Pro themes are not in it.
- **Pick: 3.15.0** (2026-11-17, 28 days); 3.16.0 (2026-12-09) is too young, revisit after 2026-12-23. Checked against
  its npm integrity (`sha512-r2RWOu/QAaTShbTy3QfpOw+j2Mc7z+iY/PA1rBbsmrWOm2DMv7K2wNYe4IXt6TgTswkrKuQM19RCGC5FJh7GFg==`).
- **Only `dist-cdn/` is vendored** (about 714 files, 3.0 MB, without `translations/`, `react/`, `ssr/`, typings): it is
  self-contained, its npm dependency tree (34 packages, Node-only SSR parts among them) is not needed. It bundles its
  own Lit 3.3.0 (about 25 KB more), nanoid 5.1.5, marked 11.2.0, Floating UI 1.7.0, tinycolor 4.1.0, localize 3.2.3,
  qr-creator 1.0.1.
- **OSV:** the bundled nanoid 5.1.5 has three high advisories (GHSA-28wg-ghj8-5hjv, GHSA-2v37-7h3g-55p8,
  GHSA-xwg4-73v4-xw9w), all needing a caller-chosen size or generator; Web Awesome calls `nanoid()` without arguments
  for element ids. **Verdict: accepted** (unreachable; nothing depends on those ids being secret). marked 11.2.0: clean.
- **Nothing from the internet:** link `styles/webawesome.css` (local); never `themes/awesome.css` (it imports fonts from
  fonts.bunny.net). `<wa-icon name>` loads from ka-f.fontawesome.com by default: `setIconPath('/static/icons')` with
  local SVGs only (Font Awesome Free icons, CC BY 4.0, would be a separate yes). The viewer sends
  `Content-Security-Policy: default-src 'self'` (the inline import map allowed by its hash), so any missed outside URL
  is refused by the browser.
- A SHA-256 manifest of every vendored file, checked by a test.

## ONNX Runtime

Runs the face models (the People feature, 30-TODO; D144) on the processor, called through its C interface with
`ctypes` like TDLib. Only `onnxruntime.dll` is used; it is downloaded on demand like a model (D074), never packed.

**Trust analysis (2026-12-20, Q163, approved: "approve"):**
- **Publisher:** Microsoft. Repository https://github.com/microsoft/onnxruntime; packages
  https://www.nuget.org/packages/Microsoft.ML.OnnxRuntime, https://pypi.org/project/onnxruntime (not used: no pip).
- **Project:** since 2018-11, active (pushed 2026-12-19), about 1,060 contributors. GitHub's API reported 227 stars
  and 141 forks, which cannot be right for it: treated as unreliable. NuGet: 23.7 million downloads in all.
- **Pick: v1.32.0**, released 2026-11-13 (37 days old). `onnxruntime-win-x64-1.32.0.zip`, 96,945,131 bytes,
  SHA-256 `aaa1d04fcf86bd31e84b90bc0cbde80e632bd0720dcc5d8ba05c4fe45c09d127` (GitHub's own digest of the asset,
  matched by the download). Inside: `lib/onnxruntime.dll`, 20,602,168 bytes, SHA-256
  `348c3d29d6995eee37e3451825eaddb7ea7400be3afda6ca2286b12bc775f042`, Authenticode Valid, signed by Microsoft
  Corporation. MIT (`LICENSE` in the zip).
- **OSV (2026-12-20):** none for onnxruntime 1.32.0 (PyPI, NuGet); ONNX Runtime has never had one. Bundled inside
  the DLL: ONNX 1.23.2, protobuf 33.6, flatbuffers 23.5.26, re2 2024-07-02: none. ONNX has 30 older advisories, all
  fixed by 1.22.0, several about malicious model files: only the two pinned models below are ever loaded. Abseil
  20250814.0, Eigen, XNNPACK, cpuinfo, pthreadpool, nlohmann/json 3.11.3, GSL 4.2.1, SafeInt 3.0.28, date 3.0.1,
  mimalloc 2.1.1: no OSV ecosystem to query.
- **Pulls in:** nothing fetched. Imports Windows' DLLs and the Visual C++ runtime (MSVCP140, MSVCP140_1,
  VCRUNTIME140, VCRUNTIME140_1), which Windows usually has; a PC without it gets a health warning.
- **Telemetry, found at the download:** Microsoft's official builds send usage events to Microsoft (the 1DS SDK,
  over HTTPS), on by default (`Privacy.md` in the zip). kept sets `ORT_DISABLE_TELEMETRY=1` before the DLL loads
  (the uploader is then never made) and calls `DisableTelemetryEvents` as well (`steps/onnx.py`).
- **Range:** `[1.32.0, 1.33)`; a later patch gets the age, OSV and telemetry checks; its C API table keeps the
  places used here (it only grows).

## Face models

From OpenCV's model zoo (https://github.com/opencv/opencv_zoo: since 2021-07, 1,187 stars, Apache-2.0), fetched by
commit `48b10fa505aeb51fbd127fc60a5c660040e823b7` (main on 2026-10-20) through GitHub's LFS host
`media.githubusercontent.com`, each checked by SHA-256.

**Trust analysis (2026-12-20, Q163, approved):**
- **YuNet** (finds faces, with five landmarks): `face_detection_yunet_2026may.onnx`, 229,738 bytes, SHA-256
  `ebafce4e3c118d6554634be5c27ab333b4c047a9a8c3faf1d7cf93101c22f0f0`, 2026-05-22 (7 months old). MIT (Shiqi Yu).
  WIDER Face AP 0.884 / 0.866 / 0.750; faces of about 10 to 300 px.
- **SFace** (a 128-number fingerprint of a face, for telling people apart): `face_recognition_sface_2021dec.onnx`,
  38,696,353 bytes, SHA-256 `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79`, 2022-01-06.
  Apache-2.0 (Yaoyao Zhong; MobileFaceNet). Trained on public celebrity face sets; which one is not confirmed.
- **OSV:** model files have no entries. Their risk is a malicious model file (the ONNX advisories above): pinned by
  hash, never another.
- **Rejected:** InsightFace's models (SCRFD, ArcFace "buffalo"): "ALL models are available for non-commercial
  research purposes only". AuraFace (fal, Apache-2.0) ships InsightFace's SCRFD detector beside its own
  recognizer: mixed licences.

## yt-dlp

Downloads the YouTube videos the archive links to that Telegram gave no file for (3,413 linked, 235 kept, 2026-12-23;
D202). Run as its own program, like ffmpeg, so the Python side stays on the standard library; downloaded on demand
into the data folder (D074), never packed (the exe as built is GPL-3.0-or-later).

**Trust analysis (2026-12-23, Q199, approved Q200: "yes to all three downloads and all three cookie options"):**
- **Publisher:** the yt-dlp organization (Grub4K, bashonly, seproDev, pukkandan and others). Repository
  https://github.com/yt-dlp/yt-dlp; package https://pypi.org/project/yt-dlp (not used: the standalone exe).
- **Project:** since 2020-10-26 (a fork of youtube-dl), 217.6k stars, 19.3k forks, pushed 2026-12-22, many
  maintainers. Releases every few days: YouTube changes often.
- **Pick: 2026.12.06**, released 2026-12-06 (17 days old; 2026.12.12 too new). `yt-dlp.exe`, 23,634,477 bytes,
  SHA-256 `ac8abef21e2c2a6a341cff7969b05497aad40390b22beb5ab1bd1cdcf8792df5` (GitHub's digest of the asset; checked
  again by the download). The release also signs `SHA2-256SUMS` (`SHA2-256SUMS.sig`).
- **Licence:** Unlicense for the project; the PyInstaller exe includes GPL-3.0-or-later code, so the combined work
  is GPL-3.0-or-later (README, "LICENSE"). Not shipped inside kept: fetched by the user's own kept.
- **Bundled (the exe holds Python and yt-dlp's `default` extras, pinned in its pyproject.toml at the tag):**
  yt-dlp-ejs ==0.9.0 (below), brotli, certifi >=2026.10.19, mutagen, pycryptodomex, requests >=2.32.2,<3,
  urllib3 >=2.0.2,<3, websockets >=13.0, and curl_cffi (browser impersonation). Their exact versions are read from
  the exe at the download and get the OSV check then. Read on 2026-12-23 (the download matched GitHub's
  digest): curl_cffi 0.17.0 and websockets 17.4, OSV none for both; the other packages are compressed inside
  the exe (PyInstaller), their versions not readable without unpacking it.
- **yt-dlp-ejs 0.9.0** (bundled; https://github.com/yt-dlp/ejs, https://pypi.org/project/yt-dlp-ejs): the same team
  (Simon Sawicki "Grub4K", bashonly), uploaded 2026-12-05 (18 days old), Unlicense AND MIT AND ISC (bundles astring
  and meriyah). Solves YouTube's JavaScript challenge; "required for full YouTube support"; needs a JavaScript
  runtime (Deno, below).
- **OSV (2026-12-23):** none for yt-dlp 2026.12.6 nor yt-dlp-ejs 0.9.0. yt-dlp has 22 older entries (11 GHSA, 11
  PYSEC duplicates), all fixed by 2026.7.4: `--exec` and `--netrc-cmd` command injection, aria2c manifest downloads,
  cookie leaks through the external downloaders, file-name sanitization. **Accepted:** fixed in the pick, and kept
  uses none of those options (no `--exec`, no `--netrc-cmd`, no external downloader, its own output names).
- **Cookies (Q200: all three ways, chosen in Settings):** none (the default); `--cookies-from-browser firefox`;
  a `cookies.txt` file. Chrome and Edge on Windows cannot be read since app-bound encryption (Chrome 127+; yt-dlp
  issues #10927, #15636).
- **Range:** `[2026.12.06, 2027.12)`: a later release gets the age (two weeks) and OSV checks, and its digest from
  GitHub, before it replaces this one.

## Deno

The JavaScript runtime yt-dlp-ejs runs its challenge solver in (yt-dlp's recommended one, of deno, node.js, bun,
QuickJS). Downloaded on demand beside yt-dlp, never packed.

**Trust analysis (2026-12-23, Q199, approved Q200):**
- **Publisher:** Deno Land Inc. Repository https://github.com/denoland/deno; site https://deno.land.
- **Project:** since 2018-05-15, 109k stars, MIT, many maintainers.
- **Pick: v2.9.9**, released 2026-12-09 (14 days old; v2.9.10 is from 2026-12-22). `deno-x86_64-pc-windows-msvc.zip`,
  44,360,302 bytes, SHA-256 `efdeb5d780faba02b4af2dddaaae6b360c188f97f0e43774df56e0240b7aeade` (GitHub's digest;
  checked again by the download). Inside: `deno.exe`, one self-contained program.
- **OSV (2026-12-23):** none for 2.9.9 (crates.io `deno`). 39 older entries, all fixed by 2.8.1: permission
  bypasses, Windows command injection through `spawn`, sandbox escapes. **Accepted:** fixed in the pick; Deno runs
  only yt-dlp-ejs's own solver script, which yt-dlp hands it.
- **Pulls in:** nothing fetched (Deno's own downloads are of JavaScript modules a script imports; the solver
  imports none).
- **Pinned file (read from the zip, 2026-12-23):** `deno.exe`, 101,419,296 bytes, SHA-256
  `0c4af03c7512cd49fb3133539a75d4df13359ea4dc60fbf0029c8303ec061b88`; the zip matched GitHub's digest.
- **Range:** `[2.9.9, 3.0)`.

## FFmpeg for yt-dlp

Joins the separate video and audio streams YouTube serves above 360p into one MP4 (yt-dlp's `--ffmpeg-location`;
the 720p cap, Q199). Only `ffmpeg.exe` is taken out of the zip; downloaded on demand beside yt-dlp, never packed.

**Trust analysis (2026-12-23, Q201, approved: "b"; reuses the global analysis of 2026-11-10 for the Gyan build,
the age and OSV checks done again):**
- **Publisher:** Gyan Doshi (gyan.dev), the Windows build ffmpeg.org's download page links to, built from FFmpeg's
  own sources. Repository https://github.com/GyanD/codexffmpeg (builds, since 2020-10-24, 2,700 stars, one
  maintainer); https://github.com/FFmpeg/FFmpeg (sources).
- **Pick: 9.0.2**, released 2026-09-20 (94 days old; 9.1 of 2026-11-20 is outside the range).
  `ffmpeg-9.0.2-essentials_build.zip`, 114,768,076 bytes, SHA-256
  `60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba` (GitHub's digest, matched by the download;
  575,809 downloads). Inside: `ffmpeg-9.0.2-essentials_build/bin/ffmpeg.exe`, 105,423,872 bytes, SHA-256
  `3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec`.
- **Licence:** GPL-3.0-or-later as built (`--enable-gpl --enable-version3`); FFmpeg itself LGPL-2.1+. Not shipped
  inside kept: fetched by the user's own kept.
- **Pulls in:** nothing fetched; the libraries are linked statically.
- **OSV (2026-12-23):** none for 9.0.2 (OSS-Fuzz `ffmpeg`). OSV tracks FFmpeg by commit, so weak evidence.
  **Accepted:** FFmpeg's decoders get CVEs regularly; here it only copies YouTube's streams into one file (no
  re-encoding), from the videos yt-dlp fetched.
- **Range:** `[9.0.1, 9.1)`.

## Python, embeddable

Python for the self-contained Windows app (D074): python.org's **embeddable package**, unzipped beside the
program; the app's own code still uses the standard library only.

**Trust analysis (2026-12-15):** the Python Software Foundation; https://github.com/python/cpython (on GitHub since
2017-02, Python since 1991; 76,760 stars, a release team and about 356 pages of contributors); downloads at
https://www.python.org/downloads/windows/. PSF-2.0 (bundled: OpenSSL Apache-2.0, SQLite public domain, libffi MIT,
expat MIT, zlib, zstd BSD, bzip2, liblzma, Microsoft's `vcruntime140.dll` under its redistribution terms).
- **Pick: 3.14.11** (2026-12-08, one week old): **the two-week rule waived by the user for this official PSF release
  (Q82, "3.14.11 now")**. `python-3.14.11-embed-amd64.zip`, 12.1 MB, SHA-256
  `52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964` (read from the raw release page). Checked at
  download by that SHA-256, and the `.exe`/`.dll` inside by their Authenticode signature (Python Software Foundation;
  Windows' own check). Sigstore bundles exist; not verified (a Sigstore client would be another dependency).
- **Why not older:** 3.12 has no Windows binaries after 3.12.10 (2025-04; its later security fixes are source only).
  3.14.10 (2026-10-25) was old enough, but 3.14.11 fixes 15 security issues; the one tg-sync reaches is
  `socket.getaddrinfo` truncating hosts at a null byte (CVE 2026-116566; link hosts come from chats). The others touch
  modules it does not use (cookies, expat, imaplib, tar and zip CLIs, zoneinfo, proxy authentication, hashlib FIPS).
- **OSV:** OSV indexes CPython by git commit only; the 3.14.10 tag's commit (b703b2c5) returned no advisories.
- **What it lacks:** tkinter (the API-keys window moves to the web page); pip, venv, ensurepip, tests.
- **Code checked against 3.14:** no module removed in 3.13 or 3.14 is imported; the test suite runs on it before any
  build ships.
- **Range:** `[3.14.11, 3.15)`; a later 3.14 patch gets the age and advisory checks; 3.15 is a new analysis.

## ruff

Lint and format (the user: "ты покрытие тестами считаешь? используешь линтер форматтер и стайл чек стандартный для
питона?", "ok ruff is better"): one binary in place of flake8 (pycodestyle, pyflakes, mccabe), isort, pyupgrade,
bugbear and Black (`ruff format`). Installed from `requirements-dev.txt` by hash, in a development environment only;
the app stays standard library only (D003).

**Trust analysis (2026-12-20, Q181, Q182, approved 2026-12-21: "yes"):**
- **Publisher:** Astral. Repository https://github.com/astral-sh/ruff; package https://pypi.org/project/ruff/.
- **Project:** since 2022-08 (first PyPI release 2022-08-27), 52,076 stars, 1,052 contributors, active.
  474 million downloads last month (pypistats).
- **Pick: 0.17.6**, released 2026-11-19 (31 days old on 2026-12-20; 0.17.7 and 0.17.8 were under two weeks).
  `ruff-0.17.6-py3-none-win_amd64.whl`, 10,365,847 bytes, SHA-256
  `9cd2fd9923e9806b8b6b67a3469e2258e84bd4d21e45d5a1a690afdfb9c8e57d` (PyPI's digest, pinned in requirements-dev.txt).
  MIT.
- **OSV (2026-12-20):** none, for 0.17.6 and for any version of ruff.
- **Pulls in:** nothing (no `requires_dist`): a compiled Rust binary; its crates are built in and have no OSV
  ecosystem to query as installed.
- **Range:** `>=0.17.6,<0.18`: below 1.0 a minor release may change its rules, so a new minor gets its own look.

## coverage.py

Test coverage (Q181): which lines and branches the tests run. Installed from `requirements-dev.txt` by hash, in
a development environment only; the app stays standard library only (D003).

**Trust analysis (2026-12-20, Q181, Q182, approved 2026-12-21: "yes"):**
- **Publisher:** Ned Batchelder. Repository https://github.com/nedbat/coveragepy; package
  https://pypi.org/project/coverage/.
- **Project:** on PyPI since 2009 (3.0), the repository on GitHub since 2018; 3,441 stars, 252 contributors,
  active. 369 million downloads last month (pypistats).
- **Pick: 7.18.0**, released 2026-11-29 (21 days old on 2026-12-20). `coverage-7.18.0-cp312-cp312-win_amd64.whl`,
  233,422 bytes, SHA-256 `87d3f47400b417932abc384b4f9bc3de6e3f2850676efad14d9b634f25d1c5d1`. Apache-2.0.
- **OSV (2026-12-20):** none, for 7.18.0 and for any version of coverage.
- **Pulls in:** nothing on Python 3.12 (its `toml` extra needs tomli only below 3.11). A C extension for tracing.
- **Range:** `>=7.18.0,<8`.

## GitHub Actions

The build on GitHub's CI (30-TODO; the user: "for ci yes we should use cache"): check out the repository, keep
TDLib's and vcpkg's builds between runs, keep the app zip as the run's artifact. Each pinned by commit SHA, not by
tag (a tag can be moved).

**Trust analysis (2026-12-20, Q182, approved 2026-12-21: "yes"):**
- **Publisher:** GitHub (the `actions` organisation). MIT, all three.
- **actions/checkout v7.0.1:** https://github.com/actions/checkout, since 2019-07, 9,077 stars; released
  2026-07-20; commit `3d3c42e5aac5ba805825da76410c181273ba90b1`.
- **actions/cache v6.1.0:** https://github.com/actions/cache, since 2019-10, 5,624 stars; released 2026-06-26;
  commit `55cc8345863c7cc4c66a329aec7e433d2d1c52a9`.
- **actions/upload-artifact v7.0.2:** https://github.com/actions/upload-artifact, since 2019-06, 4,283 stars;
  released 2026-10-07; commit `cf430e030ddbb5b0abf93d22962f4752f3646cd9`.
- **OSV (2026-12-20, ecosystem GitHub Actions):** none, for these versions and for any version of the three.
- **Pulls in:** nothing at run time: each runs on the runner's own Node 24 (`using: node24`) with its code bundled
  in `dist/` (GitHub's `@actions/*` libraries; upload-artifact and cache also Azure's storage client).
- **Range:** these commits; a newer one gets the age and OSV checks and its new commit SHA.

## ty

The type checker (the user: "btw it's better to annotate all types and check it", "ok ty"): checks the type
annotations ruff's ANN rules require. Installed from `requirements-dev.txt` by hash, in a development environment
only; the app stays standard library only (D003).

**Trust analysis (2026-12-21, Q186, Q187, approved: "ok ty"):**
- **Publisher:** Astral, as ruff (approved, Q182). Repository https://github.com/astral-sh/ty (its checker's code is
  in https://github.com/astral-sh/ruff's crates); package https://pypi.org/project/ty/.
- **Project:** first release 2025-04-30, 1.0 on 2026-12-01; the ty repository 20,718 stars, 58 contributors (ruff's,
  where the code lives, 1,052); active (pushed 2026-12-18); a release every few days. 60 million downloads last
  month (pypistats). MIT.
- **Pick: 1.2.0**, released 2026-12-05 (16 days old on 2026-12-21; 1.3.0 to 1.5.0 were under two weeks).
  `ty-1.2.0-py3-none-win_amd64.whl`, 15,620,468 bytes, SHA-256
  `1b419b704d3cecec92759ec1ea29d6dddd34e55dfbf4a7fa366493e3fa5d22f2`.
- **OSV (2026-12-21):** none, for 1.2.0 and for any version of ty.
- **Pulls in:** nothing (no `requires_dist`): a compiled Rust binary.
- **Weighed against mypy 2.4.1** (Q186): mypy is older and the reference, but needs five packages more
  (typing_extensions, mypy_extensions, pathspec, librt, ast-serialize; the last two under a year old, 8 and 9
  contributors); ty adds one binary from a publisher already approved. Its risk is its youth: re-check its pick more
  often than the others'.
- **Range:** `>=1.2.0,<2`; a later 1.x gets the age and OSV checks, and its new diagnostics a look before it is
  taken (a minor release may add checks).
