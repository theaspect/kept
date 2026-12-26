# Compare a folder

An extension that checks any folder on this PC against kept. It shows which of the folder's files are also in kept,
which pictures are similar to one in kept, and which files are duplicated inside the folder. It is meant for tidying up
a Downloads or photo folder, one not meant for kept: you see what is safe to remove because kept has a copy. Nothing
is copied into kept, unless you take a bigger copy of one of kept's pictures in as its original (below).

[Back to the main README](../../../../README.md)

## Using it

Open **🔍 Compare** in the viewer's header (`/compare`), give it a folder, and compare. The comparison runs as a job
(its progress is on the Jobs page). A big folder takes a while the first time; after that, only the files that changed
are read again.

Each file gets one of four states:

| State | Means |
| --- | --- |
| ✓ **also in kept** | kept has the very same bytes; the page names the messages that hold them |
| ≈ **similar to a picture in kept** | a resized or re-saved copy of a picture in kept (Telegram recompresses what it is sent): look before deleting |
| • **not in kept** | kept has no copy: it stays in the folder, never moved to the Recycle Bin |

Checkboxes above the list choose which of these it shows; *not in kept* is off at first, as there is nothing to do
about those files. The page shows the folder as a tree. Tick files one by one, or use *Tick everything also in
kept*, then move what you ticked to the **Recycle Bin**. Nothing is deleted outright, and each file is checked again
first. A file is refused if it changed since the comparison, or if it is not in kept.

It is for removing what kept has, not for tidying the folder in general: files repeated inside the folder are simply
*not in kept* unless kept has them (Q209). The list opens with the biggest first and hides files under 10 MB (both
remembered), and offers the usual folders at a click (the whole home folder, Desktop, Documents, Downloads, Telegram
Desktop's), written `~\\...` so the page never holds your user name. The last 10 folders compared drop down under
the box (the browser's own list, kept in this browser); taking one shows its last comparison at once.

Pictures are compared by the small thumbnail a camera or a phone stores inside a JPEG, with the same fingerprint the
archive uses for its own pictures, so a big folder does not need every picture decoded. Pictures in other formats are
compared by their bytes only.

## A bigger copy: the original

Telegram recompresses the pictures it is sent, so a photo's copy in a folder (the camera's, the phone's) often has more
pixels than kept's. A similar picture that is bigger says so on its row ("bigger: 4032×3024 against kept's 1280×960"),
with **Take as original**; tick several and **Take … bigger ticked in as originals** asks once for all of them.

- Only on your word, and only a file still as compared and bigger by pixels than kept's picture.
- It is copied into kept as it is: the folder's file stays, and is then *also in kept*, so it can go to the Recycle Bin.
- It belongs to the picture, so every message showing that picture gets it: the card keeps Telegram's copy, with a mark
  under it ("🖼 Original · 4032×3024") that opens the original, and "has location" when the camera wrote where it was
  taken (kept is on this PC: the location stays in the file).
- **Remove…** on that mark forgets it after asking; its file goes to the Recycle Bin.

## Commands

| Command | What it does |
| --- | --- |
| `kept compare folder PATH [--output json]` | compare a folder with the archive; nothing is copied or removed (the page moves what you tick to the Recycle Bin) |

kept's own data folder is never compared, listed or removed, even under a folder that holds it (the home
folder): its media are the archive's own copies, every one of them "also in kept".

It has no settings. What it remembers about the folder's files (their hashes, by path, size and time) is in
`rebuildable\compare\files.sqlite`, a database of its own: never archived nor backed up, and made again by reading
the files when lost. Each folder's last comparison is kept there too, a row a file, so the page asks for what it shows:
the files not in kept only when ticked, the biggest 5,000 of the size chosen. A file also in kept, or a picture like
one in kept, opens a preview in place (▸ before its name): kept's own copy, the same bytes, or the picture it looks
like.

## What it sends outside this PC

Nothing.
