# Bug Patterns

The kinds of bugs kept has had, where they came from, and the check that catches each one. It is drawn from the
fixes of 2026-12-14 to 2026-12-23 (the commits named below). Read it before a refactor, a new wait or thread, a
new progress bar, a page that lists many things, a number shown to the user, or a change to the build. Add a
pattern when a bug fits none of these.

## 1. A failure that leaves no trace

The worst bugs did not fail loudly; they vanished. Each one took longer to find than to fix.

- Serve dropped the connection on an unexpected error and logged nothing. The page said only "Failed to fetch"
  (32e6224).
- TDLib aborted the process (0xc0000409 in ucrtbase.dll). There was no traceback and no recorded end, and the jobs
  page said "ended without saying". The only witness was Windows' Application log (14a27f3).
- A job's `print` lines were buffered into its log file. The mend's plan and its reason for skipping Telegram
  never appeared (35c1408).
- Commands were silent because a NullHandler swallowed the log setup (6c713f5).

**Check:**
- Every entry point (an HTTP handler, a thread's target, a job's main) catches `Exception`, logs it with its
  traceback, and answers or records an end.
- A child process's output is unbuffered.
- When a process "ends without saying", look in Windows' Application log for a native crash before reading the
  code.

## 2. Waits with no end, and holders that do not let go

- Two threads in `td_receive` at once made TDLib abort. `receive()` skipped the one-receiver turn that `request()`
  took (14a27f3).
- An idle GPU step kept its lease while waiting for the step that needed the card. The mend stood still for 46
  minutes, its bar at 100% (8300213).
- A deferred SQLite transaction read a stale snapshot and failed at once when another job had written. The sync of
  Saved Messages died that way (2026-12-16, `archive.connect`'s IMMEDIATE).
- Resource slots and the GPU record's lock file could wait forever.
- A dead run's lease held Telegram's session and the graphics card for two days: its process number had gone to
  Steam's, and a holder was checked by its number alone (2027-01-01: `kept telegram whoami` waited for it).
- SQLite's backup in parts (`backup(pages=N)`) starts again from the first page when another connection writes
  between two parts: the backup's copy of media.sqlite (7.4 GB) never finished while the move and a sync wrote it
  (2027-01-01, D260, a test now writes meanwhile). In one step (`pages=-1`) it reads one snapshot and writers go on.
- A connection that failed while being set up (`PRAGMA journal_mode = WAL` finding the file locked for a moment as
  another process set it up) was dropped without `close()`: CPython frees a connection only when the garbage
  collector breaks its cycle (its statement cache refers back to it), so it held the file meanwhile. The events
  file stayed locked, the next event was not told, and a page's stream hung (2027-01-01, D262).
- The opposite: a loop that never waits. The scheduler's `continue` while background work was off jumped past the
  loop's `wait` at its bottom, and serve spun a whole core reopening the archive (2026-12-19).

**Check (D110):**
- Every wait has an end, and the pause between two looks is `waiting.jittered`.
- A polling loop waits on every path: no `continue` (nor early `return` into the loop) before its wait; the body in
  a method of its own, the wait in the loop.
- A holder that has nothing to do gives the lock up when someone waits.
- A holder is its process only if that process started before it held: `processes.running(pid, since)`, never
  the number alone (Windows gives numbers again).
- Every path into a shared native resource (TDLib's `td_receive`) goes through one guard; grep for direct calls.
- A copy of a database others write is SQLite's backup in one step (or `VACUUM INTO`), never in parts.
- A SQLite connection is closed on every path, a failed setup's too (`try`/`except`: `close()`, then raise); never
  left to the garbage collector. A file several processes open is set up idempotently and retried a bounded number
  of times.

## 3. An exception of the wrong class escapes its handler

A local `TimeoutError` passed every `except TdError`, so one silent link preview ended a whole sync (14a27f3). The
test's fake TDLib raised `TdError(500, "Request timeout exceeded")`, which is Telegram's server timeout, not what
our client raised. The fake encoded the assumption the code got wrong.

A new request to TDLib (`getSupergroup`, for a channel's public name) failed 49 sync tests at once: the fake
TDLib answers only the requests it knows (5eac123, 2026-12-23).

**Check:**
- A client raises one family of errors for "the request failed" (`TdError`, now with `TdTimeout`).
- A fake raises what the real client raises: build it from the client's code, not from the API's docs.
- One item failing (a link, a file) must not end the run. Check the blast radius of each `raise`.
- A new request to TDLib gets its answer in the tests' fake in the same change.

## 4. A local name hides a module

- `thread_part` named its list `items` and then called the module `items.preview`. That crashed the newest page of
  Saved Messages, the only page with a captured X thread post (32e6224).
- `sync --chat` had a helper shadowed by its own result (b3a5a21).
- The same night, three more: a module named `raw` (the local name of raw JSON everywhere: `raw.transcript_of(raw)`),
  the viewer's locals named `ids` beside the new `ids` module (one in the request handler would have broken every
  chat page), and a parameter `waiting` in gpu.py, which imports the module `waiting` (01d050a, 6a1f0fa, 4031211).

**Check:**
- When an import is added to a function or a module, grep it for the same name used as a variable.
- Never name a local after a module the file imports (`items`, `links`, `tags`, `media`, `files`, `ids`, `waiting`).
- Name a new module so nothing would use its name as a local (`raw_messages`, not `raw`; `archive_view`, not
  `reader`).

## 5. A refactor leaves a rare branch on the old shape

The D108/D109 moves (raw JSON to `Item`) left these behind:
- `first.get('date')` on an Item;
- sites matched from links alone, which dropped hosts named only in the text;
- the X thread's captured-post branch, which no test reached.

Tests passed because they exercised the common shapes.

**Check:**
- After moving a type or a name, grep every use of the old one, including the other modules' (`sources/x` calls
  into Telegram's and the store's).
- Before calling a refactor done, open the real archive's pages: the newest page of the biggest chat, a search,
  the Timeline.
- A branch reached only by real data (captured threads, albums, forwards from hidden users) gets a made-up test.

## 5c. A page made a component, its old script still writing into it

The main page became `<kept-home>` (Lit, D095), but chat.js's status poll, written for the server-drawn rows, went
on rewriting each row's badge with `replaceChildren`. That removed Lit's markers inside it; moving a row then made
the next render stop halfway: a chat shown twice, a stray drop line (fde603c, 2026-12-19).

**Check:**
- A component's DOM is written by the component alone. Shared data reaches it as an event or a property (the
  status poll's `kept-status`), and it redraws itself.
- When a page becomes a component, grep chat.js (and every other script) for its classes and ids
  (`.chat-badge`, `[data-row]`), and move each writer into the component.
- A list whose rows move is keyed (`repeat`), so a row's element and state go with its item.
- A custom element's own fields never take a name its HTMLElement already has: `<kept-moved>` kept its fetched card
  in `this.part`, which every element has (CSS shadow parts, a token list, always truthy), and drew "loaded" before
  anything came. Not `part`, `title`, `hidden`, `id`, `slot`, `style`, `lang`, `dir`, `role`, `dataset`.

## 5b. A refactor's new meaning reaches one side only

Page addresses started naming container ids (D111); the block-editing script still read the chat from the address
and sent it as Telegram's chat id (a2a8ed5). **Check:** when an id changes meaning, grep the browser's scripts for
where they read it (`location.pathname`, `dataset.chat`) as well as the server.

A mirror's answer moved to its post's page, found by the capture's `source_url` (D252); the translation's preview
lookup selected a few columns, not that one, and the search failed with KeyError (63c096c). **Check:** when a helper
starts reading another field of its rows, grep every query that feeds it (`captures.answers`) for the columns it
selects: whole rows (`SELECT *`) wherever a helper decides from them.

## 6. A number that says the wrong thing

The user reads the bars and counts; a wrong one costs trust even when the work is right.
- A caught-up step stood at 100% while 6,361 pictures waited (35c1408).
- History of unknown length said 99% for 8,669 of 12,819 messages (226c7b6).
- A declared file size was used instead of the real one (ad676d2).
- A bar counted this run alone, not the whole chat (e8c2d53, 3f8b1f3).
- Red was shown for what could no longer be fixed (ad676d2).

- Each chat's card drew the background run's strip: OCR lit on a chat whose pictures it was not reading, and the
  run's "2.7k left" and "68.2 GB left" under every chat alike (the user: "why both blinking?", D201, 862f6b4).
- A chat's Links said "3.1k left" while the run's said 7 (the user: "i assume total couls will alwasy be greater or
  equal to specific chat counts", 2026-12-28): the run counted the messages with a link never asked about, the
  chat's own capture its every message. Both now count by one snapshot (`links.Asked`), read once for the pass.
- Comparing a home folder stood at "1,164,695 of 1,164,715 files (100%), about 0:00 left" for twelve minutes while
  its last few big files were read (the user: "looks like it hang", 2026-12-29): the bar counted files. It now goes
  by the bytes left to read, inside each file too (`current_file`).

**Check:**
- Every bar says what its whole is.
- Work whose items differ hugely in size (files to read or download) goes by bytes, and a long item reports its
  bytes as it goes: a count of items stands still on the biggest.
- A step at 100% that may get more is not the main bar.
- An unknown total shows a count, never a made-up share.
- A figure under a chat is that chat's, and a stage is lit there only while it works on that chat. The whole run's
  figures belong to the run's own places (the status bar, the Jobs page).
- Tick "done" only when the run can tell; a step that cannot say which chat an item is in never ticks one.
- A part never says more than its whole: a chat's figure counts the same thing as the run's, by the same rule and
  unit, so the run's is at least each chat's. A test compares a chat's figure with its share of the run's.

## 7. Telegram and the sites do not behave as documented

These are learned only on the real account (60-research/10-TELEGRAM-API):
- a reused file id naming another file (6abd7f0);
- declared sizes that are wrong (243f5cc);
- `getLinkPreview` waiting 120 s for a site that never answers, or not answering at all;
- 404s for deleted posts.

- Telegram added a content type, `messageRichMessage`: kept stored it whole but the card said only "[RichMessage]",
  its text was not searchable and its links not found (D199, fca820b).

**Check:**
- Trust nothing Telegram declares about a file until it is checked against what arrived.
- A card showing a bare `[TypeName]` is a content type kept does not know yet: draw it, give it words (search) and
  links in the same change, and note it in the research notes.
- Every request has a timeout, and the second timeout for the same thing settles it.
- Record each surprise in the research notes, checked facts apart from unverified ones.

## 7b. Two mechanisms doing one job

The message list kept the view still when an older page landed above it, and so did the browser's own scroll
anchoring: twice the shift, so scrolling up jumped back to the chosen day each time a page loaded (a2a8ed5). A
throttle meant for frequent updates (`Progress.doing`, at most every 2 s) silently dropped the one update that
mattered when a state was set once right after it was created: "0 so far" instead of the reason (4031211).
**Check:** before compensating for something, check whether the platform does it already (scroll anchoring, a
browser's own caching); a value set once goes through the unthrottled path.

## 8. Edits that break the file they change

Code passed through a bash heredoc arrived with real control characters (ebffed3, 5957b6f). The project's
CLAUDE.md now forbids it: write a Python script with the Write tool and run it with `python -I`, or use Edit.
It happened twice more on 2026-12-23, with a quoted `<<'EOF'` too: a script's `\u00a0` and `\n` arrived changed,
and its exact-match edits failed (they asserted, so nothing broke). The rule holds for any script that contains a
backslash, quoted heredoc or not.

## 9. Fixed in the repository, not on the machine

A fix is done when the installed kept runs it (memory: reinstall after each fix). Installing stops kept and its
running jobs: stop a run with `kept jobs stop N` first so it records its end, then rebuild, install and start
kept again.

## 10. One query per item, where the items have no bound

A page that asked the database once per item was fast with a few items and slow with the user's real numbers. All
chats ran 6,416 statements for 3,205 chats (two per chat, its avatar and its kind); the Errors page 2,870 for its
failures; each card asked twice for its own link (b924523, 2026-12-23).

Measured on the real archive (SQLite's trace callback over each page's data, read-only), the lesson was not "batch
everything":
- A statement costs about 20 to 60 microseconds in process: the main page's 152 avatar lookups took 10 ms in all.
  Preloading every chat's look instead, as All chats does, would read 3,205 records to draw 37 rows: slower.
- What costs is a statement whose own work grows: the status poll (every 2 s while a sync runs) counted every chat's
  messages outside its read stretches on each look, a tenth of a second; held until that chat's count or stretches
  change, it is free.
- A page of 100 cards is bounded: one query for the page is tidy, not urgent.

What was done (statements and time per request, on the real archive):

| Page | Before | After | How |
| --- | --- | --- | --- |
| All chats | 6,416, 0.6 to 0.8 s | 6, 0.34 s | every chat's look from the one query reading the chats; the main page's held counts instead of a recount |
| Errors | 2,870, 0.84 s | 6, 0.33 s | every message and mirror in one query (`json_each` of the pairs) |
| Main page | 345, 2.5 s | 305, 0.22 s | the coverage counts held per chat |
| Status poll | 117, 0.34 s | 80, 0.21 s | the same |
| A chat's page, the Timeline | 175 and 226 | 75 and 126 | the page's links in one query (`Reader.preload_items`) |

Still open: a search for a short word ("test") took 3.2 s, nearly all of it SQLite's full-text prefix lookup (19,000
of its own internal statements), not kept's queries.

The same holds for what a page is sent. The Compare page got a folder's whole comparison as one JSON file: 233 MB
for the home folder (1.1 million files, nearly all of a kind the page hides), a minute before anything showed
(2026-12-24). Now it is kept a row a file and the page asks for what it shows.

**Check:**
- A page listing what grows with the archive (chats, failures, files) reads it in a fixed number of queries.
- A page is sent what it shows, never the whole of something that grows: what is hidden is counted, not sent, and a
  list with no bound is cut (the biggest first) with the rest counted.
- Every request is on the bottom line (`getJSON`, `post`): a slow one shows its time and size there.
- Measure before batching: trace a page's statements on the real archive (`db.set_trace_callback`, read-only) and
  time them. Fix where N has no bound, or where one statement's own work grows (a count, a scan) and runs often.
- A cache keyed on what its answer depends on, never on time alone.
- `tests/test_speed.py` counts statements and bytes per page: run it before committing a change to a page, and
  write the baseline again after a change that makes something cheaper.

## 11. One thing, said two ways

The same thing looked different from place to place, and each place was right by itself:
- counts: "38,883 files to download" in the bar, "2.7k left" under the circles, "374,827 messages" on the Timeline
  (the user: "38,000 should be human readable 38k like everywhere", d0d8d86);
- the "syncing now" mark at the left of a chat's row and at the right of the main page's bar, with a separate "log"
  link that wrapped onto its own line (the user: "syncing now in the left and there in the right");
- the Files circle saying "4 left" (its sync's count of files) on one row and "286 KB left" (the bytes left) on the
  next; a row's "syncing now" on its lower line while its coverage stood beside its name (the user: "UI should be
  consistent everywhere and controls should not jump around depending on the state").

**Check:**
- A count where the eye scans goes through one helper: `units.short`/`units.brief` on the server, `numbers.js` in
  the page; the exact figure goes in its tip. Pages meant to give every number (/status, `kept status`) stay exact.
- A mark or link that appears on several pages has one place in each (first), one look (`a.syncing`), one target.
- A state takes a place, it does not make one: what a row says of its state (syncing, or its coverage) stands in
  the one place for it, whatever the state; a figure under a circle is in one unit, whichever part of the run
  gives it.
- Before adding a figure or a mark, grep the pages for where it is already drawn and match it.

## 12. Tested the module, not the suite

d0d8d86 was committed after its own modules' tests passed; the speed test, which it made fail (the status poll's
answer grew from 27k to 40k bytes), ran only with the next change. An archive migration passed its own test and
failed four upgrade tests, which build an old archive from today's schema ("table chat_usernames already exists",
5eac123).

**Check:**
- Before a commit, run the whole suite (`python -m unittest discover` from `tests/`, or `scripts\build.cmd`), not
  just the tests of the files touched.
- A migration is idempotent and tolerates what exists already: `CREATE TABLE IF NOT EXISTS`, a column added only
  when missing.

## 13. A destructive call trusted on its word

The Compare page's "Move to the Recycle Bin" called Windows with "allow undo" and "no confirmation, no error
dialogs". A file too big for the Recycle Bin was then deleted outright, and the call still reported success: about 80
files, 3.3 GB, gone from a Downloads folder, and kept dropped them from its cache and saved result, so not even the
list of them was left (2026-12-24; kept held every one of them, which is why they could be ticked).

**Check:**
- A call that removes or overwrites the user's files is made so that the platform's own warnings can show
  (`FOF_WANTNUKEWARNING`, never `FOF_NOCONFIRMATION`), and its success is not taken on its word alone.
- Before removing anything, write down what will go: each path, its size and hash, in the log.
- A record of what was removed is kept until the user has seen it, never dropped in the same step.

## 14. kept's own files among the user's

Comparing the home folder walked into kept's own data folder (`%LOCALAPPDATA%\kept`). The archive's media are kept's
copies, so all of them matched kept: 15,842 files, 145 GB, listed as "also in kept" and one "Tick everything also in
kept" away from the Recycle Bin, the archive deleting itself (2026-12-24, caught while the run was half done).

**Check:**
- A feature that walks, lists or removes the user's files leaves out kept's own folders (its data folder, wherever
  moved, and its folder in the profile): `compare.kept_folders()` / `is_kept_own()`.
- The refusal is made where the files are removed as well as where they are found, so a result saved before the
  fix cannot remove them either.
- Paths compared as Windows names them in full (`Path.resolve()`), never as typed: `C:\Users\SOMEON~1` (an 8.3
  name) and `C:\Users\Someone` are one folder.

## 15. A cache keyed on less than what made it

A cache that reuses a result must count everything that made it, or it hands back the old result as the new one.
Twice in one fix (D223, 2026-12-27): `build.py` gave the compilers a new setting through the environment and raised
`RECIPE`, but Ninja keeps an object while its source and flags stay the same, so the "rebuilt" llama.dll still had
the old names; and vcpkg in classic mode keeps an installed package whatever changed in its port, so the edited
OpenSSL port built nothing until the package was removed first.

**Check:**
- A new input to a build (an environment variable, a port edit, a tool's version): name each cache between it and
  the output (Ninja's objects, vcpkg's `installed` and binary cache, `build\stamps`, CI's cache key) and how that
  one learns of it. One that can't: clear it when the input changes (`Part.objects`, `vcpkg remove`).
- Check the output, not the build's word: the file's date, or the value the change should put in it.
