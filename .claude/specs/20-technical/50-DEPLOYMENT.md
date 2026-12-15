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
  ALLOWLIST.md; copy them and the Python program into a slim image). Volumes: the archive (`output/`), TDLib's data,
  the vault, the models. One port: the viewer.
- **Windows:** the folder with its build scripts (today); later a zip with the built DLLs.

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
