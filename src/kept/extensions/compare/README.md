# Compare a folder

An extension that compares a folder on this PC with the archive. It shows which of the folder's files Kept already
keeps, which pictures look like one it keeps, and which files repeat inside the folder. It is meant for tidying up a
Downloads or photo folder: you can see what is safe to remove because Kept has it. Nothing is copied into the archive.

[Back to the main README](../../../../README.md)

## Using it

Open **⇄ Compare** in the viewer's header (`/compare`), give it a folder, and compare. The comparison runs as a job
(its progress is on the Jobs page). A big folder takes a while the first time; after that, only the files that changed
are read again.

Each file gets one of four states:

| State | Means |
| --- | --- |
| ✓ **in Kept** | the archive keeps the very same bytes; the page names the messages that hold them |
| ≈ **looks like a Kept picture** | a picture that looks like one Kept keeps (re-saved or resized: Telegram recompresses what it is sent) |
| ⧉ **repeats here** | the same bytes are elsewhere in this folder |
| • **only here** | found nowhere else: it stays in the folder |

The page shows the folder as a tree. Tick files one by one, or use *Tick everything in Kept* and *Tick repeats (one
stays)*, then move what you ticked to the **Recycle Bin**. Nothing is deleted outright, and each file is checked again
first. A file is refused if it changed since the comparison, if it is found nowhere else, or if it is the last copy of a
repeat.

Pictures are compared by the small thumbnail a camera or a phone stores inside a JPEG, with the same fingerprint the
archive uses for its own pictures, so a big folder does not need every picture decoded. Pictures in other formats are
compared by their bytes only.

## Commands

| Command | What it does |
| --- | --- |
| `kept folder compare PATH [--output json]` | compare a folder with the archive; nothing is copied or removed (the page moves what you tick to the Recycle Bin) |

It has no settings. What it remembers about the folder's files (their hashes, by path, size and time) is in
`rebuildable\derived.sqlite`, and can be made again.

## What it sends outside this PC

Nothing.
