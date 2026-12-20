# Developing kept

How kept is put together, for someone about to change it: its processes, its modules, the data they pass to each
other, and the resources they share. Building it: [BUILD.md](BUILD.md). The specs behind every choice:
[.claude/specs/](.claude/specs/CONTENTS.md) (decisions are named `D<n>` below).

```
python -m unittest discover -s tests       # from the repository root; no Telegram needed
PYTHONPATH=src python -m kept help        # from the source tree: dev-data\ is its data folder, never the app's
```

## Architecture

### Processes

kept is one program started as several processes. **Serve** is the long-lived one: the tray icon, the web viewer,
the job queue and the scheduler, and the key agent (a child that holds the secret store open, D146). Every long
piece of work is a **job**: serve starts it as a child process, `python -m kept <command>`, exactly as it runs when
typed in a terminal (D065). The processes share the data folder, and through it a record of who holds what.

```mermaid
flowchart LR
    user([You]) --> tray[Tray icon]
    user --> browser[Browser: the viewer's pages]
    user --> terminal[Terminal: kept GROUP ACTION]

    subgraph serve[Serve process]
        tray
        viewer[Viewer: pages and /api routes]
        queue[Job queue and scheduler]
        mend[Background run: the mend, when idle]
    end
    agent[Key agent: holds the secret store open]

    browser --> viewer
    viewer --> queue
    serve -. child .-> agent
    queue -- starts --> job1[Job process: sync]
    queue -- starts --> job2[Job process: offline steps]
    mend -. a job too .-> queue
    terminal --> job3[Job process: typed command]

    job1 --> tdlib[(TDLib: Telegram's session)]
    job1 & job2 & job3 & viewer --> data[(Data folder)]
    job1 & job3 -- asks for the key --> agent
```

The data folder (`%LOCALAPPDATA%\kept` for the app, `dev-data\` from the source tree):

| Where | What | Kept safe? |
| --- | --- | --- |
| `backup/archive.sqlite` | messages, their versions, chats, links, captures, overlays (the user's own edits) | yes |
| `backup/media.sqlite`, `backup/media/` | the files, small ones inside the database, big ones beside it | yes |
| `backup/telegram/` | TDLib's database: **the account's login**, encrypted | yes, never copied |
| `backup/secrets/` | the secret store: API keys, the TDLib key, sealed with Windows Hello | yes |
| `rebuildable/derived.sqlite` | what the modules work out: text in pictures, transcripts, the search index, faces | remade if lost |
| `rebuildable/limits.json`, `users.json` | who holds which named resource, and which graphics card memory | live state |
| `rebuildable/logs/` | `kept.log`, `tdlib.log`, each job's own log | |
| `downloadable/models/` | the AI models, fetched from Data and models, checked by SHA-256 | refetched |

### The core and its modules

The core knows nothing about Telegram, OCR or X. It is a registry, a store, a runner and a viewer; everything else is
a **module** that registers a manifest when it is imported (`core/registry.py`, D101). The build names its modules in
one place, [installed.py](src/kept/installed.py).

```mermaid
flowchart TB
    subgraph core[The core]
        registry[registry: the manifests]
        store[store: archive, media, versions, tags]
        runner[steps/pipeline: the runner]
        jobs[runs: jobs, queue, scheduler, doctor, mend]
        viewerc[viewer: pages, routes, settings]
        cli[cli: the command tree]
        limits[core/limits: named locks]
        gpu[steps/gpu: card leases]
    end

    subgraph modules[Modules, in installed.py's order]
        whisper[whisper: speech in videos and voice]
        ocr[ocr: text in pictures and frames]
        embeddings[embeddings: the search index by meaning]
        x[x: X posts, threads, captions]
        telegram[telegram: the source]
        compare[compare: a folder against the archive]
        people[people: faces grouped into people]
    end

    modules -- register a Manifest --> registry
    registry -- steps --> runner
    registry -- commands --> cli
    registry -- jobs --> jobs
    registry -- routes, pages, settings --> viewerc
    registry -- services --> store
```

What a manifest can contribute (`registry.Manifest`):

| Field | What | Who uses it |
| --- | --- | --- |
| `accepts`, `produces` | the data types it works on and makes | the runner orders steps by them |
| `services`, `publishes`, `consumes` | functions others call by name (`registry.ask("texts-of-message", ...)`) | the core and other modules |
| `steps` | `(settings, chat_id, label) -> [Step]`: its work for the runner | sync, the mend, the Offline steps job |
| `commands` | `kept <its name> <action>`: one group per module, named after it (D148) | the command line |
| `jobs` | what the Jobs page can start, with what it `holds` and its `power` | the queue |
| `routes`, `pages`, `static` | `/api/...` handlers, its own page and browser files | the viewer |
| `settings`, `declares`, `health` | its settings section, its form, its This PC checks | Settings |
| `engines`, `limits` | its engines in an extension point, and what their work shares | Settings, the runner, `core/limits` |
| `tables`, `schema` | its own tables in the shared databases (no one else reads them) | the store |

The modules today:

| Module | Accepts | Produces | Its command | Its own tables |
| --- | --- | --- | --- | --- |
| telegram | | `message:`, `file:`, `text:transcript` | `kept telegram login, sync, capture-links, chats...` | (the archive's core tables) |
| x | `link:` | `capture:thread`, `capture:captions`, `text:captions` | `kept x import` | |
| ocr | `file:image`, `file:video` | `text:ocr` | `kept ocr read` | `media_text`, `media_description` |
| whisper | `file:video`, `file:audio` | `text:transcript` | `kept whisper transcribe` | `media_speech` |
| embeddings | `text:` | (its vectors, reached by search) | | `vector_docs`, `vector_index` |
| people | `file:image` | `face:fingerprint` | `kept people list, name, merge...` | `faces`, `overlay_people`... |
| compare | | | `kept compare folder` | |

### How data flows between modules

A source produces items and files; every other module is a consumer of some data type and maybe a producer of
another. The runner wakes a step when what it accepts was produced (D061, D101): the text read in a picture goes
into the search index without either module knowing the other.

```mermaid
flowchart LR
    tg[telegram: sync] -- "message:" --> archive[(archive.sqlite)]
    tg -- "file:image, file:video, file:audio" --> media[(media store)]
    archive -- "link: (in messages)" --> x[x: captures]
    x -- "capture:thread, text:captions" --> archive

    media -- "file:image, file:video" --> ocr[ocr: vision model or Windows OCR]
    media -- "file:video, file:audio" --> whisper[whisper]
    media -- "file:image" --> people[people: YuNet + SFace]

    ocr -- "text:ocr" --> derived[(derived.sqlite)]
    whisper -- "text:transcript" --> derived
    people -- "face:fingerprint" --> derived

    archive -- "text: (messages)" --> emb[embeddings]
    derived -- "text: (read and heard)" --> emb
    emb -- vectors --> derived

    derived --> viewer[viewer: chat pages, Timeline, search, People]
    archive --> viewer
```

### Resources and their consumers

Work that shares something takes it by name. There are three kinds of limit, each for its own reach:

- **Named locks across processes** (`core/limits.py`, D118, D150), each taken **to read** (shared) or **to write**
  (alone) and **held only while used**. A queued job waits while a name it declares (`Job.holds`) is written by
  another; a running job stops counting as a holder once its process lets go.
- **Graphics card leases** (`steps/gpu.py`, D089): by the card's memory, across processes; models share a card while
  they fit, else take turns, and an idle holder gives way.
- **The runner's slots inside one process** (`steps/pipeline.py`): `cpu`, `net:<host>`, `db.write`, each sized by
  the modules' declared limits.

| Resource | Kind | Writers (alone) | Readers (shared) |
| --- | --- | --- | --- |
| `source:telegram` | lock, 1 at most: TDLib opens its database once | a sync or link capture while it asks Telegram; Refresh the chat list; the mend's Telegram passes; the Secrets page's login; the mirror Test | none |
| `chat:<id>` | lock | a sync's and a link capture's Telegram part for that chat | each batch of a step of that chat (OCR, Whisper, faces) |
| `index` | lock | the search index step, while it works | none: a search reads SQLite's snapshot |
| the graphics card | lease by memory | the vision model (OCR), Whisper, the embedding model | |
| `cpu` | slots in a process | Windows OCR (`ocr.windows_at_once`), hashing | |
| `net:api.fxtwitter.com`, `net:video.twimg.com` | slots in a process, 1 a second | X's captures | |
| `db.write` | slot in a process | every step's `keep` (short) | |
| the secret store | the key agent | asked for a key by each process that opens Telegram | |

```mermaid
flowchart LR
    subgraph consumers[Consumers]
        sync[Sync job]
        links[Capture links job]
        mendj[Mend: background run]
        login[Secrets page login, mirror Test]
        ocrs[OCR step]
        whs[Whisper step]
        faces[People step]
        embs[Search index step]
        search[Viewer: search]
    end

    subgraph locks[Named locks: core/limits.py]
        tgl{{"source:telegram"}}
        chat{{"chat:id"}}
        idx{{index}}
    end
    card[[Graphics card leases: steps/gpu.py]]
    db[(SQLite: snapshot reads, one writer)]

    sync -- write, while asking Telegram --> tgl
    links -- write --> tgl
    mendj -- write --> tgl
    login -- write --> tgl
    sync -- write, history and downloads --> chat
    links -- write --> chat
    ocrs -. read, per batch .-> chat
    whs -. read, per batch .-> chat
    faces -. read, per batch .-> chat
    embs -- write, while it works --> idx
    ocrs & whs & embs --> card
    search --> db
```

**Rules every consumer follows** (the bug patterns behind them: [85-BUG-PATTERNS](.claude/specs/20-technical/85-BUG-PATTERNS.md)):
- Take a resource where it is used, not where the work is planned, and let it go as soon as the work that needs it
  ends: a sync closes Telegram's session before its pictures are read (D150).
- Every wait ends (D110): a job waits for a lock up to 10 minutes, an action 30 seconds, then is refused saying who
  holds it. A step never waits for a lock: held elsewhere, it leaves its work to that run.
- One run never waits for itself: a sync's own steps read the chat its downloads write.
- A holder with nothing to do gives way when another waits (the card's lease).

### A sync, step by step

How one sync of one chat takes and lets go of what it uses. Its offline steps begin beside its downloads, and go on
after Telegram's session is closed, when the queue starts the next sync.

```mermaid
sequenceDiagram
    participant Q as Job queue
    participant S as Sync process
    participant T as source:telegram
    participant C as chat:id
    participant R as Runner steps
    participant N as Next queued sync

    Q->>S: start (Job.holds counts until it takes it)
    S->>T: take to write (opens TDLib)
    S->>C: take to write
    S->>R: start OCR, Whisper, faces, index beside the downloads
    loop history pages and files
        S->>S: read history, download files (throttled)
        R->>C: read, per batch (same run: allowed)
    end
    S->>S: refresh the chat's row and avatar
    S->>C: let go
    S->>T: let go (session closed)
    Q->>N: start: Telegram is free
    R->>R: go on reading pictures and indexing
    R-->>S: done, the run ends
```

With several chats, each chat's steps stop after their batch when the next chat's Telegram part begins, and run
again once the session is closed: one chat's models on the card at a time.

### The job queue

```mermaid
stateDiagram-v2
    [*] --> Queued: Jobs page, schedule, Doctor, command line
    Queued --> Queued: a name it holds is written by another, or the power level holds it (D132)
    Queued --> Running: its names are free
    Running --> Running: takes and lets go of locks as it works
    Running --> Done: ends (exit code recorded)
    Running --> Stopped: Stop (Ctrl+Break), or a job of yours needs what the mend holds (D106)
    Stopped --> [*]: it continues where it stopped when run again
    Done --> [*]
```

## Where to start

- A new data source or consumer: a module with a manifest ([90-MODULES](.claude/specs/20-technical/90-MODULES.md)),
  listed in [installed.py](src/kept/installed.py).
- A new step: `pending` (a query for what lacks its output), `process` (the heavy work, reading only), `keep`
  (writing, briefly); name what it `uses` and, if another run must not do it at the same time, its `locks`
  ([40-RUNNER](.claude/specs/20-technical/40-RUNNER.md)).
- A new long piece of work: a `Job` in its module's manifest, with what it `holds` and its `power`.
- Code that only upgrades older data: `src/kept/transitional/`, one module per transition
  ([70-RELEASES](.claude/specs/20-technical/70-RELEASES.md)).
- Test fixtures use made-up content only: `example.com`, `someone`, ids like `1111…`.
