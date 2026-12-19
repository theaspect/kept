# Bug Patterns

The kinds of bugs kept has had, where they came from, and the check that catches each one. It is drawn from the
fixes of 2026-12-14 to 2026-12-17 (the commits named below). Read it before a refactor, a new wait or thread, or a
new progress bar. Add a pattern when a bug fits none of these.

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
- The opposite: a loop that never waits. The scheduler's `continue` while background work was off jumped past the
  loop's `wait` at its bottom, and serve spun a whole core reopening the archive (2026-12-19).

**Check (D110):**
- Every wait has an end, and the pause between two looks is `waiting.jittered`.
- A polling loop waits on every path: no `continue` (nor early `return` into the loop) before its wait; the body in
  a method of its own, the wait in the loop.
- A holder that has nothing to do gives the lock up when someone waits.
- Every path into a shared native resource (TDLib's `td_receive`) goes through one guard; grep for direct calls.

## 3. An exception of the wrong class escapes its handler

A local `TimeoutError` passed every `except TdError`, so one silent link preview ended a whole sync (14a27f3). The
test's fake TDLib raised `TdError(500, "Request timeout exceeded")`, which is Telegram's server timeout, not what
our client raised. The fake encoded the assumption the code got wrong.

**Check:**
- A client raises one family of errors for "the request failed" (`TdError`, now with `TdTimeout`).
- A fake raises what the real client raises: build it from the client's code, not from the API's docs.
- One item failing (a link, a file) must not end the run. Check the blast radius of each `raise`.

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

## 6. A number that says the wrong thing

The user reads the bars and counts; a wrong one costs trust even when the work is right.
- A caught-up step stood at 100% while 6,361 pictures waited (35c1408).
- History of unknown length said 99% for 8,669 of 12,819 messages (226c7b6).
- A declared file size was used instead of the real one (ad676d2).
- A bar counted this run alone, not the whole chat (e8c2d53, 3f8b1f3).
- Red was shown for what could no longer be fixed (ad676d2).

**Check:**
- Every bar says what its whole is.
- A step at 100% that may get more is not the main bar.
- An unknown total shows a count, never a made-up share.

## 7. Telegram and the sites do not behave as documented

These are learned only on the real account (60-research/10-TELEGRAM-API):
- a reused file id naming another file (6abd7f0);
- declared sizes that are wrong (243f5cc);
- `getLinkPreview` waiting 120 s for a site that never answers, or not answering at all;
- 404s for deleted posts.

**Check:**
- Trust nothing Telegram declares about a file until it is checked against what arrived.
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

## 9. Fixed in the repository, not on the machine

A fix is done when the installed kept runs it (memory: reinstall after each fix). Installing stops kept and its
running jobs: stop a run with `kept jobs stop N` first so it records its end, then rebuild, install and start
kept again.
