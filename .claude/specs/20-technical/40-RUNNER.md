# The runner: steps in parallel, limits built in

**Status: in progress (D061, Q61, 2026-12-15).** Built first: the framework (`pipeline.py`), OCR and speech moved onto
it, embeddings as its first new step. Telegram's own steps (reading history, downloads, link captures) join it later.

## Steps

A **step** turns inputs into outputs and is idempotent: its queue is a query for what lacks its output at its
`engine@version`, so an interrupted run continues where it stopped, and a new engine version redoes its work.

```python
class Step(Protocol):
    name: str                      # "ocr", "speech", "embeddings"
    phase: str                     # for progress: "reading text in pictures"
    unit: str                      # "pictures"
    uses: tuple[str, ...]          # resources held while a batch is processed: "cpu", "gpu", "net:<host>", "telegram"
    after: tuple[str, ...]         # steps whose output can give it more work ("downloads" for anything on files)
    batch: int                     # items per batch
    def pending(self, db) -> list[Work]:  ...     # Work(key, payload): what is left, at most a page
    def process(self, db, batch) -> list[Done]: ...  # the heavy part: reads at most, no writes
    def keep(self, db, done) -> None: ...         # a short write of the results
```

## Resources and their limits

Steps never pace themselves: they name the resources a batch needs, and the runner holds a limiter for each.

| Resource | Limit | Used by |
| --- | --- | --- |
| `telegram` | one TDLib client; the shared request budget; `FLOOD_WAIT` pauses every Telegram step | history, downloads, Telegram's previews, origin checks (later) |
| `net:<host>` | one request at a time per host, a pause between, backoff on 429 | FxEmbed, X's video server, YouTube, IMAP, Toggl |
| `gpu` | one batch at a time (4 GB of video memory) | Whisper, embeddings, a vision model |
| `cpu` | `cpu_slots` batches at a time (default: cores / 2) | OCR, video frames, hashing |
| `db.write` | one writer; `keep` is short | every step |

What does not share a resource runs at the same time: while Telegram is paced, OCR, Whisper and the embeddings go on.

## Modules set their own limits, the settings page orders them

The user (2026-12-15): "each module configures its own pacing and throttling"; "in the configuration UI you add
different modules, test them and, if available, reorder their priority".
- A module (a source, capturer, enricher, engine) **declares the limits of the resources it uses**: FxEmbed one
  request at a time with a pause between and backoff on 429, Telegram its request budget and FLOOD_WAIT, Whisper the
  GPU slot, a cloud model its money per run. The runner builds its limiters from these declarations; the settings
  page shows them per module and lets the user change them.
- **Each extension point is a list of modules** on the settings page: transcript sources (X's own captions, FxEmbed's
  captions (Q65), Telegram's, Whisper), OCR engines, embedding engines, capturers, later sources. Each line: enabled or
  not, a **Test** button (the module's health check, with the commands that fix it), and drag to **reorder its
  priority**; a module that is not available is shown greyed with why. The first available one that succeeds wins;
  the rest are fallbacks.

## Running

- One thread per step, in one process: DLL calls through ctypes and subprocesses release Python's lock. Only the
  process running Telegram steps opens TDLib; the viewer and MCP never do.
- A step loops: take a page of `pending` (minus what failed in this run), process it in batches holding its
  resources, `keep` the results under `db.write`, and look again. With nothing left it waits while a step it comes
  `after` is still running (woken when that step keeps a batch), and ends when they have all ended.
- A producer outside the runner (the downloads of a sync) is registered as a step that ends when the sync says so.
- Progress: one live line per step (D052), its total growing as new work appears.
- `python -m tg_sync work` runs the offline steps over every chat: no Telegram, no fingerprint.
- Later, a step's batch can run on another machine (a worker leasing it from the hub): see
  [50-DEPLOYMENT](50-DEPLOYMENT.md).
