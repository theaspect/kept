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

## Running

- One thread per step, in one process: DLL calls through ctypes and subprocesses release Python's lock. Only the
  process running Telegram steps opens TDLib; the viewer and MCP never do.
- A step loops: take a page of `pending` (minus what failed in this run), process it in batches holding its
  resources, `keep` the results under `db.write`, and look again. With nothing left it waits while a step it comes
  `after` is still running (woken when that step keeps a batch), and ends when they have all ended.
- A producer outside the runner (the downloads of a sync) is registered as a step that ends when the sync says so.
- Progress: one live line per step (D052), its total growing as new work appears.
- `python -m tg_sync work` runs the offline steps over every chat: no Telegram, no fingerprint.
