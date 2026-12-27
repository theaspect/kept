# Building kept

How to build kept from this repository into the Windows app (`dist\kept-<version>-<commit>-win64.zip`, installed to
`%LOCALAPPDATA%\Programs\kept`), what it is made of, what is downloaded and what is cached. Releases and data
upgrades: [70-RELEASES](.claude/specs/20-technical/70-RELEASES.md). Every third-party piece below is pinned and has a
trust analysis in depbook ([.depbook/](.depbook/), `python .claude/skills/depbook/depbook.py list`): fetch nothing
it does not list as approved.

## In short

```
scripts\build.cmd                  # fetch what is missing, build what is not built, then the app (tested)
scripts\build.cmd --install        # ... and install it (stop kept from its tray icon first)
scripts\build.cmd --list           # each part, and whether it is built and up to date
scripts\build.cmd --force llama    # build a part again (parts: tdlib, hello-key, win-ocr, win-audio, vec1,
                                   #   whisper, whisper-vulkan, llama);  --no-app: the parts only
```

No manual step, from a fresh clone: `scripts\build.py` fetches every source that is missing, at its pin, and checks
it before use; anything else stops the build. TDLib, vcpkg, whisper.cpp and llama.cpp are **git submodules**
(`.gitmodules`, shallow): the repository records their commits, so `git clone --recurse-submodules` already brings
them, and the script runs `git submodule update --init --depth 1` for a missing one. The other sources are files,
checked by SHA-256 (`vcpkg.exe` also by Microsoft's signature). A source already there is checked the same way and never fetched again; a checkout at another commit
stops the build rather than being touched. A part is **skipped** when its outputs exist and its stamp
(`build\stamps\<part>.json`) says they were built from the same inputs: the source's commit or files, its build
script, the patches, our own native sources, and `RECIPE` in `build.py` (how every part is built: raise it when a
setting the compilers get changes). Change any of those and that part alone builds again; a new `RECIPE` builds the
CMake parts from an empty folder, since Ninja would keep objects compiled the old way.

The first build takes a while (OpenSSL, TDLib, llama.cpp); later ones skip what is built. The app carries no models:
kept downloads them itself.

## What you need

- Windows 11 (x64), with Windows Hello set up for the secret store's fingerprint unlock (optional: a passphrase or a
  passkey works too).
- **Visual Studio 2022** with the C++ workload (MSVC, CMake, Ninja come with it) and a **Windows SDK** (10.0.22621 or
  later). The scripts find them through `VsDevCmd.bat`; nothing needs to be on the PATH.
- **Python 3.12** (python.org) to run the scripts and the tests from the source tree. The app carries its own Python.
- **git**. Node is not needed (the web libraries are vendored in the repository).

## The native dependencies (C and C++)

| Piece | What for | Version | Source, fetched once into | Built by |
| --- | --- | --- | --- | --- |
| TDLib | talking to Telegram (`tdjson.dll`) | tag `v1.8.71` (`b04fce43`) | `third_party\td` | `build-tdlib.cmd` |
| OpenSSL | TDLib's encryption | 3.5 LTS (`[3.5.10, 3.6)`) | vcpkg, from its pinned commit | `build-tdlib.cmd` (vcpkg) |
| zlib | TDLib's compression | 1.4 | vcpkg | `build-tdlib.cmd` (vcpkg) |
| gperf | a tool TDLib's build runs | 3.3 | vcpkg | `build-tdlib.cmd` (vcpkg) |
| vcpkg | builds the four above and the Vulkan pieces | commit `d7174ea7`, tool `2026-11-30` | `third_party\vcpkg` (+ `vcpkg.exe`) | - |
| whisper.cpp | speech to text (`whisper-cli`, CPU and Vulkan) | tag `v1.9.6` (`96ec4d98`) | `third_party\whisper.cpp` | `build-whisper.cmd [vulkan]` |
| Vulkan headers, loader, shaderc | the GPU builds of whisper.cpp and llama.cpp | as the vcpkg commit pins them | vcpkg | `build-whisper.cmd vulkan` (vcpkg) |
| llama.cpp (and its ggml) | embeddings, vision models (`llama-embedding`, `llama-server`) | tag `b12870` (`c2d2fc6a`) | `third_party\llama.cpp` | `build-llama.cmd` |
| vec1 | SQLite's vector search, a loadable extension | SQLite 3.54.1's (vec1 0.8) | `third_party\vec1` (3 files) | `build-vec1.cmd` |
| Windows SDK, C++/WinRT | Windows Hello, Windows OCR, Media Foundation (our code) | the installed SDK | Visual Studio | the `build-hello-key`, `build-win-ocr`, `build-win-audio` scripts |
| Microsoft C/C++ runtime | every DLL above | with MSVC; Python's own `vcruntime140.dll` | Visual Studio / the embeddable Python | - |
| Python (embeddable) | the app's own Python | 3.14.11 | downloaded by `build_app.py` into `third_party\python` | `build_app.py` |

Our own native code is in `native\`: `hello_key` (Windows Hello), `win_ocr` (Windows' OCR and picture conversion),
`win_audio` (sound and frames of videos, Media Foundation), `launcher` (`kept.com`, `kept.exe`).

## The sources, by hand (what the script does)

`build.py` does this itself; by hand, from the repository root in Git Bash, checking each against its pin:

```
# TDLib, vcpkg, whisper.cpp, llama.cpp: git submodules at the commits the repository records
git submodule update --init --depth 1
git submodule status        # b04fce43 td (v1.8.71), d7174ea7 vcpkg, 96ec4d98 whisper.cpp (v1.9.6), c2d2fc6a llama.cpp (b12870)

# the vcpkg tool
curl -L -o third_party/vcpkg/vcpkg.exe https://github.com/microsoft/vcpkg-tool/releases/download/2026-11-30/vcpkg.exe
#   SHA-256 7c4019759e715731e068fe689b91e3c95c0dd2d3e64da80300c0e90cc3ca565b, signed by Microsoft Corporation
#   (PowerShell: Get-AuthenticodeSignature third_party\vcpkg\vcpkg.exe)
touch third_party/vcpkg/vcpkg.disable-metrics

# vec1 (optional: without it, no search by meaning): from SQLite 3.54.1 (tag version-3.54.1), ext/vec1/vec1.c, and
# sqlite3.h and sqlite3ext.h of the same release, into third_party/vec1/. Check:
#   vec1.c        a38c62274093bec34631831371ad433703d6dde7fa9ecd6088da4ed33d4a61f9
#   sqlite3.h     d6c84557261893439b341d2e6c35187ae3ea24fbfd843ad94616f72d89242b8c
#   sqlite3ext.h  48963abfefb41ac329ef9d706acb5eadba952a99a748285c9ded6b5e0942721b
```

`build-tdlib.cmd` applies `patches\tdlib-*.patch` to the TDLib checkout before building (each patch explains itself in
the `.md` beside it).

## Downloaded once, then cached

A rebuild downloads nothing that it already has:

| What | Where it is kept | When it is fetched again |
| --- | --- | --- |
| The submodules (`third_party\td`, `vcpkg`, `whisper.cpp`, `llama.cpp`) and `vec1` | `third_party\` | only when missing (`build.py` fetches the pin), or at a new pinned version |
| What vcpkg builds (OpenSSL, zlib, gperf, Vulkan pieces) | `third_party\vcpkg\installed` | OpenSSL, zlib and gperf at each TDLib build: removed and installed again (from the binary cache when nothing changed), since vcpkg keeps an installed package whatever changed in its port; the Vulkan pieces never |
| vcpkg's source archives and build tools (Perl, NASM...) | `third_party\vcpkg\downloads` | only for a port it has not fetched (a new vcpkg commit) |
| vcpkg's built packages, zipped | `%LOCALAPPDATA%\vcpkg\archives` (its binary cache) | restored from here if `installed` is deleted, instead of compiling |
| TDLib's, whisper.cpp's and llama.cpp's build trees | `build\td`, `build\whisper`, `build\whisper-vulkan`, `build\llama` | incremental: only changed sources compile again; removed and built from nothing at a new `RECIPE` |
| Our own DLLs and the launchers | `build\bin`, `build\launcher` | rebuilt every time (seconds) |
| The app's Python | `third_party\python` | never; checked by SHA-256 on every build |
| Lit and Web Awesome | in the repository (`src\kept\viewer\web\vendor`) | only by `scripts\vendor_web.py`, at a new pinned version |
| The models | not in the build: the app downloads them into its data folder | when the user asks kept for one |

To free space after a build: `third_party\vcpkg\buildtrees` (several GB) and `third_party\vcpkg\packages` can be
deleted; `installed` and `downloads` are what make the next build fast.

## Building the parts by hand

```
scripts\build-tdlib.cmd           # build\bin\tdjson.dll + libcrypto, libssl, zlib
scripts\build-hello-key.cmd       # build\bin\hello_key.dll
scripts\build-win-ocr.cmd         # build\bin\win_ocr.dll
scripts\build-win-audio.cmd       # build\bin\win_audio.dll
scripts\build-vec1.cmd            # build\bin\vec1.dll
scripts\build-whisper.cmd         # build\bin\whisper-cli.exe (CPU)
scripts\build-whisper.cmd vulkan  # build\bin\whisper-cli-vulkan.exe (GPU)
scripts\build-llama.cmd           # build\llama\bin\ (llama-embedding, llama-server and their DLLs)
python scripts\build_app.py [--check] [--install]
```

`build_app.py`: downloads the app's Python once (checked by SHA-256 and its Authenticode signature, Python Software
Foundation), draws the icon and builds the launchers (`build-launcher.cmd`), assembles `dist\kept` (Python, the
program, `bin\`, the launchers, licenses), zips it; the program is `app\kept.zip` (D125), made by
`pack_kept.py` on the app's own Python: each module's source with its compiled `.pyc`, the viewer's files and
`build.json` (the version and build, below), the same bytes from the same commit; a smoke check then runs kept
from it;
`--check` runs the test suite on the app's Python; `--install` replaces the program in
`%LOCALAPPDATA%\Programs\kept` and adds a Start-menu shortcut. The data folder is never touched.

Check a build: `kept version` (the build and its formats), `kept upgrade --check` (what it would do to the data), and
once per new machine `python -m kept.hello_key selftest` from `src\` (two fingerprint prompts; `deterministic: True`).

## Moving a pin

A new version of a submodule is a new approval first (depbook: `check`, the trust analysis, the user's yes). Then
`git -C third_party/<name> fetch --depth 1 origin tag <tag>` and `git -C third_party/<name> checkout <tag>`, record
the commit in its depbook entry, and commit the new pointer: the diff shows the old and new commit. A test fails while the
repository pins a commit no approved depbook entry names. Check the new version's CMake for build-time downloads.

## Versions and releases

- The version is in `pyproject.toml` alone, Semantic Versioning (`MAJOR.MINOR.PATCH`); a build adds the commit's date
  and the commit (`1.0.0+20261218.0171fad`, with `.dirty` when the tree had uncommitted changes).
- A release: bump the version (PATCH: fixes; MINOR: features, maybe a data format change with its transition; MAJOR:
  dropping old upgrade paths), write `releases/<version>.md` (what changed, for someone who reads no code), commit,
  push, then `python scripts/publish.py`: it checks, builds from the clean tree and every test, and says what it
  would publish; `--draft` makes a draft release to review, `--publish` tags `vX.Y.Z` and publishes. The release's
  description carries the zip's SHA-256.
- A data format change: edit the current schema in `archive.py`, raise `SCHEMA_VERSION`, and add the transition in
  `src\kept\transitional\` with its card ([70-RELEASES](.claude/specs/20-technical/70-RELEASES.md)).

## The same bytes from the same tag

A release's tag builds again to the published zip, byte for byte, on this PC or on GitHub's runner (D124, D223):
- **Two clocks, neither today's:** the commit's time (`git log -1 --format=%ct`) in the build's metadata and every zip
  entry; the pinned vcpkg's commit time for the native tools that write a date (`SOURCE_DATE_EPOCH`: OpenSSL's
  "built on"), so a part reused from an earlier build is the one a fresh checkout builds.
- **No time stamps:** every compile and link runs with `/Brepro` (`CL` and `LINK` set by `build.py`; vcpkg's packages
  through the overlay triplet `scripts\triplets\x64-windows.cmake`).
- **One path:** `build.py` maps the checkout to drive `K:` (`subst`) and builds from there, so the source paths compiled
  into the binaries read `K:\...` wherever the checkout is. `K:` must be free (or already this checkout).
- **Our files as committed:** the app's program and settings example come from `git archive HEAD` (a clean tree), not
  from the working copy, so an editor's line endings never reach the zip.
- **A patched shader compiler:** vcpkg's glslang gets one patch (`scripts\ports\glslang`): it left 4 bytes of a
  constant uninitialized, and a Vulkan shader came out different (and wrong) from one build to the next.
- **No build machine in it:** llama.cpp and whisper.cpp are built for AVX2 (`GGML_NATIVE=OFF`), not for this PC's
  processor.
- **One computer name:** cl mixes the computer's name into the name it gives each anonymous namespace (`?A0x…`), and
  the linker orders functions by those names, so two machines built llama.dll and tdjson.dll apart. `build.py` sets
  `_CLUSTER_NETWORK_NAME_=KEPT`, which Windows' `GetComputerNameW` answers when it is set: every machine gives cl the
  same name. vcpkg clears it for its ports, which are C or tools run at build time.
- **No path to the compiler:** OpenSSL writes the compiler it was given into libcrypto (`OpenSSL_version`'s
  "compiler:"); vcpkg's port gives it the full path of `cl.exe`, which differs between Visual Studio editions.
  `scripts\vcpkg_ports.py` makes an edited copy of the pinned port (`build\ports`) that says `cl.exe`; it stops the
  build when the line it edits is gone from a newer port.
- **LF sources:** the submodules are checked out with LF line endings (`core.autocrlf input`, as on this PC); with
  CRLF, MSVC's hashed names and the code's layout came out otherwise. CI sets it before its checkout.
- **The same toolchain:** MSVC 14.44, Windows SDK 10.0.26100, Visual Studio's CMake and Ninja. Here Visual Studio
  2022 Community; GitHub's runner has Visual Studio 2026 Enterprise, and `scripts\vsdev.cmd` picks its 14.44 tools
  (the compiler's files are the same by SHA-256); vcpkg's triplet pins the same (`v143`, 14.44).

To check a release: `python scripts/reproduce.py v1.0.0` clones the tag into a new folder beside this one, builds it
from nothing (vcpkg's cache off; hours), and compares the zip's SHA-256 with the one in the release's description.
`--sources .` takes the pinned third-party sources from this checkout instead of downloading them; `--against ZIP`
compares with a zip built here and lists the files that differ.

To check CI against this PC: download a build's zip (`gh run download RUN -n kept-win64`) and compare it with one
built here from the same commit (`reproduce.py HEAD --against`, or file by file). Checked on 2026-12-27: every file
alike. When a native file differs, `python -I scripts/msvc_probe.py` prints the compiler's files (version, SHA-256),
the machine's name, code pages and locales, and the names cl gives a 3-line file at fixed paths; the
`msvc probe` workflow (started by hand: `gh workflow run msvc-probe.yml`) prints the same on GitHub's runner, to set
beside it.

## When it goes wrong

- **"VsDevCmd.bat not found":** Visual Studio 2022 Community is expected at its default place; adjust `VSDEV` in the
  script for another edition.
- **"kept (serve) is running":** `--install` replaces the program; stop kept from its tray icon first.
- **A part fails:** `build.cmd` stops there; the part's own script says why. Fix it, run again: what was built is
  skipped.
- **"vcpkg's openssl port changed":** a new vcpkg commit no longer has the line `scripts\vcpkg_ports.py` edits;
  find the new spelling in `third_party\vcpkg\ports\openssl\windows\portfile.cmake` and update `EDITS`.
- **"is at ..., not the pinned ...":** a checkout in `third_party\` is at another commit; move it away (or check
  out the pin) and run again. Nothing in `third_party\` is ever overwritten.
- **Build-time downloads:** a C++ project's CMake may download on its own. llama.cpp did (a prebuilt chat UI from
  Hugging Face, stopped with `-DLLAMA_USE_PREBUILT_UI=OFF`, depbook); check a new pin's CMake for `file(DOWNLOAD`
  and `FetchContent` before building it.
- **A `.dirty` build:** commit or stash first; a release is built from a clean tree.
