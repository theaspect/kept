# Jobs, the background run and the Doctor

Everything that takes a while in kept is a **job**: a sync, a link capture, the offline steps, an import, a model
download. This module runs them the same way from the 🏃 Jobs page and from the command line. It queues them when they
need the same thing, runs them on a schedule, mends the archive by itself while the PC is idle, and the Doctor says
what is missing.

[Back to the main README](../../../README.md)

## Jobs

The 🏃 Jobs page (`/jobs`) starts any job with a form, shows its live progress, and stops it. Stop is like Ctrl+C: the
run ends within seconds, what it kept stays, and the next run continues from there. Every run, from the page, a
schedule or the command line, is listed with how it ended and its log.

| Job | What it does |
| --- | --- |
| Sync | read new and changed messages from Telegram, download their files, capture their links, then read and transcribe what arrived |
| Capture links | ask Telegram about the links of archived messages not captured yet |
| Refresh the chat list | ask Telegram for the list of chats and folders again |
| Look at an article again | ask Telegram for an archived Instant View again |
| Verify files | check stored files against Telegram's sizes and their roles |
| Import an X export | an X data export into the archive |
| Offline steps | text in pictures and videos, speech, the search index, at once |
| Read text in pictures / Transcribe | one offline step only |
| Doctor | count what is missing; Fix makes what is quick and queues the rest |
| Mend the archive | the background run, started by hand |
| Rebalance media | move files between the database and the folder as the settings say |
| Download a model | fetch a model, checked by its SHA-256 |
| Compare a folder | a folder on this PC against the archive |

**The queue.** Two jobs that need the same thing do not run at once: one Telegram session at a time (a second sync
waits for the first), one import, one doctor check. A job that cannot start yet joins the queue and starts by itself
when its turn comes. Jobs that need nothing in common run side by side, and the offline steps take turns on the
graphics card as they need.

**Schedules.** Give a job an interval on the Jobs page and press Schedule: it runs every so often while kept runs. A
run missed while the PC was off runs once at the next start.

**Stopping kept stops its jobs.** *Stop serve* in the tray (or Ctrl+C) asks each job kept started (from the page, a
schedule, the background run) to stop, as Stop on the Jobs page does: each saves what it did and continues from there
next time. A job still running 30 seconds later is ended by force, with what it started (llama.cpp, Whisper), so
nothing is left running. Queued jobs stay queued and start when kept starts again. A command you typed in a terminal
is yours: it goes on.

## In the background

While kept runs and no job has run for 5 minutes, it mends the archive by itself, at low priority:

1. the quick things (the word index, picture fingerprints, file details);
2. with Telegram, only while the secret store is already open (it never asks to unlock): a sync of each chat with
   files still to download or history still to read, the links never asked about, then a quick sync of each chat not
   checked for 6 hours;
3. the offline steps left: text in pictures, transcripts, the search index.

A job you start that needs Telegram makes it stop at once, and it comes back later; what it did stays.

**Three levels: Off, Low power, Full power** (the tray icon, or Settings; D132). Every job is marked ⚡ low,
⚡⚡ high, or ⚡ then ⚡⚡ (a sync reads and downloads, then reads pictures and transcribes what arrived). At Low power
the high parts (reading pictures, transcribing, the search index: the graphics card, every core) wait: inside a run,
and a job that is only high waits in the queue. Jobs you start follow the level too, unless Settings says otherwise.

**Off pauses everything.** Untick *Background work* (the tray icon, or Settings) and every job kept started stops
within seconds, saving its work, and goes back to the front of the queue; the queue and the schedules hold, and a job
started from a page waits there too. Tick it again: the paused jobs continue first, where they stopped. A command typed
in a terminal is not paused. Settings (🩹 *In the background*):

| Setting | Default |
| --- | --- |
| Background work (off: everything paused) | on |
| Start after | 5 minutes after a job you started |
| Look for work every (can it run: nothing else running) | 1 minute |
| Files and history | on |
| Links never asked about | on |
| Offline steps | on |
| New messages: check each chat every | 1 hour (0: never) |

Only chats in "all chats" are synced this way (each chat's own settings).

## Doctor

The 🩺 Doctor page (`/doctor`) counts what is missing in the archive, by kind and by chat: text not read in pictures,
transcripts and search entries not made, files not downloaded or stored wrong, stretches of history never read, links
never asked about. It follows each chat's own settings: text in pictures switched off in a chat is not missing there.

- **Check** changes nothing.
- **Fix** makes the quick things at once and queues the offline steps.
- **Fix with Telegram** also queues a sync of the chats missing files or history, and a link capture.

## Commands

| Command | What it does |
| --- | --- |
| `kept jobs list` | the runs, the queue, the steps' turns on the graphics card |
| `kept jobs start [NAME [options]]` | start a job now, or queue it; with no NAME, the jobs and their options |
| `kept jobs stop RUN [RUN ...]` | stop runs by number |
| `kept jobs log RUN [LINES]` | the end of a run's log |
| `kept jobs cancel N` | take a job out of the queue |
| `kept jobs schedules` | the schedules |
| `kept jobs schedule NAME --every MINUTES [options]` | run a job every so often while kept runs |
| `kept jobs unschedule N` / `enable N` / `disable N` | remove, turn on or turn off a schedule |
| `kept doctor check` | count what is missing; changes nothing |
| `kept doctor fix [--telegram]` | make the quick things, queue the offline steps; `--telegram` also queues syncs and link captures |
| `kept doctor mend` | one background run now |

A run started from the page keeps its output in the data folder's `rebuildable\logs\jobs\`.

## What it sends outside this PC

Nothing of its own. The jobs it runs talk to Telegram, FxEmbed or Hugging Face as their own modules say.
