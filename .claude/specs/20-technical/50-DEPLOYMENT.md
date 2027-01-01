# Deployment: one PC, a NAS, and workers that come and go

**Status: draft (D062, 2026-12-15).** The user: "start thinking about packaging the app: how will it work if we run it
on a small NAS, and offload heavy jobs to other instances (my laptop, for example, which isn't available all the
time); how will it work with cron if I don't want to run it manually all the time". With Q67: "generic enough to work
on Linux and Windows, and manageable through the web page". Nothing here is built yet.

## Three shapes, one program

| Shape | Runs | Typical machine |
| --- | --- | --- |
| **Single PC** | everything, started by hand or by the scheduler | today: this Windows laptop |
| **Hub** | the archive, the viewer, the scheduler, Telegram and the other sources, the light steps; always on | a NAS or a small server, in Docker (Linux) |
| **Worker** | heavy steps only (Whisper, embeddings, a vision model, OCR), for a hub, while it is online | the laptop with the GPU |

The same program in every shape: `tg-sync serve` (hub or single PC: viewer, scheduler and runner in one long-running
process) and `tg-sync worker --hub <address>` (a worker). The command-line commands stay for one-off runs.

## Every machine, from tiny to large (Q68)

The user: "it could run on a tiny machine without a GPU and with little RAM, on an NVIDIA DGX Spark, or on a laptop
with a small GPU: we should support all modes". So every heavy module has a CPU path and picks its size from what the
machine has: the embedding model (0.6B on a small machine, 4B or larger with memory to spare), Whisper's model and
threads, the GPU backend (none, Vulkan, CUDA). The Docker image is built for **x86-64 and ARM64** (the Spark and most
small NAS boxes are ARM). A machine announces its capabilities (as a worker does), and the settings page offers only
what fits it.

## Jobs: the same from the web page as from the command line (D065)

The user: "all jobs should be manageable from the web UI alike with the CLI". Built: a registry (`jobs.py`)
declares each job once (sync, links, offline steps, OCR, transcribe, verify, rebalance media, refresh the chat list):
its command, its parameters, and the exclusive resources it holds, named like the runner's (a source's session,
`source:telegram`; later `source:mail:<account>`), so two runs of one source never share its session while other runs
go together. The **Jobs page** shows a form per job, starts the very same command as a child process (the viewer
stays responsive; its output goes to `logs/jobs/<run>.log`), shows each run's live progress, and **Stop** acts as
Ctrl+C (CTRL_BREAK on Windows, SIGINT elsewhere): the run ends after its current step, safe to start again. Every run,
from the page or the command line, is recorded in `job_runs` (migration 30) with how it started, how long it took and
how it ended. The scheduler (above) will start jobs the same way, recorded as "schedule".

## Packaging

- **The Python side is the standard library only**, so the program itself is a folder of `.py` files on any OS.
- **Native pieces per platform**, behind small interfaces (the platform layer):

| Piece | Windows | Linux (Docker) |
| --- | --- | --- |
| TDLib | `tdjson.dll`, built with MSVC (today) | `libtdjson.so`, built in the image |
| Whisper, llama.cpp | built with MSVC, Vulkan | built in the image (CPU; Vulkan or CUDA where the NAS has a GPU, usually not: workers do it) |
| vec1 | `vec1.dll` | `vec1.so` |
| Secret unlock | Windows Hello (TPM) | a passphrase typed in the web page, or a key file / Docker secret (opt-in) |
| OCR | Windows' own OCR | needs a choice: Tesseract, or a small vision model through llama.cpp (each a dependency: trust analysis first) |
| Video and audio decoding | Media Foundation (`win_audio.dll`) | needs a choice: ffmpeg (a dependency) |

- **Docker image:** a multi-stage build (build TDLib, whisper.cpp, llama.cpp and vec1 from the pinned sources of
  depbook; copy them and the Python program into a slim image). Volumes: the archive (`output/`), TDLib's data,
  the vault, the models. One port: the viewer.
- **Windows: the kept app (D074), the first distribution.** See below.
- **To do, in this order:** the Docker image (above); a Python package (`pip install`, the native pieces fetched or
  built per platform) as the third shape.

## The Windows app (D074, D075)

**The program** (replaced whole on upgrade), `%LOCALAPPDATA%\Programs\kept\`:

```
python\        python.org's embeddable Python 3.14.11 (depbook), its ._pth pointing at ..\app\kept.zip
app\kept.zip   the program (D125): its code compiled for that Python, with the source, and the viewer's files
bin\           tdjson.dll and its DLLs, hello_key, win_ocr, win_audio, vec1, whisper-cli, llama.cpp's tools
kept.com       the command: `kept sync`, `kept serve`... in a terminal
kept.exe       double-click: serve with its tray icon, the viewer in the browser, no console window
README.txt, LICENSES\
```

**Settings: one chain of files (Q83).** Built-in defaults < `settings.toml` beside the program (the app's folder, or
the repo; an upgrade keeps it) < `settings.toml` in the data folder's `crucial\` < the settings page's changes (kept in
the archive). Every file may hold every section; the page says which file a value came from. `[data] folder` (where
the data is) is read from the program's file alone, since the other file lives inside the data. `[viewer]` holds
`host` (a loopback address only, until the viewer has a login), `port` and `name` (what the browser opens; passkeys
need a name).

**The data** (never touched by an upgrade except migrations, which back up first), `%LOCALAPPDATA%\kept\` by
default or the program's `[data] folder`, laid out by what it takes to get each part back (the user: "make sure the
layout clearly signals what is copyable, regeneratable and downloadable"):

```
README.txt
crucial\         COPY THIS to back up: it cannot be made again (D254)
  archive.sqlite           messages, their versions, your tags, notes and decisions
  telegram\                TDLib's database: the account's login (sealed; a copy logs in as you)
  secrets\vault.json       the secret store (sealed)
  settings.toml, kept.json, relink\, copies\   settings, the last build's record, what kept changed in Telegram
media\           pictures, videos and files (Telegram may have deleted them since)
  media.sqlite, files\
costly\          made again only by days of the graphics card
  projections.sqlite       translations, text in pictures, descriptions, speech, link captures (archive 62)
  vectors.sqlite           the search index by meaning, its buckets trained (archive 66, D259)
  people.sqlite            the faces found in the pictures (archive 66)
rebuildable\     kept makes these again on its own in minutes: safe to delete
  derived.sqlite           the word index, facts, picture fingerprints
  search\, compare\        search queries' vectors, Compare's files
downloadable\    fetched again when needed
  models\                  Whisper, the embedding and vision models (by SHA-256, from depbook)
scratch\         temp files, live state, logs, the viewer's cache, Telegram's downloads
  before-upgrade\          the archive copied before each migration (the last two, Q273)
  events.sqlite            what changed, for serve and the open pages; the last hour (D262)
test\            the same layout for Telegram's test servers (--test)
```

**Built (2026-12-15):** the settings page's *Data and models* card (`<tg-data-folder>`, `datafolder.py`) shows the
data folder with the size of each part, **Open** (Explorer), **Terminal here** (a console in the folder with `kept`
on its PATH), **Move to...**, and the models with a **Download** button each (`models.py`, the `models` job; those the
settings need are marked). A move is noted as `[data] move_to` in the program's settings.toml and done when kept
starts next, before anything opens the data (the archive is open while it runs): the data's parts move (renamed on
the same disk, copied and checked across disks), kept's `run/` stays, `[data] folder` is written; a failure moves
everything back and says why; Cancel takes the request back. Running from
the source tree uses `<repo>\dev-data\` unless the repo's settings.toml names a folder, so the source and the app
never share an archive by accident (each reads its own program folder's file).

**Models are not in the app** (the user: "make sure you don't pack huge models, the app should allow to download
them"): Settings lists each model a module needs, with its size and Download; the download is a job (resumable,
through the web proxy when set, checked by SHA-256, then moved into place).

**The repo's data moved in (Q80, done 2026-12-15):** a one-time `move-data` renamed 30.5 GB into
`%LOCALAPPDATA%\kept` (the login moved, never copied); the command was then removed with the rest of the code that
only served the time before the first release (the user: "the app isn't published yet, clean up all transitional
code").

## Scheduling instead of manual runs

- **Built into `serve`:** jobs with a schedule, set on the settings page: sync the archived chats every N hours, check
  links again daily, run the offline steps whenever there is work, verify files weekly. Each shows its last and next
  run; a run missed while the machine was off runs on the next start.
- **Unattended needs unlocked secrets.** Windows Hello needs a person: `serve` asks for the fingerprint once when it
  starts and keeps the keys in memory until it stops, so its schedule runs unattended after that. On a NAS, the
  passphrase is typed in the web page after each start (keys in memory only), or, opted into, read from a key file
  or a Docker secret (the machine's disk then guards the key).
- **OS schedulers** (cron, systemd timers, Task Scheduler) can still call `tg-sync run <job>`, where the secrets unlock
  unattended (a key file); otherwise the built-in scheduler of a running `serve` is the way.

## Workers that come and go

- A worker **pairs** with the hub once (a code shown on the hub's settings page; the worker keeps a token in its own
  vault), then announces what it can do: its engines and versions, its GPU and memory.
- The hub keeps every queue (each step's `pending`, D061). A worker **leases** a batch for a step it can run: the hub
  sends the batch's inputs (the files, or the texts), the worker processes them and posts the results, and the hub
  `keep`s them. A lease expires (minutes, renewed by a heartbeat), so a laptop that sleeps or leaves gives its work
  back; nothing is lost and nothing is kept twice (results carry the engine version and the input's hash).
- Each step says where it may run: **hub only** (Telegram and every source: one owner of each session), **anywhere
  with the capability** (OCR, Whisper, embeddings), **prefer a worker** (heavy GPU steps: the hub's CPU runs them
  slowly, or waits for a worker, as set per step).
- A worker gets only its batch's inputs: never the archive, never a session or a secret of a source. Traffic between
  them uses the pairing token, over the LAN or TLS.
- Searches need a query vector at once: the hub embeds queries itself (CPU, a small model is enough) or asks an
  online worker.

## The viewer beyond this PC

Today the viewer answers only on 127.0.0.1. On a hub it is reached from other machines, so it needs a **login** (a
password stored as an scrypt hash, a session cookie; later a passkey) and **HTTPS** (a reverse proxy, or a
certificate of its own). The write token stays for changes.

## Upgrades keep everything (D064)

The user (2026-12-15): "we should think about data migration, so everything downloaded is kept when we release a new
version".

**Built (2026-12-15):**
- **A backup before every migration:** when a new version finds migrations to apply, it first copies the archive
  with SQLite's online backup (consistent while the viewer reads) to `output/backups/archive-schema<N>-<time>.sqlite`,
  keeping the last three; it refuses to migrate when the disk cannot hold the copy. The copy is as private as the
  archive (git-ignored, never uploaded).
- **An archive from a newer version is refused, untouched:** an older tg-sync started on it says to update itself.
- **Each migration in its own transaction** (`BEGIN IMMEDIATE`); a second process starting at the same time skips a
  migration the first one applied, and a failed migration rolls back whole.

**Three files (D066, built):** `archive.sqlite` (what cannot be made again, the only one backed up), `media.sqlite`
(static small media, keyed by hash) and `derived.sqlite` (computed, rebuildable), attached as one database. A backup
before a migration is now about a quarter of the old size.

**Folded before the first release (2026-12-15):** the 32 development migrations and the one-time split into three
files became one schema (`archive.SCHEMA_VERSION` = 32, `MAIN_SCHEMA`, `MEDIA_SCHEMA`, `DERIVED_SCHEMA`), checked
statement by statement against the user's archive (identical). A new archive is made at 32; `MIGRATIONS` starts at
33 with the first release that changes the schema; an archive below 32 (a development version) is refused.

**Rules for every release:**
- **The raw layer is never dropped or rewritten by a migration**; migrations add tables and columns, or copy into new
  shapes and keep the old until the new is checked. Derived data (facts, documents, vectors, the neutral layer) is
  rebuilt by steps in the background, never inside a migration: a big reshape is a rebuild, not a blocking upgrade.
- **The overlay is migrated with a mapping kept** (old keys to new ids), so no decision of the user is lost.
- **The media store never moves in a migration:** files are named by their hash; moving between the database and
  files is the `media` command's job, recorded.
- **Golden archives in the tests:** from the first public release, each release's schema gets a small made-up
  archive in `tests/fixtures/`, and every later version must upgrade all of them, checked item by item.
- **Versions recorded:** the program version and the schema in `meta`; `tg-sync migrate --check` (planned) reports
  what an upgrade would do and the space it needs, without changing anything.
- **TDLib, the vault and other formats:** TDLib upgrades its own database forward (no way back) when a newer
  TDLib opens it. **It is not copied first** (Q85): that folder is the login, and it exists once; if a conversion ever
  fails, or a release is rolled back, the user logs in again, and the archive is untouched. The vault has a format version; a new vault format keeps the old record until
  the new one opens.
- **Docker:** the archive, TDLib's data, the vault and the models are volumes; a new image migrates at start (backup
  first); going back = the previous image plus the backup.
- **An escape hatch:** an export of the neutral layer (JSON lines plus the media files, planned) readable without
  tg-sync, so the data never depends on one version of the program.
