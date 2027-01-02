# To decide later

Decisions deliberately postponed. Each has what is known so far; pick it up when it starts to matter.

## X posts' pages joined by their id (2026-12-30, found moving link captures onto pages, D252)

An X post is a page (45-TRANSLATION 5c), but under two keys: its thread and mirror previews by `x.com/<name>/status/<id>`
(the link as written, a thread's posts by their author), FxEmbed's record of a liked post by `x.com/i/web/status/<id>`
(5c.9). One key per post (`x.com/i/status/<id>`, the name dropped: a post keeps its id when its author renames) would
put every answer about a post on one page: an upgrade re-keying the pages of schemas 53, 55 and 59, and
`captures.page_of` (or a `page-of-link` of the X module, as Tube's for YouTube) mapping every X address to it.

## Disk limits beyond the floor (2026-12-30, Q294: "later you can implement remaining 3, record 2-4 for now in proposals")

The floor of free space is built (D247). Three limits proposed with it, postponed:

- **The biggest file:** skip any single file above N GB (Telegram, X), listed as "too big" with a button to get one
  anyway. A chat's own files setting caps sizes already (`chat_settings.file_cap`, the Doctor counts within it): a
  global cap would be its default, the chat's own above it.
- **The longest video:** Tube skips videos longer than N hours (a three-hour stream is about 3 GB at 720p), listed
  with a button to get one anyway; yt-dlp's `--match-filters "duration < N"` says it before downloading.
- **A total per source:** a cap on what each source may take in all (Tube at most 200 GB, say), its downloads
  stopping once reached and the circle held (D248) with why.

## Levels on other disks: the files on a NAS, kept working without it (2027-01-01)

**The stored files first, built (D256, D257, Q306-Q309):** a setting naming the folder, a background step moving them
one checked file at a time, a health check job, the guide; while the folder is away the steps needing its files are
held, the Doctor skips it, new downloads land on this PC and move later, and a card or an Instant View says of such a
file "on \\NAS\kept, not reachable now" with no Download (2027-01-02). The rest below (other levels than the stored
files) stays a sketch.

The user: "what if we move big downloadable file into nas and system should be able to work even if the some of
database files isn't available. so i will keep only crucial on my laptop and move files onto nas, or even database.
It's a big work how to make it failsafe/failover. if not available at the moment, just skip or pause. it's a good
fit into requirement/limitation framework. after i'm back into my hom network it should gradually pickup and
continue work". A design to settle before building (D254's levels make it possible):

1. **Each level's folder is a setting** (Settings > Data and models), the data folder's by default; `crucial` stays
   on this PC, and so does `downloadable` (the user: "models should be local not on nas": a model is read whole each
   time a step starts, often onto the graphics card).
2. **Files and databases differ.** The stored files (`media/files`: 310 GB) are written once and never changed, named
   by their hash: they fit a NAS, read and written over SMB. A SQLite database must not be written on a share: WAL
   needs shared memory on one machine and SMB's locks are not trusted (SQLite's own advice), so a database there
   risks corruption. The databases (media.sqlite 7 GB with the small files inside, projections 0.5 GB, derived
   3.8 GB) stay on this PC, their copy on the NAS made by `kept backup` (5b.4); a level holding a database moves
   only as a whole, read-only while away, if at all.
3. **Away is a condition, not a failure** (D239's conditions, the held state D245): a level's folder is looked at
   cheaply (a stat in a thread with a timeout, as an unreachable share can hang it for 20 s and more; the answer kept
   a minute). While it is away:
   - the steps needing it are held, said as such ("the files are on \\nas\kept, not reachable now"), the circle
     amber; nothing is marked failed, missing or gone;
   - the Doctor's "stored files missing from disk" skips an away folder: it never queues 300 GB to download again;
   - new downloads land in a folder on this PC within the free-space floor (D247) and move to the NAS once it is back;
   - a card shows what is on this PC (the text, small files and thumbnails inside media.sqlite) and says of a big file
     "on the NAS, not reachable now".
4. **Back home:** the held steps go on, the files that landed here move over at an unhurried pace, below normal
   priority; nothing in a burst.
5. **Never:** removing, "repairing" or downloading again anything because a folder is away; a timeout is not an
   absence.

Ties: the offline switch (below), the free-space floor and its other limits (above), the backup levels (5b.4), the
network-path check offered on 2026-12-30 ("is it possible to run from network samba mount?"), and Q258's "later
kept will migrate on nas". To ask before building: which levels go to the NAS beyond the stored files; whether
videos play straight off the NAS at home; how much may land on this PC while away.

**Testing it** (the user, 2027-01-01: "надо подумать как ты будешь тестировать если мы переедем полностью на нас а
модели будут крутиться на внешнем инстансе"):
- **The suite stays off both.** Tests make their data folder in a temporary folder with made-up content, as now; an
  away folder is a temporary folder renamed or removed mid-test, and `otherdisk.reachable` answers from a fake, so
  "held, never failed" and "back home, goes on" are tested on every run and in CI, which has neither a NAS nor a
  graphics card.
- **Models behind a URL:** kept's steps already talk to llama-server and whisper over HTTP with a key and a port
  (steps/llama.py); an external instance is that URL set in Settings. The tests run a fake server speaking the same
  API (as the vectors' tests run a fake model), including one that is slow, refuses and drops mid-answer. A Test
  button beside the setting (as the other disk's guide, D257) sends a made-up sentence and checks the answer: never a
  message of the archive, as the outside-service rule says.
- **Real-data checks:** an upgrade or a profile runs on a copy, as now: the databases copied by SQLite's backup into
  a folder on this PC (1.5 + 7.4 + 0.5 + 2.2 GB: a few minutes over the home network), never the stored files, which
  no upgrade reads. A page checked in the debug Edge reads the installed kept as it stands, the NAS and the model
  instance included.
- **A made-up archive at the real one's size** (tests/made_up_archive.py grown: 100,000 messages, 30,000 files of
  made-up bytes) for timing pages without copying the user's data at all.

## The lean core: what is left (2026-12-20; items 1 to 13 done: D145, D148)

A structure analysis (at `a0a9650`) measured the code against 90-MODULES: 12 dependencies it forbids and one
import cycle across 12 packages. Items 1 to 12 are done, one commit each (D145): the cycle at import time is gone (a
module-level import scan finds none), and the core no longer imports OCR, Whisper or the embedding model. Item 13 is
done too (D148): each module's commands go by its own name (`kept ocr read`, `kept whisper transcribe`, `kept compare
folder`, `kept people`); several modules sharing one name the user evaluates later.

**To do, for an agent to pick up (the user, 2026-12-20: "write a todo for 14-19 ... so an agent could work on
it").** Each item the recommended way, one commit each with a decision, the tests passing; an alternative stays
named where there was one. In this order: 14 first (the registry the others build on), 17 last (the largest). Each
ends with the check that says it is done.

- [x] **14. Only installed modules register** (D152). A module left out of installed.py still registers when imported
  (module-level `registry.register`).
  - `registry.modules()` keeps only the manifests registered from the packages installed.py names.
  - A test (like `REACHING_INTO_TELEGRAM`) keeps the step modules' imports out of the core.
  - Done when: importing a module not in installed.py adds nothing to `registry.modules()`, and the test fails on a
    core file importing a step module.
- [x] **15. Each module declares its models** (D154). The model catalog names every module's models today (steps/models.py
  `MODELS`, `needed()`; the Faces model too).
  - A `models` part in the manifest: the module's models, and which settings need them.
  - models.py keeps the download machinery (resume, SHA-256, a file inside a zip) and gathers the entries from the
    registry.
  - Done when: models.py names no module's model, and `needed()` gives the same list as before for the same settings.
- [x] **16. The manifest's shapes beside the registry** (D155). They live in the frames today (`cli.tree.Action`,
  `runs.jobs.Job`/`Param`, `cli.options`).
  - A shapes module beside the registry (`core/shapes.py`), so a module depends on the registry and its shapes
    alone; the card's share went to the core already (item 10: core/render.py, core/message_data.py).
  - The old names re-exported from cli and runs while callers move, then dropped.
  - Done when: no module under steps imports `cli.tree`, `cli.options` or `runs.jobs` for a shape.
- [x] **18. The Doctor asks each module what cannot run** (D156). Item 5 left "on in Settings, but cannot run here" reading
  the settings by step name, in runs/doctor.py.
  - A module's own finding hook in the manifest (`doctor`: (settings) -> what cannot run and why).
  - Not its `health` check: OCR's health covers Windows OCR alone, not "no engine of the list runs".
  - Done when: runs/doctor.py names no step.
- [x] **19. The store and the vault give their formats** (D157: the upgrade gathers them). The core reads the store's and the vault's formats
  (core/build.py) and the key agent's client (core/install.py).
  - The store and the vault give their `formats` as modules do.
  - install asks the agent through a small core function.
  - Done when: core/build.py and core/install.py import none of the store's, the vault's or the agent's modules.
- [x] **17a. The settings' catalog and layering into the core** (D158: core/catalog.py; runs/mend.py imports
  nothing from the viewer).
- [x] **17b. What the command line still takes from the viewer** (D162: store/reader.py, store/status.py,
  store/smart.py, kept/guide.py; core/progress.live_states, core/log.problems; the layers in DEVELOPMENT.md).

## An offline switch (2026-12-20, the user: "i want another toggle for offline. not sure if it's low-power offline. do we even have a jobs that could be run offline in low power?", then "consider it, don't implement"; on the plan below: "Offline with Full power would process everything already downloaded without contacting Telegram or any other site. looks good", and "after several failures it makes sense to switch to offline mode")

**Today's levels are about power, not the network.** Off pauses everything; Low power lets reading Telegram and
downloading go on while the heavy local steps wait (text in pictures, transcripts, the search index by meaning,
faces: `power="high"`); Full power runs everything. Low power is in effect "online, light".

**What could run offline at low power: very little.** The doctor's quick fixes (search entries, fingerprints from
the previews, facts for tags and duplicates), checking the stored files (`verify-files`: hashing, heavy on the disk),
media's rebalance and the models' check. Everything substantial done offline is high power. So "offline at low
power" would mostly sit still; offline matters together with Full power.

**So two switches, not a fourth level:** the power (Off, Low, Full, as now) and the network (online, offline). An
"Offline" tick beside the levels (the ☰ menu, the tray, `kept background offline on|off` for D153): no request leaves
this PC.
- Offline, Full power: text in pictures, transcripts, the search index by meaning, faces, the quick fixes. The
  machine works on what it has; Telegram is not asked (a metered network, travel, or resting the account).
- Offline, Low power: the quick fixes and fingerprints only.
- Online, Low power: today's Low power.

**What it would take:**
- Each job and step says whether it reaches out (beside `power`): Telegram's (`holds` "source:telegram"), X's
  (FxEmbed, X's file servers), the mirrors' checks, the update check, the models' downloads. The queue holds those
  while offline as it holds high-power jobs at Low power (`jobs.held`); the mend skips Telegram's part (it already
  does while the secret store is locked); X's steps wait.
- A backstop in `core/web.get` and the Telegram session's opening: refused while offline, saying so.
- The status line and the menu say "offline".
- **Offline by itself after several failures (the user's addition):** when requests keep failing for want of a
  network (several in a row, across sites: Telegram not reachable, `core/web.get` timing out or refused, not one
  site's error), kept goes offline on its own, says so ("offline: the network failed 5 times in a row since
  14:02"), and keeps working on what it has instead of retrying into the wall. It tries the network now and then
  (a light check, every few minutes) and goes back online when it answers; the user's own Offline stays until the
  user turns it off. To decide: how many failures and in what time, and which errors count (a site's 404 or a
  Telegram FLOOD_WAIT does not: the network works).

**Made generic: conditions (proposed, 2026-12-20; the user: "let's think how to make it generic. i feel could be
route provides global setting changes and module could consume it and modify. namely telegram. if many network
errors -> turn offline"; Q178 to Q180 open).** One core notion, a *condition*: a state of this PC that work depends
on, set by the user or by kept itself. Offline is the first; the power level, the secret store's lock (the ad hoc
"Telegram waits while locked") and later the battery or a nearly full disk fit the same shape.
- **Reports, from anyone:** `conditions.report("network", ok, source, detail)`. `core/web.get` reports every outside
  request on its own (so every module using it counts, with nothing to write); Telegram's session reports TDLib's
  `updateConnectionState` (`connectionStateWaitingForNetwork` is TDLib itself saying this PC has no network). Jobs
  run in processes of their own, so a report is a row in the archive (`condition_reports`), read by serve.
- **Rules, in one place:** a condition declares what turns it on by itself: network: offline after N failed requests
  in a row, from two sources or more, with no success between (or TDLib waiting for network for a minute); a 404, a
  site's refusal or FLOOD_WAIT is not a failure (the network answered). A watcher thread in serve (as the scheduler)
  applies the rules and records each change with its reason ("offline: 6 requests failed since 14:02, Telegram and
  x.com").
- **Two layers:** the user's choice (a setting, `background.offline`, as `background.power`) and kept's own (the
  condition's state, apart from the settings: the Settings page's changes stay the user's). In force: offline if
  either says so. Kept lifts only what kept set: a light probe every few minutes (each source declares its own:
  TDLib's state, an HTTPS request to a site it uses), online again when it answers.
- **Consumers, declared:** a job or step says what it needs (`needs=("network",)`, beside `power`); `jobs.held`
  becomes "a condition this job needs is not met", the power level one case of it. A module can also act on a
  change (`on_change("network", fn)`): Telegram's sync stops after its batch and closes the session. Running jobs see
  it at their checkpoints, as they see a stop request.
- **Shown:** the status line and the ☰ menu ("offline since 14:02: the network failed; trying again every 5 min"),
  `kept background show`, and the log.
- **Permanent or situational (Q180, the user: "The power level is a good thing: confugurable, turn heavy load
  offline if laptop is on battery. the setting could be permanent or situatonal. like connected to the power source
  and disconnected from wifi", "which could restord back on connecton"):** the power level moves onto conditions
  too. Each of the user's choices is either permanent (Off, Low, Full, Offline, as set) or a rule on this PC's
  state, kept in Settings: *on battery: Low power* (the heavy steps wait; Windows says it,
  `GetSystemPowerStatus`), *plugged in, no network: offline at Full power* (work on what is here), and back as it
  was when the situation ends (the charger plugged in, the network answering). Conditions this PC reports:
  `power_source` (mains, battery), `network` (Windows' own connectivity, then kept's failures as above). A rule
  never overrides a permanent choice made after it; the menu says which one is in force and why ("Low power: on
  battery").
- **Both ways, one channel (Q178, the user: "module could signal state change for network failure and back if
  wifi turned off direction to module"):** a module may signal a change itself (Telegram: the network failed;
  later: it is back), beside the core's own rule over the reports; and this PC's events (Wi-Fi off or on, the
  charger, the lid) are passed to the modules, each acting on what concerns it. Kept's own state stays apart from
  the settings (Q179: "a ok").
- **The secret store's lock as a condition (Q180: "lock on lid close. but don't lock on scre lock so it could
  work through the night"):** the store locks when the laptop's lid closes (Windows' lid switch notification),
  never when the screen locks: a night's work goes on behind a locked screen.

**To decide when picked up:** whether going offline stops a running sync at once (as Off does) or after its batch;
whether the models' local engines (llama.cpp, Whisper) count as offline (they do: they never reach out); off by
default.

## The same zip here and on CI (2026-12-21, found at 1.1.0's release)

One commit builds to the same bytes anywhere (D124), proven between two clones on this PC. 1.1.0's zip from CI
(SHA-256 950a6cfc...) differs from the one built here from the same commit a7b40cf (320efd75...): CI's machine has
Visual Studio 2026 with the 14.44 toolset, this PC 2022. Compare the two zips file by file (the native DLLs, the
launchers, kept.zip) to find what differs, then make it the same or say in 70-RELEASES what is and is not
reproducible across machines.

## Links to Telegram posts in X posts, expanded as in Telegram's chats (2026-12-21)

The user: "i see a lnk but link doesn't expanded" (an X post of theirs linking t.me/example/1111, a lampwick post in the
archive). A link to a Telegram post is expanded (`getMessageLinkInfo`, kind `message_link`, D-links step 4) for
Telegram's messages only: 1,514 so far; of the X posts, 140 link a Telegram post and none was asked about. Every
source is processed alike (the user's rule): the background run asks Telegram about the post links in X posts too,
and the card shows the post (and links the archive's own copy when the chat is archived).

## Search inside a chat (2026-12-21, the user: "кстати не нашел поиск в чате")

The search language has it (`in:"Saved Messages"`), but a chat's page offers no way in. A search box in the chat's
header (or ☰ beside its title) that searches that chat only: the search page with `in:"<chat>"` filled in, or
results shown in the chat's own list with each hit's place (Telegram's arrows up and down). To decide: which of the
two.

## Copies joined in search results (2026-12-21, the user: "two messages one is forwarded make sense to join somhow"; done 2026-12-30: D253)

A search by meaning showed the same post twice, one under the other: forwarded into a channel and kept in Saved
Messages, the same text, picture and link preview. The Timeline already folds copies (duplicates' groups, D113,
D165); search should too: results that are copies of each other (the same `dup_keys`, or the same forward origin)
shown as one card with "also in: Saved Messages, Made-up channel" and the others a click away, ranked by the best of them.
To decide: whether a filter (`in:chat`) that matches only one copy still shows the group.

## Search by picture (2026-12-21, the user: "search by image. i paste image and it searche for similar and semantically similar images")

Paste (or drop) a picture into the search box: results are pictures like it, in two ways.
- **The same picture, resized or recompressed:** its fingerprint (D032's difference hash, already kept for every
  picture: `picture_fingerprints`) against all of them: near copies first. Needs nothing new.
- **Pictures about the same thing:** the pasted picture described by the vision model (as text in pictures does
  now: its description), that description searched by meaning against what is indexed (the descriptions of the
  archive's pictures are indexed already). Needs nothing new either, but it is slow (the vision model for one
  picture: seconds) and only as good as the descriptions.
- **Later, better:** an image embedding model (a picture and a text in one space: CLIP, SigLIP, or a multimodal
  Qwen3 embedding) would find similar pictures directly and let text find pictures without descriptions. A new
  model: its own trust analysis and download (Settings, Data and models).
To decide: the first version's scope (the fingerprint alone, or with the description), and where the pasted picture
goes (kept nowhere: read in memory, not stored).

## What the speed tests found (2026-12-20, D170, tests/test_speed.py)

On the made-up archive (40,000 messages; the costs as tests/speed_baseline.json has them):
- **Search for a word runs a statement per match:** 43,012 statements, 0.9 s, on 40,000 messages; batched, it
  would be a few dozen.
- **A Timeline page:** about 1,100 statements (item ids, avatars, names one by one); and Saved Messages' page 1.4
  MB, 2,536 statements, as the real one below.

## What the benchmark found to improve next (2026-12-20, D167, scripts/benchmark.py)

Measured on the real archive (316,967 messages), after D165 to D167:
- **A chat page's tag sidebar is most of the page:** Saved Messages' page is 1.7 MB and takes 1.2 s every time; its
  Source section lists 2,435 forward sources (1,345 of them with one message), each with its picture inline (1.3 MB),
  and Hashtags 426 more (178 KB). Show each section's most frequent (30, say) with a filter box or "all N" fetched
  when asked; the pictures by reference, not inline.
- **Tag counts and each message's tags, made:** 0.6 to 1.4 s a big chat, every time the chat changes: eighteen
  filters each scanning the chat's facts (`tags.members`); one pass, or counts kept up to date as facts are written.
- **The duplicates scan:** 0.4 to 1 s a big chat, made again on any change (D113 made it incremental for facts; the
  rest still reads the whole chat).
- **All chats:** 0.4 to 0.7 s, every visit.
- **A Timeline page:** 0.3 to 0.6 s, of it some 500 small lookups (item ids, avatars, names) a page: batched per page.
- **Search for a word:** 0.8 s, of it the search by meaning 0.5 s (300,000 vectors read through the map).

## A cache of whole pages (2026-12-20, after D166; the user: "write a future possible improvement")

Keep a list page's finished answer (a chat's page at its cursor, a Timeline page, a search page) in memory and serve
it again while nothing it shows has changed. *Where things stand (D166, the real archive):* a chat's page 0.12-0.15
s, a Timeline page 0.3-0.4 s, a search 0.8 s. What is left is building the cards in Python (`cards`, `message_part`:
about 0.2 s of a Timeline page) and some 500 small lookups (item ids, avatars, names). A page cache would skip both
when a page is asked again.

**When to pick it up:** pages still feel slow, or one measures over the budget of 30-TODO's "blazingly fast" (a page
in under 100 ms). Measure first: the time split (SQL against Python), and how often a page is asked again unchanged
in normal use (scrolling back, the rail, a second tab). With few repeats it buys little.

**The hard part is knowing when a page changed.** A card draws far more than `chat_stamp` (D161) watches:
- its versions and events (edits, deletions), its files (stored, pending, failed, recovered), its link captures,
  its numbers (views, reactions), the forward origins checked;
- the user's own: tags, blocks, separations, folded and hidden parts, copies kept apart, the chat's settings,
  the places' rules (D165);
- the modules' tables: text read in pictures, transcripts (each module's own, `tables` in its manifest);
- what is not per chat: people's names and pictures, chats' titles and pictures, the settings, the code (CODE_STAMP);
- other chats: the Timeline shows many, and a card names a forward's original or a reply in another chat.

A missed source shows stale cards silently (a tag added and not shown, a downloaded file still missing): the worst
kind of bug here.

**A design:**
- One change counter per chat (`chat_changes`: chat_id, n), bumped by triggers on every table that feeds a card,
  and one global counter for what is not per chat. The modules' tables get their triggers from the registry (their
  manifests list their tables), or a module publishes a "changed" service.
- A page's key: the endpoint and its parameters, the code's and the settings' stamps, the global counter, and the
  counter of each chat the page shows (or draws from). One indexed read per chat.
- The same counter could replace `chat_stamp`'s seven aggregates and `remembered`'s stamp (the Timeline's first
  visit, D161).
- In memory, least recently used out first, sized in MB: a setting beside D166's (`viewer.page_cache_mb`, 0: off).
  A page is 50 to 100 KB.
- A chat syncing now changes every second: no caching for it, or the noise rule `remembered` has
  (NOISE_HOLD_SECONDS).
- The live parts stay outside, as today: the status bar, progress, the cards' download tints (`/downloads.json`).
- Safety: a test per table that feeds a card (change a row, the chat's counter moves); a bypass for a reload
  (Shift+reload, a header), and a setting to turn it off when something looks wrong.

**Alternatives, cheaper or finer:**
- Make the cards cheaper: batch the small lookups per page (item ids, avatars, names: hundreds of queries on a
  Timeline page). No staleness risk.
- Cache each card (a message's view model) keyed by its own change counter. Finer grained, more hits while a chat
  syncs; the same counters needed, per message.

## Mail: import a mailbox (2026-12-20, the user; postponed: "inbox you can postpone for later")

"As a todo we could take mailbox import from Google", "or other mailboxes". To decide when picked up: Google
Takeout's Gmail export (one `.mbox` file, standard library `mailbox`) as the first source, read like an X export
(an import page, a dry run, then a job); other mailboxes over IMAP (`imaplib`; the password or an app password in
the secret store, `mail/<account>/password`, already a kind there); threads as chats or one chat per mailbox;
attachments into the media store; labels as tags; what an incremental fetch keeps per folder (UIDVALIDITY, the
highest UID).

## The key across an install (2026-12-19, Q162: "let's postpone it for now")

Every install restarts serve, and the key agent (a child of serve, D072) ends with it: the store is locked until
the user unlocks it again (the tray, the 🔒 button or the menu: D142). The option: the agent hands the key to the
new serve, outliving the old one up to two minutes while it starts (the program folder's Python replaced under a
running agent is to be checked); a reboot or "Stop serve" still locks. Against it: the user's own rule that the
agent runs only while serve does ("agent should be subprocess of serve, I don't want it run constantly", Q76).

## What is not a component yet (2026-12-19; mostly done: D143)

The user: "identify all places that weren't yet migrated", then "implement it". Done (D143): a card's own tags,
"open it right here", the cards' tints, the videos' sizing, the status line and its poll, the top bar's menu, a
chat's head, tag sidebar and date rail, the Timeline's head and rail, All chats, a run's log, block editing.

Left drawn on the server, as plain pages no script writes into (bug pattern 5c does not apply):
- a message's **history** (`/message/<id>`: its versions as `<kept-message>` cards, its numbers over time, its
  events);
- an **Instant View** (`/iv/<id>`: the article from Telegram's page blocks, `instant_view.py`; a renderer of its
  own to port, for no change on screen);
- the **top bar's** search box (a form; its tips are `<kept-search-tips>`).
chat.js keeps the page-wide helpers: the picture viewer, tab switching, spoilers, a link inside a link, videos
pausing out of view, an Instant View's videos sized, the sticky offsets.

## People: what is left (2026-12-20; the first part done: D144)

Done: faces found and grouped on the processor, the People page (name, merge, hide, "Not them", Move to), the
user's word backed up (D144). Left, to decide when picked up:
- **Video frames:** faces in videos (OCR's frame grabber gives the frames).
- **`person:` in the search**, and a person's pictures across every chat and source as a chat of its own, like the
  Timeline.
- **From a message to the faces like it** (the user, 2027-01-01: "на будущее если в сообщении есть лицо я хочу
  ссылку чтобы можно было найти похожие лица"): a picture on a card with faces found in it gets a link per face
  (its small crop, or a mark on the picture), opening the faces most like it by their fingerprints, across every
  group, the closest first, the face's own person named when it has one; from there, Move to or name as on the
  People page.
- **People seen once** are counted, not listed: a page of them, to name or put with someone.
- **Suggestions:** "is this Someone?" for groups close to a named person (the average fingerprints' likeness).
- **Each group's centroid** still counts a face taken out of it; a regrouping (a change of the setting) clears that.
- **A new detector version** finds the faces again and numbers them anew: the user's placed faces would then need
  matching by box, not by place.

## Messages in a chat in the user's own order (2026-12-18, the user)

"For future we could add manual reorder to chat messages too, but we should think how to anchor it." The main
page's chats are ordered by dragging now (D130); a chat's messages follow time (and a block's members its own
order, D023). To decide: what a moved message is anchored to, so the order survives what comes later: new
messages arriving below, older history read above it, an edit, a deletion in Telegram, a block joined or cut,
the day separators and the date rail (whose day does a moved message show under?), and the Timeline (does a
chat's own order show there?). Candidates: anchored after a given message (moves with it; what if that one is
deleted), or a sort key of its own between its neighbours' (stable, but blind to new neighbours).

## Articles looked at again by the mend (2026-12-17, Q133)

D117 looks at an article again when the user asks. The user: "if Instant View has a concept of a version, the mend
could re-check periodically". It has one inside Telegram (the server's hash: an unchanged page costs one light
request), so the mend could look at each archived article again now and then (a month apart, say, a few an hour).
To decide: the pace, and whether every Instant View or only article sites.

## Limits: what is left after D118 (2026-12-17)

- [x] The Jobs page shows the record's holders and waiters (D164: Who holds what).
- The GPU leases could join the registry as a limit with a capacity in bytes (a card's memory) instead of a count,
  with their shortest-work-first order and their yielding; kept apart for now (D118).
- More limits sized by a setting as modules need them (`Limit(setting=...)`).

## Quieter runs of messages, and forwards in their original order (2026-12-16, the user, with screenshots)

- [x] **Fold what repeats in a run of cards** (D163: quiet.js; a card names its sender in groups and private chats): "very distractive: if the user is the same we could hide the title
  information but allow to see it on hover; same for a chat discussion, technically the same chat going on"; "even if
  users are different we could relax a bit"; "message numbers are even incremental". In a run (a block, or
  consecutive cards): the date shown once (then only the time when it changes), the number hidden when it is the
  previous one + 1, "Forwarded from X · date · deleted in Y (...)" once for a run from the same origin (its `key`,
  D100 slice 5), a sender's name once for consecutive messages by one person; everything folded stays in a tooltip
  on hover. Lighter headers between different people too (only what changes).
- **Forwards ordered by their originals, duplicates kept once:** "we could forward the same message multiple times;
  ideally we should keep those whose numbers are going ordered": originals 10 forwarded alone, then 9, 10, 11 forwarded
  together: the lone 10 is the copy to hide, the run 9-10-11 stays whole. More broadly "reorder forwarded messages so
  they group neatly and duplicates removed": forwards from one source grouped and ordered by the original's number,
  a duplicate folded into the run that holds it (today the copies grouping, D009/D023, keeps the first copy and does
  not reorder). To decide: whether reordering moves a forward away from its own date on the page (a block at the
  run's place, placeholders where the others stood, as manual blocks do).
  *The user, 2026-12-20 (Q174's 6):* "yes, I tend to move it to original date's time. in that case we can join
  together and hide duplicates more. investigate it". *Investigated the same day, on the real archive (316,967
  messages):*
  - 50,017 forwards (16%); 37,710 of them in Saved Messages (86% of it). Every forward carries its original's time
    (`forward_info.date`): 13,815 name the original post (a channel's), 20,137 a person, 15,950 a hidden account,
    115 a group.
  - How far they would move: 90% were forwarded the same day (median about 2.4 hours); 90th percentile a day; 1%
    692 days or more; the most, 7 years. Most move by hours; a few hundred move years back, into old history.
  - Out of order today: of 4,073 consecutive pairs from one origin within 10 minutes (one batch), 489 are not in
    the original's order: placed by the original's time, a batch reads in its own order.
  - Duplicates: one original forwarded more than once into one chat: 237 originals, 241 extra copies. Copies are
    joined chat-wide already, at their oldest copy (D028): the gain is copies landing side by side where the
    grouping's rules (a lone 10 beside the run 9-10-11) can see them, and on the Timeline a forward beside its
    original when that is archived too (967 forwards).
  - What it takes: a place per message (its own time, or its original's for a forward), stored and indexed (a
    schema change); the chat's pages, its rail and the address bar by place instead of by message id (the Timeline
    pages by time already); blocks anchored where they stand; the card of a moved forward saying when it was
    forwarded. Several commits.
  - Decided (Q175, Q176) and built (D165): a setting, on for every chat, a chat able to turn it off; no limit by
    default, a limit in days in Settings, Copies.
  - Left: the grouping's rules that the meeting copies now allow (a lone forward of 10 folded into the run 9-10-11
    beside it), and on the Timeline a forward joined with its archived original (967), each to look at on the page.

## The message lists blazingly fast (2026-12-16, the user: "optimize as much as possible, should be blazingly fast")

The chat page, the Timeline and search (one list, D099) with 100,000 messages and more, after the card's migration
(D100). Known today: a chat keeps at most 300 cards on the page and fetches pages of 50 by message id (indexed); the
Timeline and search keep every card loaded, so a long scroll there gets heavier; off-screen cards stay laid out;
pictures load lazily, videos only their first frame, a playing video pauses off screen. To do, measured on the
largest real chat before and after each step:
- **The server per page:** time `chat_list` and `timeline_list` on a big chat; the grouping (copies, joins, replies,
  `chat_grouping`) looks at the whole chat for every page: cache it per chat until the chat changes.
- **Trim the Timeline and search** like a chat (the Timeline's date cursors can fetch back what was dropped; search
  by its page number).
- **`content-visibility: auto`** on the cards (with `contain-intrinsic-size` from the card's last height): the browser
  skips laying out and painting cards far off screen; check that the view still holds still when pages load above.
- **Draw less per card:** a card's heavy parts (previews' tabs, version tabs, Instant View links) drawn when first
  scrolled near, not when the page loads.
- **The rail:** dragging over 100,000 messages (its ticks, the 20-message pages it loads).
- A budget to hold to: a page of 50 in under 100 ms on the server, scrolling at 60 frames a second.

*First step done (D113, 2026-12-17), measured on Saved Messages (28,600 messages, 12,303 pictures):* a chat's first
page 11.4 s cold -> 1.4 s, after a sync's new message 9 s -> 1.0 s, warm 385 -> 160 ms; the status poll 200-640 ms
-> 29 ms; the home page 350 -> 98 ms. Left for that second after a change: the duplicate scan (0.6 s) and the
eighteen tag filters (0.55 s, each a scan of the chat's facts rows) are made again for the whole chat when anything
in it changes; made incrementally (only the new messages), or the filters read in one pass, the page would hold the
budget during a sync too.

*Second step (2026-12-17):* the duplicate scan re-reads only messages whose facts changed (1.2 s -> 0.4 s on 43,570
messages); the tag filters read a narrow index of the facts (0.65 s -> 0.3 s; one pass for all filters was tried and
was slower: SQLite filters faster than Python reads every row); the Timeline keeps at most 300 cards, dropping and
reloading whole pages. Left: ~~search keeps every result it loaded~~ (not needed, 2026-12-20: search finds at most 200
results, SEARCH_LIMIT, under a chat's 300 cards); `content-visibility: auto` on the cards is deferred: the list keeps the view still by measuring the
page's height, and cards sized by an estimate until drawn would shift it as they come near; drawing a card's heavy
parts only when near (2026-12-20, Q174: not done blind; it needs the browser's own timings on the largest chat,
before and after, and the editor's browser belongs to another project in this session).

## Idea: notebooks made of messages from different chats (2026-12-16, the user)

"Create channels or notebooks from messages from different channels." A notebook of the user's own: messages
picked from any archived chats (a thread of research, a topic followed across channels), in an order the user sets,
shown like a chat (the same message list and cards, D099, D100), each card naming its chat and linking back to it.
Nothing is sent to Telegram: a notebook lives in the archive (a table of its entries; the cards stay where they
are). To decide: whether a notebook can also hold notes of the user's own between messages; adding from a card (a
"+ notebook" beside "+ tag"), from search results, or by dragging; whether one can be shared with AI assistants like
a chat (D059); export (Markdown, HTML).

## Idea: proposed groups from meaning (2026-12-16, the user)

"Run a semantic analysis and propose message groups using the logic from above." kept already has each message's
meaning (the search index's embeddings, D053) and joins messages into blocks and copies (D009, D023, Q26). The idea:
cluster messages by meaning, across chats and time, and offer each cluster as a proposed notebook (above), named from
what its messages share, for the user to accept, edit or dismiss; never made without a click. To decide: how
clusters are found (nearest neighbours above a threshold, or a clustering over a chat or a period), naming them
(a local model, as the vision model reads pictures), how many to propose and how often (a step after the search
index, like the others), and whether proposals also suggest joins inside one chat (near-copies of a post, D096).

## Avatars cut a bit in a narrow column (2026-12-16; "postpone it after migration")

The user's screenshot: a column of small round avatars (two placeholder silhouettes, three photos), each clipped at
its edge. Most likely the tag sidebar folded to its icons (the "Source" section's chats and people). Look at it once
the card's markup has moved to `<kept-message>` (D100).

## Keep only the best copy of a video (2026-12-16, Q109; "minor for now")

The same clip is kept as several files when Telegram's copies differ in bytes: the exact-copy rule (one file per
SHA-256) cannot merge them. Counted on the real archive (2026-12-16): 169 clips, 184 extra copies, 1.15 GB; most
inside one message (a post's own video and the same clip in its link preview, mirror or translation tab), some
across messages (reposts). The Doctor reports it already (D096). To do: a section listing them side by side
(resolution, size, length), "keep the best" per clip (the highest resolution; the other file deleted, both messages
then show the kept one, the removal recorded and said on the card), never without the user's click; and, cheaper,
not downloading a preview's copy that matches the post's own video. The match is by look and length: a pair should
be shown before anything is removed.

## A template engine for the pages (2026-12-16, Q108)

After the server-drawn pages become components over JSON (D095), look again at what HTML is still made in Python and
whether a template engine would help there. The candidate is Jinja2 (with MarkupSafe): a dependency, so a trust
analysis and the user's yes first, and an exception to "the Python side stays on the standard library". The standard
library has only `string.Template` (no loops, no conditions).

## Web pages through a headless browser (2026-12-16, Q93-Q96)

The user: "probably we need some kind of headless chrome", "or any browser profile in anonymous mode"; postponed
while Telegram's previews serve (D084), "but document". What was weighed:
- **For:** pages Telegram has no preview for (sites that do not answer it, like Instagram, which times out twice),
  and the page itself rather than its card: the whole text, what a paywall shows a stranger.
- **The browser:** Edge on Windows, already installed (`msedge --headless=new` with a temporary `--user-data-dir`:
  no cookies, history or sign-ins, deleted after; `--proxy-server` from the proxy settings); nothing to download.
  The Docker image would need Chromium from Debian: a new dependency, trust analysis first.
- **What to keep of a page (Q94 options):** its readable text (into word search and search by meaning), a full-page
  screenshot, a single-file copy (MHTML) that opens offline, a PDF.
- **Which links (Q95 options):** every link; only those Telegram could not preview; or a per-chat "Web pages"
  setting, off by default, that means the latter.
- **How it would run:** a stage of the pipeline (D061), one page at a time, seconds apart per site, through the
  proxy; each visit shows the site this PC's address.

## Chat modes: mirror and archive (2026-12-14)

The user: "several modes for chats: 1. mirror: just store, record updates etc., don't delete (e.g. my personal
channel). 2. archive: store locally, delete from Telegram." These rename the per-chat policies in REQUIREMENTS:
- **mirror** (was `archive`): sync everything, record new versions, states and deletions; never delete anything in
  Telegram.
- **archive** (was `clean`): sync everything, then delete from Telegram after verification and the 👀 review
  (REQUIREMENTS §Per-chat policy, §Review by date range).
- Unselected chats: `ignore`. Where the mode lives: in the overlay, set by command, and/or a config file (with the
  standing-selection question, Q15).

## A build action that publishes binaries (2026-12-14)

The user: "later we will add a build action to publish binary". A CI workflow (GitHub Actions on a Windows runner)
that builds `tdjson.dll` (pinned TDLib and vcpkg, as `scripts/build-tdlib.cmd`) and `hello_key.dll`, runs the tests
and attaches the DLLs to a release with their SHA-256. To settle then: the runner image and the actions used (each a
dependency: trust analysis, pinned by commit), signing the DLLs, and whether a release bundles Python code too.

**One binary for the server and the CLI (analysed 2026-12-14, not started).** The code already has one entry point
(`kept <command>`, `view` is the server), so this is packaging, not a split:
- **What goes in:** our stdlib-only Python, the Python runtime, and the native files from `build/bin`: `tdjson.dll`,
  `hello_key.dll`, `libcrypto-3-x64.dll`, `libssl-3-x64.dll`, `libz.dll`.
- **Code changes, small:** `config.ROOT` is the repository (`Path(__file__).parents[2]`), so `BIN_DIR`, `logs/`,
  `output/`, `tdlib-data/` and the settings file would point inside the package. A frozen build needs the DLLs
  from the bundle (`sys._MEIPASS` or next to the exe) and the data in a user folder (`%LOCALAPPDATA%\tg-sync`, or
  next to the exe for a portable copy) or a `--data` option. The viewer's CSS and JS are inline already.
- **Ways, each a dependency except the first (trust analysis first):**
  - Python's official *embeddable* zip plus our code as a zipapp and a small launcher: no third-party tool, but a
    folder, not one file.
  - **PyInstaller `--onefile`:** one exe of about 15 MB plus the DLLs (TDLib about 30 MB). It unpacks to a temp
    folder on every start (a second or two), and antivirus tools sometimes flag such exes.
  - **Nuitka:** compiles to C with the MSVC already installed; starts faster, harder to flag, slower builds.
- **Platform:** a binary is per OS and CPU, and Python does not cross-compile. Windows x64 is what exists now
  (MSVC, vcpkg). Linux x64 (Docker, a server) needs `libtdjson.so` built on Linux, and Windows Hello and the
  Credential Manager don't exist there: it waits for the passkey and vault file (D037). macOS (arm64) is the same
  with a Mac build and Keychain. For Docker the image is the package (a Python base image plus `libtdjson.so`):
  no single binary needed there.
- **Effort:** about a day for the Windows exe (paths, a build script, a test that the frozen exe starts and logs
  in); each further platform is mainly the TDLib build in CI (the action above).

## Rename to tg-keep (2026-12-14, analysed; later, the user's call)

The user: "tg-keep is great, analyze it" (Q37). No project of that name found on GitHub (a search on 2026-12-14
turned up only keep-alive bots and Telegram CLIs: tg-cli by WireCatLabs and by jackwener, both sync-to-SQLite
tools). Check PyPI and npm before deciding. The API terms are met: "tg", not "Telegram".
What a rename touches:
- **The key names: renamed too, with a fresh login (the user, 2026-12-14: "for names write a TODO so I will
  relogin"; "later").** The Windows Hello key `telegram-sync.vault.v1`, the challenge prefix it signs
  (`telegram-sync/vault/v1/` + salt) and the Credential Manager record `telegram-sync/vault/v1` derive the vault key
  and TDLib's database key: renamed, they open nothing, so the rename goes with a new login. Steps, in this order:
  1. `kept login --reset` with the old code (drops the session, the vault record and TDLib's
     database; the archive in `output/` is untouched); stop the viewer and any sync first.
  2. Delete the old Hello key `telegram-sync.vault.v1` (and `telegram-sync.selftest`) so nothing stale stays in
     the Windows key store; a small command for it, or a step in `login --reset`.
  3. Rename everything (the names below plus `tg-keep.vault.v1`, `tg-keep/vault/v1/`, `tg-keep/vault/v1`), run the
     tests, commit.
  4. `python -m tg_keep setup` (API keys into the new vault) and `python -m tg_keep login` (phone, code, 2FA);
     Settings → Devices then shows the new session, and the old one can be ended there.
  5. A sync re-reads nothing it has: the archive keys on chat and message ids, not on the session; downloads that
     were pending get new file ids from the new session.
- **Safe to change:** the package (`src/kept` to `tg_keep`, `python -m tg_keep`, every import and test),
  `pyproject.toml` `name`, the viewer's title and header, `logs/tg-sync.log`, the Credential Manager comment and
  user name, the setup window's title, the localStorage key (one browser setting resets), the README and specs.
- **Seen by Telegram:** `APP_VERSION = "tg-sync 0.1"` is the application version in Settings → Devices; changing it
  is harmless (the session stays).
- **The repository folder** (`telegram-sync`) and the GitHub repository name: a rename on GitHub redirects;
  the local folder is the user's choice. Commits keep their history.
- Effort: an hour, mostly a mechanical rename and the test run, one commit; plus the user's login.

## An event bus: what changes, said once, every view following (2027-01-01; the bus and the counts built, D262)

The user, after downloading the Faces models: Data and models says "here", while This PC still says "People (faces):
onnxruntime.dll is not downloaded": "i downloaded faces but stats didn't update", "it's a goodcandidate for event
bus". Each view reads its state once (This PC's list when Settings opens, a component's conditions, a circle's held
reason, the Doctor's count) and nothing tells it when the state changed.

- **The bus:** in plugpoints, as OSGi's EventAdmin: a module posts an event on a topic with its properties
  (`kept/model/downloaded` {model}, `kept/settings/changed` {names}, `kept/disk/away` and `kept/disk/back`
  {folder}, `kept/files/stored` {chat}, `kept/run/ended` {run}); a handler subscribes by topic, wildcards allowed
  (`kept/model/*`). Delivered after the change is committed, never inside a transaction; a failing handler is logged,
  never breaks the poster. Across kept's processes (a job's download, serve's page) by serve's agent or a file it
  watches.
- **First subscribers:** This PC's list and the module states (`kept/model/*`, `kept/settings/changed`), the run's
  circles and their held reasons, the other disk's step (`kept/disk/back`: it goes on at once, not at its next look),
  the Statistics page (Q303), the Doctor's counts; the page hears them through its one status stream, no polling.
- **Counts too** (the user, after dragging a chat into Hidden chats: "when i drag chat to archive the archived isn't
  increased", then "похоже счетчикам тоже нужна шина событий"): a chat hidden, starred, removed from kept or added
  (`kept/chat/changed` {chat, what}) updates every count that holds it (Hidden chats, All your chats' lists and
  folders, the status bar's totals) on every open page, not only the page where it was done.
- **Built (D262, Q315 SQLite, Q316 Server-Sent Events):** plugpoints' `Events`; `events.post` into
  `scratch/events.sqlite`, serve's reader, `/api/events`, `@kept/events.js`; the counts above (`kept/chat/changed`)
  and the runs' start and end, heard by the status bar, the main page, All your chats, Jobs and Statistics.
- **Left:** `kept/model/*` and `kept/settings/changed` (This PC's list, the module states, the circles' held
  reasons), `kept/disk/back` (the other disk's step goes on at once), the Doctor's counts, and a run's progress
  over the stream instead of the 2-second polls; each then drops its poll (85-BUG-PATTERNS 7b).
- **Until then:** the settings page asks This PC's list again when a model's download ends.

## Big portraits in previews, and the user's own CSS (2027-01-01)

The user, on a mirror's preview of an X post filling the card's width with the author's profile picture: "we have a
huge portraits it's useless mostly. i want to be able to have some css overrides to hide it later". Two parts:

1. **Built (D263): CSS per kind of projection** (Q317 "b": "more generic, and typical settings written in from the start"): on
   Settings > Viewer, each kind a card draws (a link preview, a mirror's preview, an article, a thread, a linked
   video, an X post, text in a picture, a translation...) has a field of CSS applied to it alone, the typical rules
   offered ready to pick (its pictures small beside the text, hidden, folded). Kept in the settings (backed up with
   them), applied after kept's own styles on every page; a broken rule only breaks the look, never a page.
   The cards carry what selectors need (Q318: "by address, better by CSS selectors"): the kind, the site
   (`data-site`), the picture's size as Telegram gave it, whether Telegram shows it small.
2. **Portraits told apart:** a preview's picture that is the author's profile picture (an X preview's
   `profile_images` address, a small square picture scaled up) drawn small beside the name, not across the card;
   a CSS rule can then hide it altogether.

3. **Built (Q318, 6e29d41): a small picture drawn small** (the user, 2027-01-01, "for future", on a Substack preview whose 44 × 44
   picture of 1 KB filled the card's width, blurred): a preview's picture far smaller than the card (under about 200
   pixels a side) is drawn at its own size, at most twice it, beside the preview's title at the top right, as
   Telegram does; a big one keeps the card's width. Checked on the archive: Telegram says it itself
   (`show_large_media` false, 1,330 previews, 1,223 of them 320 px or less); kept had guessed the opposite where the
   size cannot be changed (`has_large_media` false). Now 96 px at most, at the card's top right.

## Hide and show a chat in one click (2027-01-01; built the same day: home.js `eye`, a browser test)

The user: "dragging isn't convenient. we need some kind of icon to quickly hide reveal chats". Each row of Chats in
kept gets a small icon at its right: 👁 on a ★ chat hides it (it goes to the top of Hidden chats, its ★ off, D147),
and on a hidden chat shows it again (★ on, at the end of the list); no drag needed, dragging stays for the order. The
counts beside both lists follow at once (the event bus above for the other open pages).

## Sticker sets, whole (2027-01-02)

The user asked whether kept can draw a whole collection of stickers, for a channel of them. Now each sticker
message draws its one sticker: a picture (webp) or a video (webm); the animated ones (Lottie, .tgs: 289 of the
archive's 3,565 sticker messages) only as their emoji, no Lottie player being in kept. To build:
- **The set:** TDLib's `getStickerSet` (by a sticker's `set_id`) or `searchStickerSet` (by the name in a
  `t.me/addstickers/<name>` link) gives every sticker of a set; kept keeps the set (its title, its stickers as
  stored files, deduplicated as any) and draws it as a grid of its own, linked from each of its stickers' cards
  ("from the set X · all 48") and from the links to it.
- **Animated stickers drawn:** a Lottie player in the page (a new dependency: its analysis first), or their frames
  made into a video once when stored.

## Download on demand (Q305, 2027-01-01; a message's Telegram files built: D264)

The user: "for future write an idea ability to download on-demand". A linked video, a file or a page kept does not
fetch on its own (past Tube's limits, deeper than Settings > Links follows, a chat switched off, a file over its
size) shows on its card as what it is (title, length, size when known) with a Download button; a message's held
ones a Download all. The click queues it at once, ahead of the background work, and the card fills when it is kept.
Built (D264): a message's Telegram files. Left: the linked videos Tube does not fetch (past its limits), the pages
deeper than Settings > Links follows, a chat switched off as a whole (its messages' files: Download all per chat).

## Statistics page (Q303: "a", 2027-01-01; built: D261)

Built as asked, at `/status` (the menu's 📊 Statistics). Left for later: the files waiting on this PC for their
steps before they move (each step's own look at what is left: too slow for the page), and the copies joined within a
chat that share no file (D028's other keys), counted apart from those sharing one. Its top table scrolls sideways
(seen 2027-01-02: the first column's min-width of 14em): it should fit the page.

## A test that fails only in the whole suite (2027-01-02)

`test_mend.MendTest.test_the_page_says_why_telegrams_part_waits` passes alone and failed once in the full run: the
live progress states it reads were left by an earlier test, so the step's text came after the note instead of first.
Each test that publishes a Progress should unpublish it; the test should not depend on which state comes first.

## Detailed statistics (2026-12-14)

Views, forwards, replies and reactions are snapshotted at each sync (`message_states`) and shown in the viewer, the
originals' numbers too (`forward_origins.state`). The user: "if there are detailed statistics we could gather them
later": TDLib's `getMessageStatistics` and `getChatStatistics` (graphs of views and shares over time, for channels
and big groups the account administers).

## Hide block placeholders (Q25, 2026-12-14)

The user: "later hide placeholders", "hide placeholders for later, I want to play around". A switch to hide the
"moved into the block" lines, per chat or for all.

## An "All chats" timeline (Q38, 2026-12-14, first version done: D041, `/all`)

Next: the tag sidebar and filters across chats (tags.filter_sql binds one chat), the date rail, and card ids that
cannot collide (two chats can both have a message #5: a jump link may land on the other chat's card).

The user: "a virtual chat that merges all messages historically; I don't think you need to join cross chat" (Q26
answered: blocks, copies and replies stay within one chat). Every archived message in date order, each card naming
its chat, with search, tags, the rail and date jumps. Open (Q38): keep each chat's own groups there (read-only) or
show plain messages. The same post saved in two chats shows twice.

## Run inside Docker (2026-12-14)

The user: "we should be able to run it inside Docker". Needs: TDLib built for Linux (the same pinned sources, a
multi-stage image), the archive and `tdlib-data/` on volumes, the viewer bound to the container's interface with the
Host check accepting the published address. Windows Hello is not there: the database key needs another unlock in a
container (a passphrase typed at start, or a key handed in by the host), a security decision to make first (D007).

## Everything in the web UI, with a settings page (2026-12-14)

The user: "we should move completely to the web UI, store settings editable in the settings page". The command line
stays for scripts, but every task gets a page: first login (phone, code, 2FA password typed into the page and handed
straight to TDLib, never stored or logged), unlock, sync jobs (next section), chat selections, settings.
- **Settings page:** the non-secret settings of `settings.toml` as a form with the defaults shown, written back to
  the file (comments kept) and validated by the same loader; the cache signal already covers the settings mtime.
- **Secrets are write-only:** `api_id`/`api_hash` fields save to the vault and are never shown back (only "set on
  2026-12-14 · replace"). Nothing secret goes into `settings.toml`.
- Every write keeps today's guards (X-Token, Host check), and a page that can start syncs or change settings needs
  a logged-in session as soon as the viewer listens beyond localhost (below).

**Settings page design (2026-12-14, the user: "let's think to move configuration to a separate page"; Q45, Q46; built: D047):**
1. **One declaration per setting:** name, type, default, description, choices or range, and when it takes effect
   (next sync, now, after restart), as field metadata on the settings dataclasses. The page's form, the
   validation (page and file alike) and `settings.example.toml` are all generated from it: no second parser, no
   comments drifting from the code.
2. **`/settings`**, linked from the header: a card per section. Everyday: transcripts, OCR, links (mirrors and
   translations as editable lists), duplicates, media. Advanced, folded: throttle (account safety), logging. Each
   value shows its default and a "changed" mark. Helpers: a mirror rule tester (paste a link, see its mirror URL,
   `links.mirrors_of`); transcript sources ordered by dragging; the GPU picked from the detected list.
3. **Health beside the settings:** whisper-cli builds present (CPU, Vulkan), the GPU found (`speech.discrete_gpu`),
   the model file, Windows' OCR languages (none today), the audio and OCR helpers: what is now only in the log.
4. **When it applies:** said per setting; a running sync keeps the settings it started with (a notice says so).
5. **Writes:** X-Token and Host check like block changes; validated before anything is written (an error shown,
   the file untouched); the new file written whole and swapped in, the previous one kept for undo.
6. **Secrets** stay in the vault: write-only fields later, with the web login.
Open: Q45 where page edits live. The user doubts rewriting the file from the server (Docker mounts, hand edits and
comments lost, two writers). Now proposed (b'): the server never writes settings.toml; page changes go to an
append-only overlay table in the archive (`overlay_settings`: name, value, set_at; the newest per name wins), so
precedence is default < settings.toml < page, each value on the page says where it comes from, and Reset drops the
page's change; history and undo come free. **Chosen (Q45): (b'), settings.toml optional** (without it the defaults
and the page's changes are all there is; the page never creates it). Q46 all sections
in the first version (recommended: all, advanced folded) or the everyday ones first.

## Import a Telegram Desktop chat export, JSON or HTML (2026-12-14)

**Built as a command (D233, 2026-12-29):** `kept telegram import EXPORT`, the messages the archive lacks only (an
export's copy of a synced message is not kept beside it). Left: the Import page's section (drop a folder or a .zip,
the dry run, then the import as a job).

The user: "allow to import a chat history export in either format, HTML or JSON, which Telegram allows". Telegram
Desktop's "Export chat history" writes `result.json` (machine-readable) or `messages.html`, `messages2.html`, …,
with media in folders beside them. Uses: chats that can no longer be read through the API (left, deleted, banned),
history from before an account change, and a first load without paging the API (account safety).
- **JSON first:** each message has `id`, `date_unixtime`, `edited_unixtime`, `from`/`from_id` (`user123`,
  `channel123`), `text_entities`, `forwarded_from`, `reply_to_message_id`, and relative paths to `photo`/`file`.
  **HTML** through `html.parser` (stdlib), for exports that only exist in HTML: the same fields read from the markup.
- **Merging with synced messages:** an export's `id` is the server message id, and TDLib's id is that shifted left by
  20 (*unverified for every chat type*), so imported and synced copies of a message meet on one row. An imported
  message is a version whose source is "export" (with the file name and date), never overwriting a synced one; the
  coverage spans (`sync_coverage`) get an "imported" kind so the gaps stay correct.
- **Media** copied into the content-addressed store (the same sha256 deduplication); a file the export skipped
  ("File not included" / size limits) stays a placeholder, downloadable later through the API when the chat is still
  readable.
- **Not in an export** (*unverified*): link previews, Instant View, reactions' details. The sync can fill those for
  chats still readable.
- An export holds private conversations: read in place, never uploaded; the fixtures are made-up exports.

## Import an Obsidian Telegram-plugin vault folder (2026-12-14)

The user: "I have an Obsidian plugin export, we should allow importing this folder too, probably drag a folder or a
zip file; import whatever is possible". The plugin wrote Telegram messages as Markdown notes with attachments
beside them; its layout depends on the plugin and the note template, so the first step is to look at the user's
folder locally (read in place, never committed or uploaded) and write down its format here.
- **Whatever is possible:** text with its links and hashtags, dates (frontmatter, the template's date line or the
  file name), the sender or forward source if the template kept them, attachments (pictures, videos, files) into the
  content-addressed store.
- **Matching synced messages:** by a message link in the note (`t.me/c/<chat>/<id>`) when the template kept one;
  otherwise the duplicate keys already in place (own text, links, file bytes, picture fingerprints) find the synced
  copy and join it (D028). A note matching nothing stays an imported message, shown with its source ("Obsidian ·
  note name").
- **Where unmatched notes go** (Saved Messages, or a chat of their own per vault): to decide with the folder in hand.

## Import an X (Twitter) data export (2026-12-14)

The user: "write as TODO an export from Twitter". X's "Download an archive of your data" (Settings → Your account)
gives a ZIP: an HTML viewer plus `data/*.js` files, each a JavaScript assignment around a JSON array
(`window.YTD.tweets.part0 = [ … ]`), and media folders such as `data/tweets_media/`. From memory, *unverified*
until a real export is opened: `tweets.js` (the user's posts, replies and reposts: `tweet.id_str`, `full_text`,
`created_at`, `entities.urls[].expanded_url`, `extended_entities.media[]`, `in_reply_to_status_id_str`),
`like.js` (liked posts: `tweetId`, `fullText`, `expandedUrl`), `direct-messages.js`, `account.js`; bookmarks may
or may not be included.
Plan:
- **Read with the stdlib only:** `zipfile`, strip the `window.YTD… =` prefix, `json.loads`; paths checked against
  traversal, a size cap (like the Telegram Desktop import).
- **Where it goes:** a source of its own beside Telegram chats, never mixed into them: virtual chats such as
  "X · my posts", "X · likes" (and "X · messages" if wanted), with negative ids out of Telegram's range, so the
  viewer, tags, search, duplicates and the Timeline work on them unchanged. Raw rows keep the export's JSON;
  versions as usual (a newer export adds versions, deletes nothing).
- **Threads:** the user's own reply chains (`in_reply_to_status_id_str` pointing to their own posts) join like
  replies do (D039).
- **Media:** the export's own files go into the media store (content-addressed, stored once); a liked post has
  no media in the export: its preview comes through Telegram as for any x.com link (FixupX mirror, thread, the
  translation tab), once per post.
- **Duplicates across sources:** a post archived from a Telegram link and the same post from the export share
  `twitter:<id>` (duplicates.canonical): shown as copies on the Timeline, never joined inside a chat (Q26).
- **On the import page below:** drop the ZIP; a summary of what was found before anything is written; the import
  is a batch (its rows tagged, undoable).
- **The user has such archives already and wants them "in the same history"** (2026-12-14): one archive, not a
  side store; several exports (older and newer) merge: a post is one message by its id, a newer export adds a
  version only when its content differs, and nothing an older export had is dropped. They appear in the Timeline
  with the Telegram chats.
- Before building: open one of the user's exports locally to confirm the file names and fields above (nothing
  leaves the PC); then ask which parts to import (posts, likes, DMs: DMs are other people's words too).

## Import Toggl Track history (2026-12-14)

The user: "also I want Toggl history merged into one" (the same archive and Timeline, like the X exports). Toggl
Track's exports, from memory, *unverified* until a real one is opened: the detailed report as CSV (Reports →
Detailed → export; columns such as User, Email, Client, Project, Task, Description, Billable, Start date, Start
time, End date, End time, Duration, Tags) and a workspace or account data export as a ZIP of JSON. The Toggl API
(v9, `GET /api/v9/me/time_entries`) needs an API token (the vault) and is an outside service: only with the
user's yes, later.
Plan:
- **A source of its own in the same archive:** a virtual chat "Toggl", one message per time entry, dated at its
  start; the text is the description, with project, client and tags (tags as hashtags, so the sidebar and search
  filter them), the duration and the end time shown in the card. Ids from Toggl's own entry ids when the export
  has them, else from (start, description, project), so several exports merge without doubles.
- **On the Timeline** with the Telegram chats and the X posts: what was worked on beside what was read and saved.
  A long entry could show as a band over its hours later (a Timeline view question, not now).
- **Re-importing** a newer export adds new entries and a version for an edited one; nothing is dropped.
- **Through the import page** (drop the CSV or ZIP, a summary before writing, undoable).
- The user has a **JSON export** and will add it later (2026-12-14): build from that format first, opened
  locally (nothing leaves the PC) to fix the fields and ids; the CSV report can follow.

## Import WhatsApp chats (2026-12-14)

The user: "how can I export all WhatsApp history from the mobile phone?" From memory, *unverified*:
- **WhatsApp's own export is per chat:** in a chat, ⋮ → More → Export chat (Android), or the chat's name → Export
  chat (iPhone); "include media" or not; it shares a ZIP with the text (`_chat.txt` on iPhone, `WhatsApp Chat with
  <name>.txt` on Android: one line per message, `date, time - sender: text`, the date format following the phone's
  locale) and the media files. Limits around 10,000 recent messages with media, 40,000 without. No "export all".
- **Backups** (Google Drive, iCloud, the phone's local backup) are only for restoring WhatsApp; an end-to-end
  encrypted backup or the Android `msgstore.db.crypt15` needs its key and third-party tools to read (each a
  dependency); an unencrypted iPhone backup through Finder/iTunes holds `ChatStorage.sqlite` (third-party readers).
- "Request account info" gives account data, not messages.
Plan: import the per-chat ZIPs into the same archive (like the X and Toggl imports): one virtual chat per exported
chat, the text parser tolerant of the locale's date formats (the user's exports first, to fix the format), media into
the media store, several exports of one chat merged (a message is the same by date, sender and text). Through the
import page. Open one of the user's exports locally before building.

**Whole history from an iPhone backup (2026-12-14, the user has iTunes):** no third-party tool is needed: an
unencrypted iTunes/Finder backup keeps an index, `Manifest.db` (SQLite: `Files(fileID, domain, relativePath, …)`),
and each file under `<first two hex of fileID>/<fileID>`; WhatsApp's message database is, *unverified*, domain
`AppDomainGroup-group.net.whatsapp.WhatsApp.shared`, path `ChatStorage.sqlite` (tables such as `ZWAMESSAGE`,
`ZWACHATSESSION`, `ZWAMEDIAITEM`; dates in Apple's 2001 epoch), its media under `Message/Media/…`. All readable with
`sqlite3`, so the import covers every chat and the whole history, not the export's recent messages.
- Backups live in `%APPDATA%\Apple Computer\MobileSync\Backup\<device>` (iTunes from apple.com) or
  `%USERPROFILE%\Apple\MobileSync\Backup\<device>` (iTunes from the Microsoft Store). Checked 2026-12-14: none on
  this PC yet.
- An **encrypted** backup needs AES to read (no AES in the stdlib: the `cryptography` package, a dependency): make it
  unencrypted (iTunes → device → Summary → Backups → This computer, untick "Encrypt local iPhone backup"), import,
  then encrypt again or delete it: an unencrypted backup leaves all the phone's data readable on disk.
- **Size beforehand:** a computer backup is always the whole phone (no per-app choice). It leaves out what is already
  in iCloud (iCloud Photos on: the photo library is not in it), apps, store purchases and synced media. On the phone,
  Settings → General → iPhone Storage → WhatsApp shows "Documents & Data": about what WhatsApp adds. The backup goes
  to C:, which needs the room.
- **Whether WhatsApp is in it** can only be confirmed on a real backup: a read-only look at `Manifest.db` (counts
  and table names, no messages printed) is the first step once the user has made one.
- If the photo library would make the backup too big (iCloud Photos off), start from one exported chat instead.

## One import page: drop a folder or a zip (2026-12-14)

Both imports above, and later ones, start the same way: drop a folder or a `.zip` onto the import page (or pick one;
the command line takes a path). The format is recognised from the contents (`result.json`, `messages*.html`, a
vault of `.md` notes). The page shows a dry run first (N messages, M new, K matching synced ones, files found and
missing) and imports on confirmation, with live progress like a sync job, as one undoable batch (like the block log: every
imported row tagged with the batch). Zip through `zipfile` (stdlib), with a size cap and paths checked against
traversal (`../`, absolute paths); a dropped folder goes up file by file from the browser (`webkitGetAsEntry`).

## Secure auth in the web UI and in Docker (2026-12-14, Q36: decided, D037)

**Decided (Q36, the user: "yes, sounds good, but keep the messages unencrypted"):** the passkey below, the server
locked after every restart until unlocked in the page (scheduled syncs wait for that; no key in a Docker secret).
Only secrets are sealed (TDLib's database key, `api_id`/`api_hash`, a proxy password); the archive, messages and
media stay unencrypted as today (D007). The vault file uses the stdlib-only encrypt-then-MAC (the project stays on the
standard library) unless the user asks for the `cryptography` package.

The user: "think how to securely store auth, if you will run in Docker". What there is to protect: TDLib's database
key (the account's auth key, D007), the vault (`api_id`, `api_hash`), and access to the viewer itself. Windows
Hello is not in a container, and the stdlib has no AES and no ECDSA.

**Proposed: a passkey with the WebAuthn PRF extension does in the browser what Hello does today.** PRF gives a
secret that is deterministic per passkey and salt, only the authenticator can make, and needs the fingerprint
(Windows Hello, a phone, a security key's `hmac-secret`). That's the same shape as D008's deterministic signature:
HKDF over it gives the database key, the check value and the vault key, so the key derivation stays as it is and only
the source of the secret changes.
- The server stays locked after every start: the page asks for the passkey, posts the PRF output, and the server
  checks it against the check value. The key lives only in memory: never on the volume, never in an env variable.
- The same check is the login: a match opens a session (HttpOnly, SameSite=Strict cookie, plus the X-Token for
  writes). No signature verification is needed, which matters with no ECDSA in the stdlib.
- WebAuthn needs a secure context: `localhost` is one. Reaching the container from another machine needs HTTPS (a
  certificate the user supplies; the stdlib `ssl` module serves it).
- Several passkeys (laptop, phone, a spare key): each wraps the same master key; losing all of them means logging
  in to Telegram again, as losing the Hello key does now.
- **Fallback:** a passphrase through `hashlib.scrypt` (stdlib), for a browser without PRF.
- **Vault outside Windows:** no Credential Manager, so a sealed file on the volume. Either an encrypt-then-MAC built
  from the stdlib only (an HMAC-SHA256 keystream and an HMAC tag: a known-sound construction, but our own code), or
  the `cryptography` package (a dependency: needs a trust analysis and a yes). Decided: the stdlib one.
- **Trade-off, accepted:** scheduled syncs (cron section) can't run while the server is locked after a restart.
  Keeping the key in a Docker secret would allow them but leaves the key at rest on the host: weaker than today.

## The viewer runs sync jobs (2026-12-14)

The user: "an obvious thing: make the server able to run sync jobs". Start, watch and stop a sync of a chat (or a
selection) from the viewer, with the live progress the terminal shows today, instead of a second terminal. The viewer
holds the unlocked session once (one fingerprint at start), which also answers the unattended-run question below.
Needs: one sync at a time per account (TDLib database lock), the write token of the block API, a job log page.

## Scheduled sync of a chat selection, cron style (2026-12-14)

The user: "and sync by cron selection of chats". A schedule per selection (`0 3 * * *`-like, or "every 6 h") naming
chats or a Telegram folder (Q15), run by the viewer's job runner above while it is up, or by Task Scheduler.

## Periodic sync from a config file (2026-12-14)

The user: "later we would have a file config to periodically run the sync process". A config (TOML) listing chats,
their mode, the range to keep current (say the last N days, or everything since the last run: the "upsync" of
Q19 a), and a schedule. Run by Windows Task Scheduler (`schtasks`), not a resident daemon. Open: unattended runs
need the database key, but Windows Hello needs a fingerprint every start (D007); options are a long-running process
unlocked once, or an explicit DPAPI opt-in for scheduled runs.

## Store the phone number in the vault? (2026-12-14)

**Postponed by the user:** "don't store phone for now". A first implementation was written and reverted.
- **For:** a re-login after Telegram ends the session (terminated in Settings → Devices, or logged out by Telegram)
  would not ask for the number. Safe: a number alone cannot log in (the code and 2FA password are still needed).
- **Against:** small benefit. After a lost Hello key the vault cannot be opened, so the number is gone exactly
  then; `login --reset` deletes the vault too; re-logins are rare. Once logged in, `getMe` gives the number anyway.
- **If done:** app keys and the phone are **different entities**. App keys identify the application (one, shared by
  every account and both environments); the phone identifies an account (one per account per environment). Proposed
  layout: `telegram-sync/vault/v1` (salt, check, app keys) plus `telegram-sync/account/<production|test>` (phone,
  later other per-account data), all sealed with the same Hello-derived key, so still one fingerprint. A reset
  would then drop one environment's session and account entry and keep the app keys.

## Password-protect the archive? (Q20, 2026-12-14)

The user asked "can we have a password protection for the db?" (said MySQL; it is SQLite). This would revisit D007
(archive not encrypted). SQLite has no built-in encryption. Options:
- **EFS** on `output/` (`cipher /e`, Windows 11 Pro): database and media, unlocked by the Windows login; no
  dependency; reversible. Suggested first.
- **BitLocker**: stolen disk only.
- **SQLCipher** keyed from the Hello vault: the database file unreadable without the fingerprint, copies and backups
  included; needs SQLCipher (vcpkg port) and a Python binding (trust analysis); external media still need EFS or
  app-level encryption.
- **Fingerprint gate on the viewer**: guards opening the viewer, not the file.
Depends on the threat: other users of the PC, a stolen laptop, or copies and backups.

**Fingerprint login for the local viewer** (the user: "we could re-use the fingerprint for login to the local site",
"for later"): `view` asks Windows Hello before serving. Pairs with a random per-run token in the URL the viewer
opens, kept as a cookie, so other programs and users on the machine cannot read the archive through the port.
**Not now** (the user: "don't do it now"): the viewer only listens on 127.0.0.1, with no token and no login.

## Content-protected chats (Q13)

Postponed: the user's chats are unprotected. Until decided, messages with `can_be_saved = false` are skipped and
reported.

## Interlinked messages (D010)

A block cannot skip over an unrelated message. The user expects such cases; add a manual "link" decision when real
examples show the shape.

## Standing chat selection (Q15)

Policies set by command in the overlay, a Telegram folder (e.g. "Archive") as the selection, or both.

## Fallback without Windows Hello

Refuse by default; DPAPI-only (`CryptProtectData`) behind an explicit opt-in flag. Not implemented.

## Parallel downloads

`parallel_downloads` exists (default 1, the user's choice) but only 1 is implemented. More needs asynchronous
`downloadFile` (`synchronous = false`) followed through `updateFile`, with the speed cap shared across files.

The user (2026-12-14): "parallelize file checking? If you get a batch, local processing could be async." Measured:
local processing (SHA-256, copy into `output/media/`, the header probe) takes about 12 ms per file (25 random archived
files, 164 MB: hashing 900 MB/s, copying 1,470 MB/s), while one file takes 4-5 s to download. The bottleneck is
`download_bytes_per_second = 1 MiB` (the run showed 0.1 files/s, 11 GB in), and tdlib.log holds 12,306
`FILE_DOWNLOAD_LIMIT` lines: Telegram limits too. So async local processing would save under 1%. The levers are
the cap (raise it in settings), then parallel downloads; both trade speed against account safety.

## External video downloads and a yt-dlp preview tab

YouTube and similar links need a downloader such as yt-dlp: a new dependency, needs a trust analysis first.
The user (2026-12-14): "later we could add a yt-dlp preview generated": its result would be one more tab on the
preview card, next to Telegram, Telegram now and the mirrors.

## Working with an LLM, and vector search (PLAN phase 9)

The user: "ability to work with an LLM and use a vector search" (2026-12-14). Summaries per block, questions over the
archive ("what did I save about X last spring?"), tag suggestions, all answered with links to the messages.
Embedding model: local (a new dependency) or an API (sends archive text out of the machine). Vector store:
sqlite-vec (a new dependency) or brute force over SQLite rows. An API model sends private messages to an outside
service: needs the user's explicit yes per provider, and a clear switch.

The user (2026-12-14): "SQLite has a vector extension": the preferred store is that extension, sqlite-vec, loaded
into the archive itself, so vectors sit beside the messages and one query can mix them with the filters. It is a
native loadable extension (`enable_load_extension`): a new dependency, so a trust analysis and a yes first.

**Decided (D053, Q49-Q53, 2026-12-15):** vectors for messages, blocks and every text of a file or link (passages of
about 400 words), all pointing back to a message; a local model first (Qwen3-Embedding-0.6B through a pinned
llama.cpp; modes `load` in the viewer by default, `cli`, `server`), OpenRouter later; vec1 inline in the archive
by default or in a separate attached file, no Python fallback; one search box fusing FTS5 and vector ranks, each hit
labelled; "Similar messages"; indexing as the last step of a sync and as `tg-sync embed`. Dependencies proposed in
depbook (llama.cpp `b12870`, the model by SHA-256, SQLite's own vec1 0.8 from the 3.54.1 source instead of
sqlite-vec, Q55), awaiting the user's yes.

### Models: describe images, read their text, transcribe videos (researched 2026-12-14)

The user: "the best model to generate a summary for an image and probably the video, extract text from the image,
transcribe the video; all of this will be used for vector search". Everything is turned into **text** stored per
file (caption, OCR text, transcript, with the model and its version), and that text is embedded: one vector space
for messages, pictures and videos, and the text stays searchable with FTS too.
- **Any provider, chosen per task** (the user, 2026-12-14: "allow any types: local and OpenRouter API"). Each task
  (describe a picture, read its text, transcribe, embed) names a provider and a model in settings. Two kinds, both
  plain HTTP from stdlib code (`urllib`), so no SDK is needed:
  - **local servers** (llama.cpp / Ollama, whisper.cpp) on localhost or a sibling container; each server and model is
    a dependency: trust analysis first;
  - **OpenRouter** (`https://openrouter.ai/api/v1`, OpenAI-compatible: `/chat/completions` with images,
    `/audio/transcriptions`, `/embeddings`); the API key lives in the vault, never in the settings file.
  An API provider sends the pictures, audio and text of private messages out of the machine: off until the user sets
  it for a task, the settings page says so next to the switch, and the first run shows what will be sent and the
  estimated cost. Through the proxy below when one is set.
- **This machine:** RTX 3050 Ti with **4 GB VRAM**, 64 GB RAM, i7-11800H. 2-4B vision models at 4-bit fit the GPU;
  8B ones run split with the CPU, slowly. A first pass over the archive is a background job of hours to days,
  resumable and throttled like downloads.
- **Pictures, a description and their text in one pass:** Qwen3-VL-4B (Apache 2.0, strong OCR, Russian included)
  or Gemma 3 4B (better runtime support, a bit weaker). **Text-heavy screenshots and documents:** a small OCR model,
  PaddleOCR-VL (0.9B, 109 languages, runs on CPU) or GLM-OCR (0.9B, MIT). Check the newest ones at build time: this
  field changes monthly (a Qwen3.8 VLM appeared in 2026-08).
- **Video:** the transcript plus a few keyframes (scene changes, ffmpeg: a dependency) described by the vision model,
  then summarised. **Speech:** Whisper large-v3-turbo (MIT, 99 languages, fits 4 GB) as the default; for Russian,
  GigaAM v3 (Sber, Russian only) measured slightly better in a small test; Parakeet v3 is faster but weaker on Russian.
- **Embeddings (multilingual, Russian and English mixed):** Qwen3-Embedding-0.6B (Apache 2.0, 32k input) or
  harrier-oss-v1-0.6b (MIT, about 5 points higher on MTEB multilingual, 2026-11), or BGE-M3 (dense plus sparse, 4 GB
  VRAM). Store in sqlite-vec (above).
- Sources: llamaindex.ai/insights/best-vision-language-models, vdf.ai/blog/best-local-ocr-models,
  getaight.ai/blog/best-embedding-models, voice.smolevich.com/blog/stt-models-comparison-2026,
  onresonant.com/resources/which-transcription-model (all read 2026-12-14; benchmarks from the sites, not ours).

**Vision models through our llama.cpp, instead of or beside Windows OCR (researched 2026-12-15, Q69; nothing
downloaded).** The user: "investigate a vision model, could be better than old-style OCR". llama.cpp b12870 (built)
runs these through its multimodal library (a GGUF plus an `mmproj` projector); the figures come from the models' cards
and Hugging Face, checked by a research agent, not by us:
- **Qwen3.5-4B** (Apache-2.0; Q4_K_M 2.74 GB + mmproj 0.67 GB; files of 2026-03-02): OCRBench 85.0, CC-OCR 76.7,
  OmniDocBench 1.5 86.2 (Qwen3-VL-4B: 80.8 / 73.8 / 80.0); one model for the text and a short description; thinking
  off for OCR. Fits the 4 GB GPU at Q4, tightly. **Qwen3.5-2B** (1.28 / 2.01 GB): 84.5-85.4 / 72.9-75.8; **0.8B**
  (0.53 GB): 74.5-79.1, the CPU-only choice. **Qwen3.5-35B-A3B** (mixture of experts, 3B active, 37 GB at Q8) for a
  large GPU (DGX Spark): 91.0 / 80.7 / 89.3.
- **PaddleOCR-VL-1.6** (Apache-2.0, 0.94 + 0.88 GB, 2026-06-10): OCR only, names Russian among 109 languages,
  needs the prompt `OCR:`; 1.8 fails the two-week rule (2026-12-02). **GLM-OCR** (MIT, 0.95 + 0.48 GB): lists `ru`.
- Left out: HunyuanOCR (its licence does not apply in the EU, UK or South Korea), Gemma 3 (restrictive terms, weaker
  OCR), and models without Russian (MiniCPM-OCR, LightOnOCR-2, Granite Vision, LFM2.5-VL).
- **No benchmark covers Russian screenshots or memes**: only a sample of the archive can decide. Method: 150-200 local
  pictures by kind (chat screenshots, posts, memes, documents, video frames) and language, transcribed by hand; each
  engine at temperature 0; character and word error rates, a bag-of-words F1, the share of words mixing Latin into
  Cyrillic (Windows OCR's failure), invented words, seconds per picture and peak memory.
- **Safety:** llama.cpp decodes pictures with its bundled stb_image (its own header advises another decoder when
  security matters): decode with Windows' WIC (or the Linux decoder) ourselves and hand llama.cpp raw pixels, in a
  low-privilege process without access to tdlib-data or the vault. OSV: no advisory on llama.cpp's image path at
  b12870.
- Speed (estimated): 5-15 s per picture for a 4B model on the 3050 Ti, about a minute on the laptop's CPU; 1B-class
  models 10-20 s on that CPU.

**On OpenRouter (researched 2026-12-14; prices change, re-check at build time):**
- **Reading text in pictures (OCR):** OpenRouter's own test of 17 routes on scanned documents (264 values): Mistral
  OCR (through the file-parser plugin, engine `mistral-ocr`) 258 right for about $2 per 1,000 pages, the best value;
  Ling 3.0 Flash VL 254 for $0.04 per 1,000 pages (reasoning off), the cheapest; Claude Opus 5.5 262 for $16, the
  most accurate. Screenshots and memes are not scanned documents: test on a sample of the archive first.
- **Describing pictures:** the cheapest image-input models (2026-11): Qwen3.6 35B A3B ($0.01 / $0.09 per million
  tokens in / out) and Qwen3.7 Flash ($0.03 / $0.13, 1M context). Their description quality is untested; compare
  against the local Qwen3-VL-4B on the same 50 pictures. Free tiers (`:free`, e.g. nvidia/nemotron-nano-12b-v2-vl)
  are rate-limited and may train on inputs: not for private pictures.
- **Speech to text:** the `/audio/transcriptions` endpoint with Whisper (openai/whisper-large-v3-turbo), Cohere
  Transcribe 2 ($0.000025 per second, about $0.09 per hour; Transcribe 2 Nano $0.000008), ElevenLabs Scribe v2,
  Deepgram Nova-3, Mistral, Groq. Russian quality differs by model: compare on a few of the archive's voice
  messages. STT models are listed at `/api/v1/audio/transcriptions/models`, not in `/models`.
- **Embeddings:** `/embeddings` with openai/text-embedding-3-small or -large, Cohere Embed Multilingual v3 ($0.08 per
  million tokens) or Embed 5 Pro ($0.12, 256-2048 dimensions). Vectors from different models don't mix: the model is
  stored with each vector, and changing it re-embeds everything.
- **Video:** the transcript plus keyframes, as locally; a model taking video directly (Gemini class) is possible but
  sends the whole file.
- Sources: openrouter.ai/blog/insights/best-ocr-model, teamday.ai/blog/cheapest-openrouter-models-2026,
  openrouter.ai/blog/announcements/announcing-audio-apis, openrouter.ai/docs/guides/overview/multimodal/stt,
  openrouter.ai/cohere/transcribe-2, github.com/bcastelino/ocr-text-vision-pro (free model list, may be dated).

## Proxy configuration (2026-12-14; built 2026-12-15: D058)

The user: "you should allow proxy configuration". Two separate routes:
- **Telegram:** TDLib has proxies built in: `addProxy` with `proxyTypeSocks5` (user, password), `proxyTypeHttp`
  (`http_only`), or `proxyTypeMtproto` (secret), then `enableProxy`; `testProxy` checks one before saving. Set
  before the first request, so login works through it too. No code of ours touches the traffic.
- **HTTP from our code** (model APIs, later anything else): `urllib`'s `ProxyHandler` covers HTTP and HTTPS proxies
  (`CONNECT`); the stdlib has **no SOCKS** for urllib, so a SOCKS-only proxy would need our own small SOCKS5 client
  or a dependency. Respect `HTTPS_PROXY`/`NO_PROXY` from the environment unless the settings say otherwise.
- **Settings:** `[proxy.telegram]` and `[proxy.http]` (type, host, port, user); a password goes to the vault. On the
  settings page with a *Test* button. Localhost model servers bypass the proxy.

## Videos from X when Telegram has none (D054 step 4, a way out, not built)

The user (Q54): "write a possible way out" for a post whose video Telegram lost and cannot rebuild. Possible route:
- **Where the video is:** FxEmbed's API (already used for threads, D043: `api.fxtwitter.com/<user>/status/<id>`)
  lists each video's `formats`: MP4 variants at several bitrates on `video.twimg.com`, and the HLS master playlist the
  captions come from (xcaptions.py). The thread capture we keep today is trimmed and holds no video URLs (checked
  2026-12-15: none of the 37 gone videos with a thread capture has one), so the API is asked again for these posts.
- **What to download:** the best MP4 variant at or under a size cap (settings: `x_videos.max_bytes`, default 200 MB),
  through `web.get` with a streaming variant (a file, not memory), paced like the other X requests (one post at a
  time, `FLOOD`-style backoff on 429), never more than N per run.
- **Where it goes:** the media store like any file, as a `link_capture` of kind `x_video` (status ok/unavailable)
  with the file row role `x_video.video`; the viewer shows it as a preview tab "from X" beside Telegram's, with the
  date it was fetched. A post X has deleted gets `unavailable` and is not asked again.
- **When:** only for files `gone` after D054's steps 1-3, and only when the setting is on (default off: it downloads
  from an outside site, which nothing else in the archive does).
- **Open questions for the build:** whether X's MP4 URLs need the `tag=` query FxEmbed gives (they expire?); the
  size cap; whether to apply it also to previews that never had a video (a photo preview of a video post).

## Translate posts (FxEmbed, 2026-12-14, done: D040)

Confirmed in FxEmbed's docs (docs.fxembed.com/guide/url-modifiers/translate): a two-letter ISO 639-1 code as the
last path segment, on fxtwitter.com and fixupx.com (not vxtwitter, fixvx or x.com). Whether Telegram's preview of
it carries the translated text is to be seen on the first sync.

The user: "does fxtwitter allow translation?" FxEmbed's docs (docs.fxembed.com, read 2026-12-14) say a post is
translated by "appending a language code to the URL"; the exact form is *unverified* (from memory:
`https://fixupx.com/<user>/status/<id>/en`). This already works with settings alone: a second `[[links.mirrors]]`
rule named, say, "FixupX en" with that template becomes one more tab of the preview. To check on a real link: does
Telegram's preview of the `/en` URL carry the translated text, and is it worth a request per tweet?

## Deleted linked posts (done, D036)

Investigated 2026-12-14 on #1479, #452 and #481 (x.com and fxtwitter links): FixupX had no preview for them, so the
post is deleted (or its account went private or was suspended); FxEmbed builds an embed for any post that exists.
Done: 🚫 *post deleted* in the header, never asked about again, collapsed when nothing of it is left (no preview of
its own, nothing captured, no text of its own). Files Telegram no longer has are *gone*, not *failed*. Telegram's
preview is asked for both the clean link and the link as shared, whose old cached preview may be the only trace of a
deleted post. Open: x.com's own preview 404 alone is not taken as deleted (X refuses previews of live posts too); a
deleted post with only a picture kept by Telegram's preview shows that preview, open.

## Subtitles of X videos (Q42, 2026-12-14; sources "x" and "whisper" done: D046; "fxembed" when FxEmbed#2858 is live)

**FxEmbed#2858 is merged and live (checked 2026-12-15):** merged by dangeredwolf on 2026-12-14 20:51 UTC;
`api.fxtwitter.com/2/status/<id>?captions=1` returns `media.videos[].captions` (language, label, auto_generated,
format vtt, url, segments); the v1 path `/status/<id>` does not. The "fxembed" source can now be built (D046 says
it replaces "x"): the thread request threads.py already makes can carry `?captions=1`, so the captions come with it
and only the WebVTT segments are fetched from X's video server.

Done since (D046): batches (one model load per 16 files) and the Vulkan build on the RTX 3050 Ti, 13.3x real time
(about 2 hours for the archive). Left: a CUDA build might be faster still but needs NVIDIA's CUDA toolkit (a new
install, a trust analysis and the user's yes); Opus voice messages are untested (the archive has none).

The user: "do X videos have subtitles available?", "on the site it definitely does" (a screenshot with CC on). X
keeps captions per video (an SRT the author uploaded, or automatic ones); download tools take them, *unverified*,
from the video's HLS master playlist on video.twimg.com (`#EXT-X-MEDIA:TYPE=SUBTITLES` pointing to WebVTT).
Telegram's preview carries the video file only; FxEmbed's API documents no caption field (`media.videos[].formats`
may hold the playlist URL: to check on one real post). Getting them means requests to X's own servers: a second
outside site (X learns which videos are archived), so only with the user's yes; then, like threads: once per
video, paced per host, stdlib only, the text kept with the video (shown under it, searchable, like picture text).
The other way: local transcription (Whisper, Models above), no request to X, also for videos without captions.

**Checked on one public post (2026-12-14, at the user's request; 1 request to FxEmbed, 3 to video.twimg.com):**
- FxEmbed's `GET /2/status/{id}` has no caption field, but `media.videos[].formats` holds the HLS master playlist
  (`container: "m3u8"`, `https://video.twimg.com/amplify_video/<media>/pl/<key>.m3u8?tag=…`).
- That playlist lists the captions: `#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="en (auto-generated)",
  LANGUAGE="en",URI="/amplify_video/<media>/pl/s0/<key>.m3u8",CHARACTERISTICS="twitter.show-text-when-muted,
  twitter.auto-generated"` (a manual track would lack `twitter.auto-generated`).
- The subtitle playlist points to WebVTT segments (`/subtitles/amplify_video/<media>/0/<key>.vtt`; one for a 1:48
  video); each cue's text sits in X's own `<X-word-ms ms=… character_ranges=…>` tags with per-word timings: strip
  them for the text, keep them if word-level highlighting is ever wanted.
- So, with the user's yes (Q42): per captioned video 2 + segments requests to video.twimg.com, after the FxEmbed
  call the thread question already makes.
- **Upstream (2026-12-14):** the user asked to fork FxEmbed to theaspect/FxEmbed and implement it there, the issue
  to come with a PR: `?captions=1` on `/2/status`, `/2/thread`, `/2/conversation` adds `captions` (language,
  label, auto_generated, vtt url, segments) to each video. Branch `video-captions` (bd0b27ed) on
  theaspect/FxEmbed; issue FxEmbed#2857, pull request FxEmbed#2858 (opened 2026-12-14; tests not run
  locally, at the user's word: CI upstream). Once merged and deployed, the sync needs only the
  thread call with `captions=1`: no request to X's servers from this machine.

## Text in pictures, OCR (Q41, 2026-12-14; the Windows engine done: D044)

Next: an engine that runs in Docker (a local model server, or OpenRouter) behind the same `read(bytes)`; the
first frame of videos; the user installs Windows' OCR languages to switch the Windows one on.

The user: "you should try to extract text from the photos too". Telegram's API has no OCR. Checked on this PC
(2026-12-14): Windows' OCR (`Windows.Media.Ocr.OcrEngine`) loads, but `AvailableRecognizerLanguages` is empty and
`IsLanguageSupported` is false for ru and en: the "Optical character recognition" features of Russian and English
are not installed (Settings → Time & language → Language → Russian → Language options; or
`Add-WindowsCapability -Online -Name Language.OCR~~~ru-RU~0.0.1.0`, admin).
The same whatever the engine:
- per stored picture (by sha256, so a picture saved twice is read once): `media_text (sha256, engine, version,
  text, read_at)`, a derived table; the engine and its version kept, so a better engine can re-read later;
- a background step after downloads, paced like downloads, resumable; photos, link-preview pictures, the first
  frame of a video later;
- the text joins the message's full-text search (and the facts), and shows under the picture, folded:
  "📝 Text in the picture";
- engines behind one small interface (`read(path) -> text`), so the TODO's model choices (local, OpenRouter) plug
  in the same way.

## X threads (Q40, 2026-12-14, done: D043)

The user: "looks like it's a thread, is it possible to check?" (an X post whose author continues it in replies to
themselves). Telegram's preview and FxEmbed's embed show the one post only.
- **FxEmbed's API** (docs.fxembed.com/api/twitter): `GET https://api.fxtwitter.com/2/thread/{id}` returns the post
  and its unrolled self-thread (the author's chain); `/2/conversation/{id}` adds other people's replies, paged by
  `cursor.bottom` (a paging bug was fixed in FxEmbed PR #2552, 2026-10). JSON over plain HTTPS: `urllib`, no
  dependency.
- **The catch:** every other link goes through Telegram (the sites see nothing). This would be the first direct
  request from this machine to an outside site: FxEmbed, run by volunteers, learns which posts the archive holds,
  can rate-limit or vanish. FxEmbed can be self-hosted (Docker), which removes the third party.
- **Plan if yes:** a switch in `[links]` (off by default), x.com and FxEmbed links only, once per post (the
  `throttle.web_min_delay_seconds` pacing per host is in place), stored as kind `thread` in `link_captures`; the
  viewer shows "🧵 Thread (N posts)" under the preview with the author's other posts, their media archived like
  a preview's. Through the proxy (proxy TODO) when one is set.

## Instagram pictures and videos (2026-12-14)

The user: "there's an Instagram download bot; think how we can use it for Instagram images". Instagram links get no
useful preview from Telegram. Two ways, the first preferred:
1. **A mirror previewer, like FixupX for x.com:** a `[[links.mirrors]]` rule rewriting `instagram.com/p/…` and
   `/reel/…` to a mirror site whose page carries the picture or video in its preview (kkinstagram, instagramez,
   vxinstagram, … *unverified: these come and go; test which ones Telegram previews*). It costs nothing new: Telegram
   fetches the mirror, the sync already captures mirror previews and downloads their media, and the viewer shows them
   as a tab.
2. **A download bot (such as @SaveAsBot):** the sync would send each Instagram link to the bot and archive its reply.
   That **sends messages from the user's account**, which the sync never does (standing rule), and hands every saved
   link to a third party; bots also rate-limit, change and vanish, and replies must be matched to their links. Only
   with the user's explicit yes, opt-in per run, throttled hard, in a chat kept apart from the archive.

## Telegram's own transcripts of voice messages (2026-12-14, done: D040)

The user: "can you save Telegram audio transcripts?" Yes, for voice notes and round videos (td_api.tl v1.8.71):
- `voiceNote` and `videoNote` carry `speech_recognition_result`: `speechRecognitionResultPending partial_text`,
  `…Text text` or `…Error error`. A transcript someone already asked for in a Telegram app is in the message, so the
  archive's raw JSON already keeps it; nothing is lost today.
- `recognizeSpeech chat_id message_id` asks Telegram to transcribe; the result arrives as `updateMessageContent`
  (re-read with `getMessage`, stored as a new version "filled in by Telegram"). Only with Telegram Premium, or the
  weekly free trial (`getOption("can_recognize_speech")`, the trial options); check
  `messageProperties.can_recognize_speech` first. `recognizeSpeechInFile` does the same for an OGG/Opus file up to
  1 MB.
- Plan: a sync step after downloads, for voice and round-video messages without a text result, throttled like link
  captures, and skipped when the account can't recognize. The viewer shows the transcript under the player, it goes
  into full-text search, and the local Whisper path (Models above) covers what Telegram doesn't.
- The archive has no voice notes yet (1 audio file, 8 stories as of 2026-12-14). The 🎤 *voice message* tag and
  `has:voice` are in.

## Stories shared into a chat (2026-12-14, done: D040)

The user asked what "[Story]" means (#3065): a story someone shared into the chat, `messageStory
story_poster_chat_id story_id via_mention`. The message holds only the reference, so the viewer shows a placeholder.
`getStory(story_poster_chat_id, story_id, only_local = false)` returns the story (`content` photo or video,
`caption`, `date`, the poster), if it is still visible: stories expire after 24 hours unless posted to the profile
(`is_posted_to_chat_page`) or kept in an album. Plan: capture it like a linked post (kind `story`, media queued as
`story.*`, "unavailable" when gone, not asked again) and show it inside the card under the poster's name. 8 such
messages in the archive now.

## Search: full text, stemming, substrings (2026-12-14)

The user: "does SQLite have full-text search like PostgreSQL, and trigram search?" Yes, both, built in (this Python's
SQLite is 3.49.1; checked):
- **FTS5** (in use: `message_search`, tokenizer `unicode61 remove_diacritics 2`) is the counterpart of PostgreSQL's
  `tsvector`/`tsquery`: words, phrases (`"a b"`), prefixes (`cat*`), `AND`/`OR`/`NOT`, `NEAR`, column filters, BM25
  ranking (`bm25()`), `highlight()` and `snippet()`.
- **No stemming for Russian.** FTS5 ships only the `porter` stemmer (English): "кошка" does not find "кошки".
  It is not a compile option: SQLite has no Russian stemmer at all. PostgreSQL has a Russian snowball dictionary.
  Ways: a loadable extension with Snowball stemmers (e.g. fts5-snowball: a native dependency, trust analysis), a
  custom FTS5 tokenizer (Python's stdlib `sqlite3` cannot register one; APSW can, a dependency), or Snowball's
  Russian rules (short and public) in our own Python, stemming the text into a second FTS column at indexing and
  the query the same way: stdlib only, preferred. Prefix queries (`кошк*`) or trigrams (below) are the stopgaps.
- **Trigrams:** `tokenize = 'trigram'` (SQLite 3.34+) indexes every 3-character sequence: `MATCH` finds any
  substring, and `LIKE '%…%'` and `GLOB` on that table use the index, which is what `pg_trgm`'s index gives.
  Missing: `pg_trgm`'s `similarity()` and fuzzy matching of misspellings (could be scored in Python on the
  candidates), and queries shorter than 3 characters. The index is several times the text's size.
- Plan: a second FTS5 table with the trigram tokenizer beside `message_search` (same rowids), filled by the same
  code; the search box uses words first and falls back to substrings when the words find nothing, or with a
  `~word` term. Measure the index size on the real archive first.

## Indexes for the queries that scan (tags and duplicates done: D042)

The user (2026-12-14): "add indices". The archive grows with every sync, and some queries scan whole tables: tags and
smart search over `json_extract(raw, …)` and `link_site(…)`, hashtags, the duplicate keys, `latest_versions`.
Measured 2026-12-14 (3,073-message chat; served warm in 75 ms): a cold chat page took 1.4 s. Fixed then:
fingerprint pairs through slice buckets (314 ms to 5 ms at distance 2, 79 ms at 6), and a sync's downloads and
captures recalculate at most every 30 s; cold is now 0.83 s, of which **tag counts 0.4 s** (`tags.members`: the
`json_extract` scans, one query per tag) and **the duplicate scan 0.45 s** (parsing every message's JSON). Next:
columns filled at sync time (content type, urls, own text) or expression indexes, and the duplicate keys stored per
version instead of parsed per page. Requests and recalculations over 100 ms are logged with their time (INFO), so
the log shows what is slow. Measure first: `EXPLAIN QUERY PLAN` and timings on the real archive for the home page,
a chat page, search and each tag; then add indexes (expression indexes on the json fields used, or columns filled at sync time) in a
migration, and keep the slowest queries in a test so they stay indexed.
