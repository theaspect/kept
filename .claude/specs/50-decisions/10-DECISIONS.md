# Decisions

Newest on top. Each says what was decided and why, naming the rejected alternative.

## D268 — A reply joins its message only when that is far back; the Timeline names the chat again at blocks (2027-01-02)

The user, of a quick exchange whose two answers had moved up to the messages they answered, three minutes earlier:
"как-то странно порезало сообщения"; and, of a card with no chat named, that it was unclear which chat it was in
(Q320, Q321: "a", "a"). **A reply joins the message it answers** (a block, D106) only when that was sent at least an
hour before it or with 20 messages between them (Settings > Copies and similar pictures, "A reply joins its message
after": minutes and messages; 0 and 0, every reply joins, as before); a reply close by stays in its place in the
conversation, its "↩ reply to #…" a link as before. **The Timeline names a card's chat** once for a run of one chat
within a day and a block: again at a block's first card, at the card after one, and on a new day (quiet.js). *Why:*
moving a close answer up breaks the order the exchange is read in, and a run opened from its middle named no chat
anywhere. Rejected: never joining replies in the Timeline (a far answer, a comment days later, belongs with its post),
and the chat on every card (the noise D163 took away).

## D267 — An embedded player's picture is its link preview's picture, downloaded as one (2027-01-02)

The user, of a music.youtube.com link's preview with no picture: "хорошо бы превью сделать". Telegram sends a
YouTube or Spotify link's preview as an embedded player (`linkPreviewTypeEmbeddedVideoPlayer`, `...AudioPlayer`,
`...AnimationPlayer`) whose picture is a whole photo named `thumbnail`; kept skipped every `thumbnail` as a small
helper image, so 3,197 previews of the archive had no picture downloaded nor shown. Now a `thumbnail` that is a whole
photo is a file of the message (sources/telegram/files.py) and the preview's picture on the card (small beside the
text, D265); a video's own thumbnail (a `thumbnail` object, not a photo) is still skipped. Archive 68 records the
picture of every such preview already kept as pending (3,194 on a copy of the archive, 5 s); the background downloads
them at its pace. *Why:* the picture is the only one such a preview has; a thumbnail of a video kept whole adds
nothing. Rejected: drawing the preview's minithumbnail (40 pixels, blurred).

## D266 — A removed chat's data deleted on a second step, the archive copied first (2027-01-02)

The user: "how to remove from sync and cleanup?", "should be in chat settings", then "добавь очистку", "да убрать и
удалить делай" (Q319). The chat's settings dialog ends with the chat in kept: **Remove from kept** (Q217: hidden
everywhere, its jobs stopped, nothing deleted), and for a removed chat **Delete its data**, saying first what goes
("489 messages, 270 files (525 MB); 12 files other chats hold too stay"); each asked twice. Deleting is a job
(`delete-chat`, `kept chats delete --chat ID`, `--plan` for the numbers alone), refused for a chat still in kept:

- **The archive is copied first**, as before an upgrade (scratch/before-upgrade, the last copies kept).
- **Deleted:** every row keyed by the chat in every database kept attaches (messages, versions, states, events, link
  captures, files' records, coverage, import records, facts, the word index, fingerprints, a module's own tables),
  its items' tags, blocks and views, the search's vectors of its messages.
- **Its own files:** those no other chat holds, nor a chat's or a person's picture, nor a picture staying as its
  original (and the originals of its pictures no picture staying has), with what was worked out from them (text
  read, speech, faces, their vectors). Each goes to the Recycle Bin; one kept inside media.sqlite is written out to
  it first (so it too can be restored); one on the other disk is deleted there, the NAS's own recycle bin keeping it
  when set up (D257), and left when the disk is away.
- **Kept:** the chat in the chat list (its row, picture, names), its settings (so it stays removed), the pages its
  links led to (shared with every message linking them), the item ids (never reused).

*Why:* removing stays undoable and deleting is its own decision, with the numbers in front of it; whatever is
deleted can come back (the archive's copy, the Recycle Bin). Rejected: deleting on Remove from kept (Q217's "c for
now"; a click too far), and deleting without a copy.

## D265 — A page's picture in a link preview is small, beside the text (2027-01-02)

The user, with six previews whose banners (1,200 × 630 pictures of the site's name) filled the card: "to the right".
Telegram asks most pages' pictures large (`show_large_media` on 7,676 of 11,069 previews with a photo in the archive),
so following it, as the card did, drew almost every banner across the card. Now a page's picture goes to the top
right beside the text, at most 160 × 120 pixels, a click opening it whole; its codec line and the text read in it
go under the text at full width. A video or a GIF stays as large as Telegram asks (it plays there), and so does a
**post's** picture through a mirror (FixupX's preview of a post, a thread's posts, FxEmbed's translations: the
picture is the post's own, not a banner). The user's own look (D263) still enlarges or hides them
(`[data-picture]`). *Why:* the banner says what the site's name above it says already; a picture worth seeing opens
on a click. Rejected: following Telegram's flag (the screenshots), and a preset left for the user to turn on (the
default is what most cards need).

## D264 — Download on demand, first for a message's Telegram files (2027-01-02)

The idea of Q305 ("ability to download on-demand"), the user's "делай". A file of a message Telegram still has but
kept does not (the chat's Files setting left it out, it waits for a sync, or it failed) says so on its card with a
**Download** beside it, and a message with several a **Download all N** in its foot. The click posts
`/api/files/download` {chat, message, files}; the files still missing become a `download` job
(`kept telegram download --file chat:message:file`), which **goes first**: started at once when Telegram's session is
free, whatever is queued, else at the front of the line (`Job.first`; a run holding the session is never stopped).
It downloads those files alone, whatever the chat's Files setting, and tells each message (`kept/files/stored`, the
bus of D262): an open chat page draws that card again, its files in place. The card's files carry their unique id as
`fetch` (card.placed; not `key`, which X's preview files have).
*Why:* the setting that leaves a chat's big files out is right for the chat and wrong for the one file wanted now.
Rejected: changing the chat's setting for one file (it would fetch them all); waiting for the next sync (hours with
syncs queued). Left (30-TODO): the linked videos past Tube's limits, and the pages deeper than Settings > Links
follows.

## D263 — Your own look: CSS rules by selector, typical ones to start from (2027-01-01)

Q317 "b" (CSS per kind, "typical settings written in from the start"), Q318 ("better by CSS selectors"). Settings >
Viewer > Your own look (`viewer.styles`): a list of rules, each a name, a selector, its CSS (nested rules with `&`)
and on or off; "Add a typical rule" offers five ready ones (a preview's pictures small beside the text, no pictures,
one site's previews without pictures, a description cut at three lines, linked posts not shown). Served as
`/api/styles.css`, linked after viewer.css on every page; checked when saved (a selector and CSS, braces paired, no
`<`), so a wrong rule only changes the look. What selectors aim at: a link preview says its site and whether
Telegram shows its picture large or small (`data-site`, `data-picture`), and each part a module draws on a card is
named (`[data-part="capture:post"]`, an element with no box of its own).
*Why:* a kind is what a selector names, so a selector covers the kinds and anything finer (one site, a module's
part) without a list kept in step with the modules. Rejected: a choice per kind (as is, small, hidden: the user
chose the generic field); one user.css file (no typical rules to start from, edited outside kept).

## D262 — An event bus: what changed, told once, every open page following (2027-01-01)

Q315 (SQLite), Q316 "a" (Server-Sent Events; WebSockets answered no). The user, after dragging a chat into Hidden
chats: "the archived isn't increased", then "похоже счетчикам тоже нужна шина событий".
- **In a process:** plugpoints' `Events`, as OSGi's Event Admin (its D011): a topic (`kept/chat/changed`) and its
  properties, handlers by topic pattern (`kept/chat/*`), the modules' own as services named `event.handler`.
- **Between processes:** `core/events.py`. `events.post(topic, **properties)` writes a row of
  `scratch/events.sqlite` once the change is committed (the caller's: never inside its transaction), opening the
  file for each event (events are rare; a connection kept open held the data folder). serve's reader looks four
  times a second (`PRAGMA data_version`: anyone wrote?, nothing read otherwise), hands what is new to `Events`, and
  trims what is older than an hour. Numbers are never given twice (AUTOINCREMENT).
- **To the pages:** `/api/events`, Server-Sent Events (`viewer/live.py`): what serve's reader hands on; a page
  coming back names its last event (Last-Event-ID, or `?since=`) and gets what it missed, or a gap when those are
  trimmed (it reads everything again). In the browser (`@kept/events.js`, `on(topics, fn)`): one stream per
  browser, held by the tab holding the Web Lock `kept-events` and passed to the others by a BroadcastChannel (a
  browser opens at most six connections to one site); a burst calls a listener once.
- **Told now:** `kept/chat/changed` {chat, what} (the main page's ★, hide and order; a chat's settings; removed from
  kept or kept again; `kept chats set|star|unstar|keep|move`, by their `tells`), `kept/run/started` {run, job},
  `kept/run/ended` {run, exit_code}. **Heard now:** the status bar (its totals at once), the main page (both
  lists' counts, not while a chat is dragged), All your chats, Jobs, Statistics' numbers by chat.
- **Not yet:** a run's progress (its bars still poll every 2 s while it runs), the settings and model states, the
  other disk coming back (30-TODO, the event bus).
*Why:* the state is in the archive, and each page read it once; only a tell says when to read again. Rejected:
a file of JSON lines tailed by serve (several jobs appending at once interleave on Windows, and a half-written line
is read); the archive itself (a sync holds its write lock for long: every event would wait for it); a local HTTP
call to serve (a job run without serve would lose its events, and each job would need serve's address and token);
WebSockets (the page only listens, the standard library has none, and Server-Sent Events come back by themselves
naming their last event).

## D261 — Statistics: what kept holds, what is left, where it lies, what it saved (2027-01-01)

Q303 "a" and the user's two additions (30-TODO): the Status page (`/status`) becomes Statistics, a menu item of its
own (📊), its per-chat table kept at the bottom. Sections: **what kept holds** (each source's chats, messages,
versions, pictures, videos, files and bytes; what was made from them: each kind of projection by producer, link
pages, vectors, faces), **what is left** (the Doctor's last count with its time, each kind with its count or why it
waits, linking the Doctor page), **where the files are** (this PC and each other disk: files, bytes, the disk's
free space; an away share is said, never asked), **saved by deduplication** (the bytes not stored twice: each file
held by more than one message saves its size for each further one; how many files, further messages, files in more
than one chat), **storage** (each level, each database file with its -wal, the search queries', Compare's and the
viewer's cache included). store/statistics.py; `/api/statistics`. What a module made it counts itself, through its `statistics-counts` service (the vectors, the faces): only a module reads its own tables (Q117).

Two kinds of numbers. Live, at each request: the sources (from the status numbers, cached by the change counters),
the places (the media's indexes: `media_here`, `media_by_place`), the levels and files, the Doctor's report. Counted
in the background into `scratch/statistics.json` with its time: the media's rows by storage (0.4 s), the projections
by kind (0.3 s), deduplication (1.2 to 1.7 s) on the user's archive; again on the page's Recount (POST, the page's
token) or when the count is an hour old, one count at a time, a failure logged and said on the page.

*Why:* the page answers at once (87-SLOW-PLACES' 100 ms) and says how old its slow figures are, as the Doctor does;
the user sees the whole of kept on one page. Rejected: every figure at each request (about 4 s a page); a count
kept fresh by a timer whether anyone looks or not.

## D260 — Backup: the precious levels in one mirror folder, brought up to date in place (2027-01-01)

45-TRANSLATION step 5b.4 (Q300 "a": one mirror folder in Settings, updated in place; Q301 "a": on demand plus an
optional schedule, off by default). The module `extensions/backup`: Settings > Backup (the folder; Crucial, Media and
Costly to redo, each on or off, all on at first), the job Back up (`kept backup run`) and `kept backup status`, and a
line on This PC (when the mirror was last brought up to date, what changed since).

- **What:** crucial (the archive, settings, the secret store sealed as it is, kept's record, the relink and copies
  logs), media (media.sqlite and the stored files on this PC), costly (projections, vectors, faces), laid out under
  the mirror as under the data folder, the test servers' data under `test\` as there. Never Telegram's login
  (`crucial/telegram/`, Q85: a copy logs in as the user; after a restore the user logs in again), nor the
  rebuildable, downloadable or scratch levels; the stored files on the other disk are that disk's to back up (said
  and counted).
- **How:** a database by SQLite's backup in one step (one snapshot: in parts, another connection's write between two
  parts started it again, and media.sqlite never finished while the move wrote it) into a `.tmp` beside its copy,
  then put in place whole, consistent while kept runs, its bytes said from the copy's size each second; one whose file and `-wal` kept their size and time since its last copy is not copied again. A stored file
  when the mirror lacks it or holds another size, hashed as it is copied and kept only when the hash is its name's (a
  file damaged here is said, never copied over a good one). Files kept holds no longer stay in the mirror, counted.
  `kept-backup.json` says when each database was copied and the run ended; a README says how to restore. The mirror
  may not be the data folder, inside it or around it. Progress by bytes, a big database's pages as they go.
- **When:** the Jobs page's schedule, as any job's: no second mechanism for one job (85-BUG-PATTERNS 7b).

*Why:* the user's backup levels (Q296) made a copy by what losing it costs; a mirror updated in place stays one folder
to copy further or look into, and a new stored file is copied once. Rejected: dated copies each run (hundreds of GB
again and again), a schedule setting of its own (the scheduler already runs any job every N minutes), copying the
login (Q85), copying the files on the other disk back through this PC.

## D259 — The vectors and the faces in files of their own in the costly level (2027-01-01)

45-TRANSLATION step 5b.3 (Q296's levels, D254): the search index's vectors and the faces found in the pictures are
days of the graphics card, not rebuildable in minutes, and derived.sqlite was both. A module's tables may now live in
a file of its own in `costly/` (`registry.Tables.file`), attached under its name without `.sqlite` beside the media,
derived.sqlite and the projections (a reader only when it exists, mapped into memory like the others), its tables made
when the file is new or lost (`archive._ensure_own`). Search by meaning has `costly/vectors.sqlite` (`vector_docs`,
the vec1 table `vector_index`, `vector_index_trained`); People `costly/people.sqlite` (`faces`, `faces_read`,
`faces_meta`). The queries name the tables alone, as the projections' do. Training the buckets opens its own file
alone.

**Archive 66** moves them: plain tables with their indexes and rows; the vec1 table made empty in the new file, then
its shadow tables (the vectors, the buckets, the trained model) copied row for row, so nothing is trained again, then
the old one dropped; derived.sqlite made smaller afterwards (`upgrade._compact`, now for it too). vec1 made inside a
transaction refuses the first write to its tables ("SQL logic error", the whole transaction undone): it is made on
its own first. Without vec1.dll the vectors stay in derived.sqlite and are made again. On a copy of the user's data
(2027-01-01): 479,094 vectors, 23,827 faces of 74,859 pictures looked at, 75 s; derived.sqlite 2.84 -> 0.45 GB,
vectors.sqlite 2.15 GB, people.sqlite 0.04 GB; seven stored vectors read back byte for byte and their 14 searches (the
nearest 16 buckets, and all 1,026) answered alike.

*Why:* a backup of the costly level (5b.4) now holds everything the graphics card made, and emptying or losing
derived.sqlite costs minutes again, not days. A file each, not both inside projections.sqlite: the two minutes of
training the buckets write the vectors' file alone, never the projections others write meanwhile. Rejected: keeping
them in derived.sqlite (D251: a lost derived.sqlite costs days); moving derived.sqlite whole to costly/ (the word
index and the facts beside them are rebuilt in minutes and would be backed up for nothing); training again after the
move (six minutes of the card and slower searches meanwhile, for state that can be copied exactly).

## D258 — Copies removed from Telegram once they are in a primary chat; kept keeps them collapsed (2027-01-01)

The user: many pictures saved more than once, along a chain (saved → a primary chat → published); "what went to the
primary becomes primary, and I want to clean everything except it right in Telegram; in kept's history it stays
collapsed"; "a new job next to relinking, run now and then; configurable, of course" (Q310–Q314). The Telegram
module's job *Remove copies* (`kept telegram copies`, sources/telegram/copies.py), shaped like relinking (D229):

- **Sets** (Settings > Copies in Telegram, `copies.sets`; the user: "there may be several groups of chats, presets"):
  each a name, its **primary** chat and the chats **to clean**. The primary is never touched, nor its own copies of
  one another (Q312 "a"); a chat may not be both. Typed on the command line too: a JSON list, chats by id or title.
- **Only over whole chats** (the user: "it may start only once every relevant chat is fully loaded"): every chat of
  the set complete in kept (`coverage.summary` complete: read to its first message, no gaps), else the run names
  those that are not and stops.
- **A copy** (Q311 "a", the card's "also in" rule, D235): a message of a chat to clean whose own files (a photo, a
  video, a document... not a sticker, not a file inside a link preview) are all stored and each held by a message of
  the primary chat, or a forward of a post the primary holds. Its own text may differ (`copies.text` "any", the
  default: the user, "the source chat's text may be raw thoughts split over several messages, the post joins them
  into one; kept keeps them collapsed, so removing them from Telegram is not frightening"); "same" keeps one whose
  own text differs. An album goes whole or not at all (Q313 "a", to be looked at on the real data). A message with a
  file not stored yet is not a copy.
- **Other chats** (the user: "also check the others and suggest removing the copies there if possible, but do not
  touch them by default"): the plan lists the copies found in chats outside the set, per chat, as suggestions; adding
  the chat to the set's chats to clean is what removes them.
- **plan** (the default, a dry run, the archive alone): `crucial/copies/plan.json`; per chat the count, a few samples
  each with its link in kept and its primary copy's. **apply** (`--apply`, `--limit N`): the plan exactly; for each
  message Telegram is asked first that it is still there and may be deleted, and that its primary copy is still
  there; then `deleteMessages`, for everyone where Telegram allows it (a channel of the user's: the only way), in
  batches of `copies.batch` (20) with `copies.pause_seconds` (30) between them, on top of the usual throttle and
  flood waits. Each removal appended at once to `crucial/copies/removed.jsonl` (chat, message, its primary copy, the
  set, when): there is no undo, the plan read first is the safeguard.
- **In kept** (Q314 "a"): a `deleted_by_cleanup` event (`is:deleted` finds it) naming the primary copy; the card in
  the chat's history starts collapsed and says "Removed from Telegram by kept as a copy: the copy in <primary> stays",
  linking there. The archived message and its files stay.

*Why:* the primary chat is where a thought ends up; the earlier copies only clutter Telegram, and kept keeps them
anyway. Rejected: cleaning every chat Telegram lets the user delete in (Q310 "b": private chats and groups too);
pictures that only look the same (Q311 "b", later: a near match is not the same picture); an undo (a deleted message
cannot be brought back, a re-sent one is a new message without its date).

## D257 — A guide inside kept for the other disk, each step checked as it is done (2027-01-01)

The user, after setting up the NAS step by step in a chat: "inside kept you should have a detailed guidace how to set
up external share". Settings > Data and models, "Stored files on another disk", opens a guide with a check beside
each step, run on a click and said in words (what passed, or what failed and what to do):

1. **A share on the NAS:** Synology's steps (Control Panel > Shared Folder > Create: on its volume, the Recycle Bin
   for administrators, the data checksum on Btrfs, no share encryption, compression off; read and write for the
   user), QNAP's, and any other's in general words. Its address as Windows sees it (`\\NAS\kept`).
2. **Reachable from this PC:** the check writes a small file there, reads it back and removes it; refused, it says to
   open the share in Explorer once and keep the credentials ("Remember my credentials"), as kept runs as this user.
3. **The check on the NAS itself (optional):** the SSH client (Windows' own, found or how to turn it on; another by
   its path), SSH on the NAS (Synology: Terminal & SNMP; DSM 7 lets administrators in only), a key for kept alone
   (the `ssh-keygen` line with the paths filled in), putting it there (the line filled with the user, address and
   port), the script that lets that key hash only the share's files and the `authorized_keys` prefix (both written
   out with the paths filled in, and the checks that the script and its folders are not writable by others), and the
   `~/.ssh/config` block (filled in, `LogLevel ERROR`). Its check writes a file to the share, has the NAS hash it over
   SSH and compares, then tries a command the key must refuse. Kept shows these texts to copy; it never edits
   `~/.ssh` or the NAS itself.
4. **Moving:** what moves (Q308), where downloads land (Q306), the speed cap; then the step starts, its progress on
   the step's bar.

*Why:* the setup took an hour in a chat, through a missing `ssh-keygen`, a placeholder host name, a non-default port,
an administrators-only SSH login and a script writable by everyone, each found only by trying; a checked step finds
each at once. Rejected: kept editing `~/.ssh` or the NAS (another program's and another machine's files: shown to
copy instead), and a page of instructions without checks (each mistake above would pass unnoticed until the move).

## D256 — The stored files move to another disk (a NAS) gradually, one checked file at a time (2027-01-01)

The user: "ok let's first design move files to the nas", "i want some setting or job to gradually move", "it's too big
and couldn't be moved instantly" (310 GB). Settings > Data and models, "Stored files on another disk": a folder
(`\\nas\kept`, `D:\kept-files`), empty by default; changing it moves nothing at once. A background step moves the
files there one at a time (laid out there as in the data folder, its subfolders kept: `media/files/<aa>/<bb>/`, `test/` for the test servers, never loose in the share, as the whole data folder may move there later: the user, "on nas we should not put directly into the folder", "expect it will later move as a whole there"), biggest first, at low priority and the background power level, an optional speed cap (none
by default): each copied as `.part`, checked, renamed into place, recorded in its media row as being there (so kept
never probes the NAS to find a file), then deleted here; stopped anywhere, the next run goes on. Emptying the setting
moves them back the same way. A file moves only once no step has work for it (Settings, "Move a file once its steps are done", on by default: a step reading it there reads it over the network, a video whole, as Whisper would); coming back it never waits. `kept otherdisk move [--limit N] [--all]` runs the move now, `kept otherdisk check` the guide's checks; any SSH client does (the setting's, the PATH's, Windows' own). Which files (Q308: "a, configurable"): every file stored beside the database (24,469,
310 GB), or those over a size, or videos only; media.sqlite and its small files, and every database, stay on this PC
(SQLite is not written on a share: WAL needs one machine, SMB's locks are not trusted). New downloads (Q306: "a
configurable") land here and the step moves them, or go straight there while it is reachable. The check before this
PC's copy is deleted (Q307, Q309: "a, configurable with b as a substitution"): the copy's SHA-256 worked out on the NAS
over SSH (`sha256sum` there: only the hash travels; the SSH client's path, the host as `~/.ssh/config` names it, and
the folder's path as the NAS sees it are settings; the user's own keys, kept stores no secret), else the copy read back
and hashed here. A health check job checks what is there: sizes only (quick), or every hash, on the NAS when SSH is set.
While the folder is unreachable the step is held (D245's look), nothing is marked failed or missing, the Doctor's
missing-file check skips it, a card says "on the NAS, not reachable now", and back home everything goes on gradually.
*Why:* 310 GB cannot move at once and the laptop must stay usable meanwhile; a file is in exactly one place at any
moment, recorded. Rejected: moving the data folder (today's move, at the next start, all at once), a database on the
share, probing both places for every file, and a check of sizes only before deleting (the laptop's copy is the only
one, and Telegram may have deleted the original).

## D255 — What kept fetches for a message is what the message itself links: one level, never deeper (2027-01-01)

The user, on a message linking two videos whose card showed nine downloaded: "how we get other?", then "it could go
to infinite deep hierarchy". Tube found YouTube's video ids anywhere in the message's stored JSON, so the links in
Telegram's preview of a video (its YouTube description, listing other channels' full videos) were fetched as if the
message linked them: 181 videos, 64.5 GB, on 64 messages, none linked by any message. Every fetcher now takes the
message's own links only (`items.links_of`: the address its preview is of, the links in its text and caption, a rich
message's), never a link found inside what it fetched: a preview's description, an article, a video's description, a
thread's posts. A page or video kept for a message may show its links; following them is a click, never a step.
How deep is a setting (the user: "we could configure how deep we download, by default only what's in the message
only"): Settings > Links, "How deep links are followed", `message` (default) or `previews` (also the links in its
link previews' descriptions), read by every fetcher through `items.followed_links`; nothing deeper is offered.
Tube's limits (Q304: "configurable by default no limit"): videos a message may have and the longest video, 0
for none; a video left out for its length is asked again once the limit grows past it. The 181 videos are removed
by archive 64 (Q305: "a"); downloading on demand is an idea for later (30-TODO).
*Why:* each fetched thing names more, so a depth of two is already unbounded, and the disk filled to the floor this
way. Rejected: a limit of videos per message or a length limit as the fix (Q304 holds them as their own question:
they bound a message that links many videos itself, not this), and links one level down when the message has none
(still unbounded across a chain of forwards and previews).

## D254 — The data folder laid out by level: crucial, media, costly, rebuildable, downloadable, scratch (2027-01-01)

The user's backup levels (Q296), as six flat folders (Q302: "a"): `crucial/` (the archive, the record `kept.json`,
settings, the secret store, the login, the relink log), `media/` (media.sqlite, the stored files in `files/`),
`costly/` (days of the graphics card: `projections.sqlite`, attached as `costly`, holding texts, projections and
their history since archive 62; `vectors.sqlite` and `people.sqlite` since archive 66, D259), `rebuildable/` (derived.sqlite,
the search caches, Compare's), `downloadable/` (models, tools), `scratch/` (temp files, live state, logs, the viewer's
cache, Telegram's downloads, the copies before upgrades). `config` has a function a level, `LEVELS` most precious
first; Settings > Data and models shows each level's size and what losing it costs; the tray's and the menu's folder
is the data folder, which holds them all. An old layout is moved once by `transitional/folders_levels.py` when kept
starts (`upgrade.prepare_folders`), before a data-folder move, the log or anything else opens the data: renames on
one disk, the archive first, so a kept still running (its run files, or the archive held open) refuses the move with
nothing moved; anything else `backup/` held goes to `crucial/`. `kept upgrade --check` shows the move alone and
changes nothing. The login stays in `crucial/` and is still never copied (Q80, Q85): `kept backup` copies `crucial/`
without it.
*Why:* a folder says at a glance what it costs to lose, and a backup chooses levels, not files. Rejected: the levels
inside the two old folders (`backup/{crucial,media,costly}`, Q302 b: a level one folder deeper, the names repeated),
and levels as a listing over the old folders (the README's "copy this folder" would no longer be true of any folder);
the relink log in `media/`, as Q302's sketch had it (it holds the old texts needed to undo edits: crucial).

## D253 — The same post found in several chats is one search result, its oldest copy, the others folded under it (2026-12-30)

The user, on a search showing an original and its forward one under the other: "there are could be several messages
redirected from different chats, show only one and remaining as collapsed aslo in section", then "show the first one,
or the oldest one". Results that are the same post (a forward and its original, or forwards of one post: the same
origin in the facts, `origin_chat`, `origin_post`) are grouped over the whole result list before it is paged: one
result at the place of its best-ranked copy, shown as its oldest copy, the others in a folded "Also in N more chats:
<names>" under it, each with its card. The count is of results so grouped. A filter that matches one copy only
(`in:chat`) shows that one alone.
*Why:* the same text, picture and preview twice in a row says nothing new (30-TODO's "Copies joined in search results",
2026-12-21). Rejected: the best-ranked copy shown first (the user: the oldest), and copies dropped from the results
(the card's "also in" names them already, but a copy's own chat and replies are worth a click).

## D252 — Link captures onto projections: the answers become the page's (or item's) projections, the log stays (2026-12-30)

Q297 ("a and b let's do all for consistency"): every kind of link capture moves, one a commit (45-TRANSLATION step
5c). How:
- **A page is a resource** (`page`, its cleaned URL: core/urls.clean_url, the address Telegram is asked about); a
  message's pages are its links. Telegram's preview, a mirror's, an Instant View article, a thread, captions, a video,
  FxEmbed's translation are the page's projections by their producers; X's items, linked messages and stories their
  item's; Telegram's voice transcript the voice file's `speech`.
- **`link_captures` stays the log of attempts** (who asked, for which message, when, ok, unavailable or error), as the
  status line's counts, the retries by day (TRIES), the changes' triggers and the Doctor read it; its answer (`raw`)
  moves to the projection.
- **Every card linking a page shows its answer:** captures are asked once per URL already (`captures.settled`), but
  the answer sat on the first message's row, so a second message linking the same page showed none.
- **A page's files are found by their file id**, whichever message downloaded them (Telegram's ids are unique across
  chats; the media store is by content): no table of a page's files.
- **A projection's earlier answers are kept apart** (`projection_history`): an article looked at again keeps every
  version (Q133); a translation made again keeps the first.
*Why:* one store for what was learned about a resource, once per resource, whichever message or chat it came through.
Rejected: the log itself made per page (its per-message counts and triggers are what the status line and the chats'
change counters read), and a page's files kept apart (a second copy of what message_files says).

## D251 — The search index's vectors stay a rebuildable index in derived.sqlite, their bookkeeping beside them (2026-12-30)

Q295 "a": the vectors (472,678 on the user's archive, a vec1 index, most of derived.sqlite's 2.8 GB) and what says
which text each embeds by which model (`vector_docs`) stay in derived.sqlite, as the data model's "rebuildable indexes
over them stay in derived.sqlite" says; they embed what the modules' `documents` give, read from the projections
(text in pictures, descriptions, speech: D249, D250). Step 5 ends here.
*Why:* backups stay small (the archive and each backup copy would grow by about 2.5 GB), and the vectors are an index
over texts kept elsewhere. Rejected: their bookkeeping as a projection `embedding` in the archive, as Q295's "a"
first said: after derived.sqlite is lost or made again it would say "embedded" of texts no vector holds, and nothing
would embed them again; and the vectors themselves in the archive (b).

## D250 — What is said in videos and voice messages is a projection of their files (2026-12-30)

45-TRANSLATION step 5, its second module. Each transcript Whisper hears is the file's `speech` projection by that engine
(strength 1, the only producer; its version the model, so a newer model hears it again), its text among the texts
with the language heard (`projections.languages_of` gives it back to the card); a file with nothing said is still
heard (`ok`, ""). They move from the rebuildable derived.sqlite (`media_speech`, dropped) into archive.sqlite, backed
up: schema 50 carries the user's 13,909 transcripts with their dates. Telegram's own transcript of a voice message
stays the message's.
*Why:* one store for what a producer made of a resource (D236), and transcripts that take days kept in the
backed-up file. Rejected: a projection's value holding the language beside the text as JSON (every reader would
parse it, and the text would no longer be a text resource of its own).

## D249 — Text in pictures and descriptions are projections of their files, Settings' engine order their strength (2026-12-30)

45-TRANSLATION step 5, its first module (Q293: "a"). Each engine's reading of a picture or a video's frames is the
file's `ocr` projection by that engine (its version: the engine's, and for a video how its frames were picked), its
text among the texts with the language it was read as; a picture read with no text is still a reading (`ok`, ""),
as D090 counts it. A vision model's description is the file's `description` projection. An engine's strength is
Settings' engine order, read when it is used (`ocr.producer`, `readings.stronger`): an engine leaves a picture alone
that a better one has read, and reordering the engines reads nothing again but changes which reading shows. They move
from the rebuildable derived.sqlite (`media_text`, `media_description`, dropped) into archive.sqlite, backed up:
schema 49 carries the user's 48,484 readings and 37,119 descriptions with their dates.
*Why:* one store for what a producer made of a resource (D236), and readings that take days of the graphics card
kept in the backed-up file. Rejected: a fixed strength (Q293 "b": the user's order would only pick which engines
run), and every engine reading every picture (Q293 "c": Windows read 2,913 pictures the 4B model had read).

## D248 — A circle held by something other than its turn is drawn apart: amber, with "!" (2026-12-30)

The user: "if the job is blocked i want you to render bubble differently so you can see that it has a job but
something prevents it and it's not contention await with other job". Three looks for a stage that is not running:
**off** (crossed out: the user switched it off, a `setting` or `chat` condition), **held** (a solid amber ring with "!",
its name and what is left in amber: something else holds its work, a `here` condition or a missing service: the
disk's floor, a model not downloaded, the secret store locked), **waiting its turn** (dashed and grey, its tip
"waits its turn": another job's card or lock, another track's chats; was "blocked"). A Stage has `held` beside `off`
(`components.held`); the run's plan records held stages apart (`progress.HELD`), shown so unless running.
*Why:* one dashed look said both "behind another job" and "cannot go on until you act", so a full disk or a locked
store looked like patience. Rejected: crossing held stages out like off ones (it reads as switched off, and hides that
work waits).

## D247 — Downloads keep a floor of free space on the data folder's disk (2026-12-30)

Q294 ("for now just 1"): [throttle] min_free_gb, 50 GB by default (Settings, Pace and limits: Keep free on the data
folder's disk; 0: none). Before each Telegram file (twice its size: TDLib's copy, then the store's), each X picture or
video, each linked video and each model file, `core/space.py` says whether it fits above the floor; one that does not
waits, never failed, and comes once space is freed. Telegram's download loop stops for the run ("Downloads wait:
48.3 GB free on C:, 50.0 GB kept free"); Tube passes the room left (halved: the video and sound, then the MP4) as
yt-dlp's --max-filesize, a bigger video kept as nothing and asked again, and starts none with under 1 GB of room;
X's media wait; a model's download refuses. The Files and Tube circles are held (D248); the Doctor says ahead how far
what waits is short ("41 GB waits, 56 GB free: 35 GB short of keeping 50 GB free"). Sizes in decimal gigabytes, as
units.size shows them. The other limits asked (the biggest file, the longest video, a total per source) are
proposals (30-TODO).
*Why:* the user's disk had 56 GB free while gigabytes of files and videos waited: nothing stopped kept from filling it.
Rejected for now: the three further limits (Q294, "later you can implement remaining 3").

## D246 — X's own translations (Grok) are a producer of translations, kept as projections (2026-12-30)

45-TRANSLATION step 4: the X module publishes the producer `grok` (strength 3, the strongest), and its step
`x-translations` (and a liked post's preview, asked with `?lang=`) keeps each FxEmbed answer as a projection of the
post's text (the text its card shows): a translation with from what and by whom (the tab's tip), or none
(`unavailable`, never asked again), an error asked again a day later. The Translation module draws every producer's
tab ("🇷🇺 Russian · Grok", "🇷🇺 Russian · this PC", the strongest first) and indexes them in `translation`; X's
`captions` column and its own tabs (`capture-parts`) no longer carry translations, and the quick pass's exclusion of
Grok's posts is the projections' rule (a stronger producer's translation). Schema 48 makes the 1.3.0 captures
projections (their dates kept; an error dropped, asked again) and leaves the captures as FxEmbed's record; the word
index of the posts translated is made again once (INDEX_TEXT 3). FxEmbed's translations of x.com links inside Telegram
messages (D040) stay as they are (45-TRANSLATION).
*Why:* one place for a text's translations, whoever made them: the same post liked twice is asked once, this PC's
models skip what Grok translated, and one tab and one column serve both. Rejected: keeping Grok's captures beside the
projections, read by two codes (the exclusion in the quick pass, two kinds of tab).

## D245 — Work the user asks for goes first on the graphics card (2026-12-30)

Q292 "a": a step marked `asked` (today an article's Translate button, `kept translate article`) takes its lease
before every waiter, whatever its rank or the length of its work, and a holder not asked for gives its card up after
its current batch while such work waits, its turn (D194) not over; it queues again behind it.
*Why:* the user's first article (7 texts, translated in 37 s) waited 26 minutes for the card: Whisper's turn, then
the search index's vectors, ahead in the queue (D176). Rejected: only short asked work first (b), and queueing as
the background steps do (c).

## D244 — `is:translated` reads which kinds of text each message has in the word index (2026-12-30)

A translation is kept per text (D236), not per message: the only per-message trace is the word index's `translation`
column. derived.sqlite's `message_text_kinds` (kind, chat, message) says which columns beside `text` hold words of a
message (ocr, transcript, captions, translation): written with its row of the index, made and filled from the index
once in a derived.sqlite made before it (0.5 s for 419,000 messages). The tag "🌐 translated" (`is:translated`) reads
it, as `is:` tags read the facts. Grok's translations count once Grok is a producer (45-TRANSLATION, step 4).
*Why:* rejected: the tag reading the index's column (a scan of every row, 0.5 s, on each chat page's tag counts),
and a column in the facts (the facts table made again from every message on a new column).

## D243 — A thread reader's "About author" is folded on an article's page (2026-12-30)

The user, on a screenshot of an article's end: "can we do something with this instaview preview? e.g. make it
collapsible. it annoying, irrelevant mostly and eats up space". 2,271 of the user's 5,445 articles end with it, Telegram's
thread reader template: a header "About author", then a 400 px photo, the name, the bio, the counts, a link (its last 7
or 8 blocks). From that header to the end of the article, one folded line "About author" (a `<details>`, its divider
dropped, its photo 120 px wide when opened), on /iv/N and in a rich message.
*Why:* rejected: dropping it (the bio says who wrote the thread, sometimes wanted) and only a smaller photo (it still
takes half a screen).

## D242 — Instant View articles are translated when asked, all of them only when Settings say so (2026-12-30)

Q291: "configurable but c for now, later when we have a bigger model we could switch to full translation". Settings >
Translation > *Articles*: **When asked** (the default): an article's page (/iv/N) has a **Translate** button, the job
`translate-article` (`kept translate article --capture N`), the translation step alone on the runner for that
article's texts, taking its turn on the graphics card. **All**: every article joins the background run's translation
as a pass of its own after every chat's messages and link previews (a step's `pass_of`, before the home page's chat
order). The unit is each text the page shows (a paragraph, a heading, a list item, a caption, a cell; code is not), so
a paragraph met in two articles is translated once; the page's tab "🇷🇺 Russian · this PC" shows each in its place,
in plain words (its links and bold lost), and says how many are done while some are left. Not in the word index, as
the articles' own words are not.
*Why:* the user's 5,020 articles hold 51,700 texts not in Russian, 10.2 million characters, more than every message
(7.6 million): about 50 to 85 hours of the card at the 4B model's pace, shared with text in pictures. Rejected: all
of them after the messages (a), for now: days of the card for articles mostly never opened; and chat by chat (b): a
top chat's articles holding every other chat's messages back for days.

## D241 — Translation on this PC takes turns with text in pictures on the graphics card (2026-12-30)

Q289 "a": the translation step's rank is 1, text in pictures' and faces', no longer 2 (D176). Of two steps of the same
rank, neither waits for the other's work to end: each keeps the card for its turn ([background] card_turn_minutes,
D194) and gives it up while the other waits, so both move on, each at about half its pace. It still waits out the
background run's Telegram passes (`after_sources`), and X's Grok translations stay last (rank 2).
*Why:* text in pictures had ~47k pictures left at about 4 a minute (~200 h): last in rank, translation would have
waited all that time. Rejected: last (b), and before text in pictures (c), which would stop its ~200 h for translation's
~50.

## D240 — A new module's column of the word index is added empty, the others carried over (2026-12-29)

The translation's column `translation` made the first start of the new build rebuild the word index from every
message, as any change of its columns did: 33 minutes on the real archive, kept unusable meanwhile. When the columns
are only added and each new kind's module says it has no text yet (its service `holds-message-texts`; a module that
does not say may have some), the index is made with the new columns and filled from the old one by copying its words
(`_add_empty_search_columns`): 32 seconds on that archive. A column removed or a module that may have texts still
rebuilds from every message.
*Why:* a module new to the build has nothing to index yet, and copying the index is SQLite's work alone. Rejected:
putting translations in an existing column (`seen:translation` would be lost); rebuilding in the background (a search
meanwhile would find nothing).

## D239 — Components and conditions: satisfied, unsatisfied or failed, and why (2026-12-29)

Q288 ("a"), after OSGi's Declarative Services and Conditions as iPOPO builds them (plugpoints' 30-OSGI). Five modules
said "cannot run, because" by hand, two or three times each (a circle's `off`, the Doctor's `_cannot_run`, the step
factory); now `core/components.py` says it once:
- **A condition** is a service `condition` with the property `osgi.condition.id`: its value checks it, `(settings,
  the chat's own settings or None) -> why it does not hold, or ""`. Its **kind** says whose it is: `setting` (the user
  turned it off: no fault), `here` (this PC cannot: the models are missing, a file is not there), `chat` (off in this
  chat's settings). The condition `true` always holds.
- **A component** (contributed to `kept.components`) is one kind of work, as a circle is (Q285): its conditions,
  the services it requires, the services it provides while satisfied, its step, its Doctor line.
- **Its state:** `satisfied`; `unsatisfied`, with each unmet requirement as plain data (a condition and why; a
  service, and **the chase**: who would provide it and in which state, so "nobody provides it" is told from "its
  provider waits for something else"); `failed` (iPOPO's ERRONEOUS): its step stopped with an error, kept in
  `rebuildable/failures.json` with when, until the step runs again without one.
- **Read by** the circles (`components.off(name)` as a Stage's `off`: the first unmet reason, or the failure) and the
  Doctor (a component on in Settings whose `here` condition fails, or that failed, and whose step is not running), in
  place of each module's own; the health lines keep their details for now.
Built: Tube, text in pictures, Whisper (videos and voice messages as two components), search by meaning and finding
people; the point `kept.doctor` is gone. A `here` condition asks the module's engine whether it can run with
`components.quietly`, so the engine's own "cannot run" warning is not logged for every circle drawn. A circle now also
says when its engine cannot run here (before, only that it was off).
*Why:* one place per reason, the same words on the circle and in the Doctor; a stopped step's error was seen only in
its run's log. Rejected: decorators with injection, iPOPO's form (the manifest's data reads in one place, and a static
build needs no rebinding); a failure kept in the archive (it is the state of this PC's runs, rebuildable).

## D238 — kept's modules on plugpoints' OSGi model: Services, the dataflow as capabilities (2026-12-29)

Q286-Q287, plugpoints' D008. Every module's services are `registry.Service(...)` (61 of them, in 7 modules); code
that read a module's `services` dict directly asks `registry.published(module, name)`. `registry.Plugin` is kept's
subclass of plugpoints' Plugin: its Dataflow read as capabilities and requirements, so the registry answers with
OSGi's machinery:
- `produces` → `kept.data` capabilities (`type`); `accepts` → optional, multiple requirements by the type's family
  as an OSGi filter (`registry.family("file:image")` = `(|(type=file:image*)(type=file:))`, what `matches` meant);
- `publishes` → `kept.feature` capabilities (`name`), found by `dataflow.publishing` as providers;
- `consumes` → optional `kept.resource` requirements: it always meant the resources a module's work takes (`gpu`,
  `net:<host>`, the runner's limits), never services, and is documented so.
Two tests stand for OSGi's resolver: the build has no unmet mandatory requirement and no circle; every service the
code asks for by name (`registry.service`, `services`, `ask`) has a provider in `osgi.service`.
*Why:* the matching, the "who provides" and the checks were kept's own code; plugpoints now has them, by OSGi's names.
Rejected: changing every module's Dataflow to Capability and Requirement literals (the Dataflow is shorter to write
and reads as kept's own vocabulary); reading `consumes` as services (it is not what any module wrote there).

## D237 — Translation: a module of its own, the quick pass on this PC, then Grok's (spec, 2026-12-29)

Q276-Q281: every text not in a language of *Translation tabs* (X posts and likes, Telegram messages, link previews,
Instant View articles) translated by producers ranked by strength: Qwen3.5-0.8B (1), Qwen3.5-4B (2, the default), X's
Grok through FxEmbed (3, X posts only). The quick pass first, then Grok's, gradually; a producer skips a text a
producer at least as strong has translated; both kept, shown as tabs ("Russian · this PC", "Russian · Grok"). Two
circles, "🌐 Translate" (the graphics card) and "Grok" (FxEmbed), each saying why it waits (Q285), last in rank (D176). One llama-server per model, shared with text in pictures. A word index
column `translation`. The plan in [45-TRANSLATION](../10-product/45-TRANSLATION.md).
*Why:* FxEmbed had no translation for about 13,700 of the posts it answered, and nothing translated Telegram's texts;
the models are on this PC already. Rejected: translating locally only (Grok's is better where it exists), FxEmbed
only (most posts get none), a second copy of the 4B model for translation (it does not fit beside the first).

## D236 — Resources and their projections (2026-12-29)

The user: "что-то типа ресурса или записи и проекций" (Q283: "a", Q284: "a"). An item, a file, a page, a text are
resources; what a producer makes of one is a projection (kind, language, producer, strength, version, status,
value), kept per resource, so a text met in five chats is translated once. A producer skips a resource that has a
projection of its kind at least as strong. The store is in archive.sqlite (backed up: projections cost hours of the
graphics card). Built step by step: the store and translation first, then text in pictures, speech, vectors, link
captures last ([30-DATA-MODEL](../20-technical/30-DATA-MODEL.md), the draft's documents and annotations named as
projections). No change to plugpoints: it holds points and plug-ins only; resources and projections are kept's.
Built, step 1 (2026-12-29): `store/projections.py` with the tables `texts` and `projections` (schema 47); a producer
is a `Producer(kind, name, strength, version, takes)` published as a plugpoints `Service` ranked by its strength
under `projection-producer`, so `producers(kind)` gives them strongest first; `left()` and `keep()` follow the rule.
*Why:* each enrichment kept its own table, key and rule for when to make it again (media_text, media_speech,
vector_docs, link_captures), and a text inside a preview or an article had no identity to attach a translation to.
Rejected: translation keyed by message (an article translated again in every message that links it); moving every
module at once (Q283 b).

## D235 — A card says where else its post is kept: "also in" (2026-12-29)

Q274: "a" (everywhere). Copies within a chat are joined (D028); across chats a card's head now says "⇄ also in
<chat> #N" (three named, the rest counted), linking each, when another chat holds:
- another forward of the same post, or, on the post itself, a forward of it (the facts' new `origin_post`, indexed
  with `origin_chat` in derived.sqlite);
- the same picture or file (its stored bytes: schema 46's index on message_files.sha256) under the same own text:
  a deleted draft's published copy (D233), a re-upload.
Not a sticker, nor a file inside a link preview or an article (anyone's), nor the original itself when the card is a
forward of it (it has "original in"). A page's cards are looked up together, a few statements a page: the timeline
and the search draw theirs a chat or a hit at a time, so the page computes them once.
*Why:* the post is the thing; which chats hold it is what the user asked to see ("связать их между собой"). Rejected:
pairs of chats named in their settings (Q274 b), imported messages only (c); the same text alone (a short phrase is
anyone's).

## D234 — Copies kept: the last two (2026-12-29)

The user, on 18 GB of old copies (Q273): "давай пропишем что храним не более двух последних версий". The archive's
copies before upgrades (rebuildable/before-upgrade) are the last two, no longer three, and a removed copy's `-shm`
and `-wal` go with it (six were left behind); the build keeps the last two zips in dist/ (115 had piled up, 7.2 GB;
a release is on GitHub).
Work folders a stopped run left in rebuildable/temp (6.2 GB in two weeks; a step removes its own only when it ends)
go at `kept serve`'s start once untouched for a day (Q275: "да все три").
*Why:* the newest copy undoes the last upgrade, the one before it the upgrade before that; older ones were never used.
Rejected: keeping three (the user's number is two).

## D233 — A Telegram Desktop export adds the messages the archive lacks, marked deleted and imported (2026-12-29)

The user, on an HTML export of a channel holding 138 messages the archive lacks (Q271): "if the messages are missing,
add them with two marks, deleted and imported from an export… the messages must not be duplicated" (in Russian).
`kept telegram import EXPORT [--chat CHAT] [--dry-run]` reads an export (`sources/telegram/exports.py`: JSON, HTML, a
folder or a .zip) and adds to its chat each message the archive does not hold:
- **Which chat:** a JSON export names it; an HTML one only by its title, so the archived chat with exactly that
  title, else `--chat`.
- **Never twice:** a message is matched by its number in the chat (TDLib's id, the export's shifted by 20): one the
  archive holds (synced, restored or imported before) is left as it is, so the same export again adds nothing and an
  interrupted import goes on where it stopped (each message all or nothing, a commit every 100). A message without a
  number (notes that do not give it) is left out, said.
- **As a Telegram message:** the export's text and entities, its file as the content (photo, video, document…),
  the reply, the forward (from an archived chat of that title, else by the name alone), the channel as its sender;
  the version's source `export`, and the raw record names the export (`@export`: its folder or file, format, made).
- **Its files** go into the media store (each content once) as stored files of the message, `export:<SHA-256>`.
- **Marked deleted** (`is:deleted`, an event naming the export) when the archive's sync went through its number and
  did not find it; a number no sync reached is only imported: a later sync adds Telegram's own version.
- **A forward's original post** (Q272: "a"): HTML names only the channel and the original's time. Where the archive
  holds one post that fits (the channel's own, or another forward of it, as the published copy of a deleted draft),
  by the same channel and time and then the same picture (by content) or text, its number completes the forward, so
  the card links the original. Completed in place: the version is kept's own reading of the export, and a second
  one would read as an edit. Each import does it for the chat's imported forwards still without a number.
- **Marked imported:** `is:imported` (📦 from an export), an event `imported` naming the export (shown on the
  message's page). Not the versions' source: the tag counts would read every version of the chat (+13% in the speed
  test).
*Why:* the archive's own row key keeps one copy whatever the order (sync, then export, or the reverse); a deletion is
said only where the sync's coverage shows it. Rejected: an export's message beside a synced one as its earlier version
(the user: only the missing ones); marking every imported message deleted (one outside the coverage may still be in
Telegram).

## D232 — Linked videos from any site yt-dlp takes, listed in settings; the module is Tube (2026-12-29)

The user, on a card linking two Rutube videos: "can yt-dlp download from rutube?" (Q270: "b and probably rename
youtube bubble just to tube"). D202's step now fetches the videos of every site in a list:
- **Settings > Tube videos > Sites** (`youtube.sites`): hosts, `youtube.com, rutube.ru` at first. A link counts when
  its host is a listed one or below it (`www.`, `m.`); `youtube.com` stands for all of YouTube's addresses
  (`youtu.be`, `youtube-nocookie.com`). Emptied, the list falls back to the default.
- **Each video once:** YouTube's by its id, as before; another site's by its link without share trackers and fragment
  (`https://`, the host without `www.` and `m.`). A site's bare address (no path) is not asked.
- **A link that is not one video** (a channel, a playlist): yt-dlp stops at its first entry
  (`--break-match-filters !playlist_index`) and the answer is `unavailable`: never asked again.
- **What is kept:** YouTube's as before (capture kind `youtube`, file `youtube:<id>`, role `youtube.video`); another
  site's as capture kind `tube`, file `tube:<the first 16 hex of the link's SHA-256>`, role `tube.video`. The card
  names the site as yt-dlp does (Rutube).
- **Pace:** one limit for every site, `net:tube` (was `net:youtube.com`): one video at a time, 30 s between two
  starts.
- **Names:** the module is `extensions/tube`, its circle "Tube", its settings section and chat setting "Tube
  videos". The stored names stay: the settings section `[youtube]`, the chat setting `youtube`, YouTube's captures and
  files.
*Why:* yt-dlp already knows the sites (1,800 extractors); a list keeps what is fetched the user's choice. Rejected: a
module per site (the same step three times); every link handed to yt-dlp (its generic extractor tries any page, so
each article would be fetched once more); renaming the stored names (an upgrade of every archive and settings file
for nothing visible).

## D231 — Pictures: folders moved into kept, then Karakeep (spec, 2026-12-28)

The user: "i have folders and want to be able to search in it", "first load from folders, preserving timeline and
then uploading missing from karakeep"; Q258-Q268. [40-PICTURES](../10-product/40-PICTURES.md): the folders' files are
copied into kept by SHA-256 and the folders then go (the Compare page's Recycle Bin, never kept on its own), so each
file's path, times and EXIF are kept raw; a taken date (EXIF, the name, a folder's name) apart from the added date
(the file's creation date); the folder as one tag holding the whole path, `folder:Trips` matching below; model tags
from a fixed list and free words, both searchable, none to confirm; Karakeep as a source of its own (pictures, PDFs,
links, notes) through its REST API with its key in the secret store; a link kept already has is one item with both
sources; where Karakeep has a picture's text, kept skips its own and tags it `text:karakeep`, to redo later with
Karakeep's text as an earlier version.
*Why:* the folders will not be there to ask again, so everything they said becomes data, and a tag keeps the
grouping without keeping a folder tree. Rejected: indexing the folders in place (breaks when files move, and the user
wants no folders), a folder tree of containers (Q266 b, one tag per level, mixes two folders of the same name), free
model tags alone (dog, dogs, puppy), and running kept's own reading beside Karakeep's on every picture (the user:
skip what we already have).
*Built, Part 1 (2026-12-28):* `kept.sources.pictures` (its README): `kept pictures import`, the job *Import pictures
from a folder*, the Import page's card; a picture's id its place on the timeline (ms × 1024 + ten bits of its hash),
given once. A source's tags are a column of the derived facts (`message_facts.source_tags`, from `Item.tags`, made
again with the facts), not a pictures table the core would have to name; `folder:` matches a folder and those under
it, in any case. `kept_folders()` moved from the Compare extension to the core (`store/datafolder.py`), since the
import walks folders too; it now compares paths in one case, as Windows names them. Then (the user: "not only
pictures, there could be videos or gifs. also pdf files", "a config param to filter file extenstions with possibility
of *.*"): Settings > Files from folders > File types, glob patterns, pictures, GIFs, videos and PDFs at first; any
other file taken is a document; every file left out is listed (page, `--dry-run`, the import's log); the chat is
*Files from folders*. Rejected: a list of bare extensions (`*.*` asks for patterns). Model tags come next.

## D230 — The Jobs page: a started job's note links its run, one click starts one run (2026-12-27)

The user, on "Queued as #4 … run 227 holds Telegram's session": "should be navgatable right away"; then "when i
clicked the button it should immediately be blocked, otherwise i could doubleclick", and "it didn't get the job info
immediately, when i switched to jobs the clicked job was running". After Run the card says "Started as run N" or
"Queued as #N … run M holds …", each run and queue entry a link: the runs view, the row scrolled to and marked, the
address keeping it (`/jobs#run-234`, `#queued-4`; the queue's "waits for" links too). Run, Schedule, Cancel and Stop
take one request at a time: `busy` set before the first await (a double click comes before the redraw) and the
buttons disabled meanwhile. The server too: a start of the same job with the same words while such a run, begun
less than 30 s ago, is alive answers that run (`jobs._just_started`), from a second tab as well. And the relink job
(D229) records a message `getMessage` answers 404 Not Found for as deleted in Telegram (`is:deleted`), once, as a
sync that misses it would: its chat answers for the other messages (the user: "do you mark the message as probably
deleted?").
*Why:* a place named is a link there (D168), and a click that can start a job twice edits Telegram twice. Rejected:
switching to the runs view by itself after Run (the card's note would be gone, and a queued job has no run yet).

## D229 — Relinking the user's messages: kept's first write to Telegram (2026-12-27)

The user: "the goal is to find all x.com links in the archive and replace it with fixupx.com", "replace in the
telegram", then "RO…&s=52 marketing links should be removed". Q244 all hosts (x.com, twitter.com, www., mobile.),
Q245 all the user's editable messages, Q246 a dry run first, Q247 the "edited" mark is fine, Q250 (b) every link gets
kept's tracker cleaning; Q249 "the script way, but keep this script and we need some way to tag this records in
search", then "make script job visible in ui and registrable". The Telegram module's job *Relink your messages*
(`kept telegram relink`, sources/telegram/relink.py; it holds Telegram's session like any sync):
- The link (`urls.relinked`): TRACKERS dropped anywhere, x.com's `s`/`t`, the whole query of an X post's link and an
  Instagram link (their share tags change names: the first dry run on the real archive kept x.com's `?RO=…`/`?EC=…`,
  2026-12-27); an X post's link (`/<user>/status/<id>`, `/i/status/<id>`) on fixupx.com with its path; any other X link
  keeps x.com. Path, other
  parameters and fragment stay; a link with no scheme stays without.
- The text: each `textEntityTypeUrl`'s text replaced, the entities after it moved and those around it stretched by what
  it gained, in UTF-16 units; a `textEntityTypeTextUrl`'s url replaced; a text's `link_preview_options` url too; a
  caption keeps `show_caption_above_media`. Formatting that crosses a link's edge: the message is left alone.
- Plan (the default): every `is:editable` message (D228) whose links change, with its exact new text, in
  `backup/relink/plan.json`; a summary per chat with samples. Archive only, nothing sent.
- `--apply`: per planned message `getMessage` and `getMessageProperties`; edited (`editMessageText`,
  `editMessageCaption`) only if its text still equals the plan's and `can_be_edited`; one edit per 3 s at most on top
  of the throttle (flood waits honoured); each edit appended at once to `backup/relink/applied.jsonl` with the old
  text, and tagged `relinked` (the user's own tags: `tag:relinked`). A message the log holds is not edited again.
  The run's log (its own file, the Jobs page's *log*) prints each message's text before and after, each skip and each
  refusal with why (the user: "i want to see an original message and new message in the log"); kept.log keeps
  message text out as before (D014's payloads switch).
- `--undo`: each message whose last log line is an edit is put back if it still reads as relinked; the tag comes off.
- `--limit N` (the job's *At most*): only the first N of the plan not done yet, or of the log for an undo (the
  user: "i want a limit field to test on 5 records for example"); a later run does the rest.
*Why:* the user chose a script kept in the repository, then a registered job (stoppable, on the Jobs page), and a tag
to find the edited messages; a stored plan makes the dry run exactly what is applied. In the Telegram module because
only it reads its raw records and session (90-MODULES). Rejected: a general change-set page first (bigger than the
need); editing straight from the search (no plan to check, no undo); the default mirror rules (they drop the rest of a
post's path, and would also move Instagram links to a mirror, which was not asked).

## D228 — Search's is:mine and is:editable (2026-12-26)

The user wants "only items that editable by me", to find the x.com links to replace with fixupx.com (Q244 to Q247).
`is:mine`: sent from your account (`messages.is_outgoing`; forwards and an X archive's own posts too). `is:editable`
follows TDLib's `can_edit_message` (10-TELEGRAM-API §Editing) as far as the archive knows: yours, not a forward
(`message_facts.forwarded`), not deleted in Telegram (`is:deleted`; added 2026-12-27 after the relink's plan held 25
messages already recorded as deleted, Q254), a kind with text or a caption (`message_facts.kind`), in a Telegram
chat, and in Saved
Messages, a channel, or a supergroup whose members may pin (`chats.raw` permissions) at any time, else within TDLib's
default edit time limit of 2 days from its date. What the archive cannot know, it assumes: that you may edit your
channels' posts (it does not store your admin rights) and the server's limit; the edit itself asks Telegram again.
Correlated EXISTS by each table's key: an IN-list form took minutes for `-is:editable`; this one 0.7 s either way
over the whole archive.
*Why:* "is:" holds a message's state, and these are; the user agreed to is:editable (Q248) with is:mine beside it.
Rejected: `from:me` (from: already means sender or a forward's origin), `can:edit` (a new kind of filter for one value),
asking Telegram while searching (a request per message, slow, and only possible with the secret store unlocked).

## D227 — Search's source: filter, by the chat's source (2026-12-26)

The user: "how to search only in telegram? source: ?", "i want filter to search only in telegram messages".
`source:<name>` takes a chat source's module name (`telegram`, `x`; `-source:x` excludes): a source with a band of chat
ids (D115, declared by its module, D217) matches its band; the one without, Telegram, matches every chat outside all
bands. An unknown name is reported with the names there are.
*Why:* the chat's source is known from its id alone, so the filter is one range check, no join. Rejected: `in:` with a
list of chats (the X archives' chats change with each import); `is:telegram` (is: is a message's state, not its
archive).

## D226 — Search's after: and before: take Grafana's relative times (2026-12-26)

The user: "after:2026-09-01 should allow relative ranges 1 months. take a reference in grafana queries". Besides
YYYY-MM-DD, `after:`/`before:` take `now`, `now±N<unit>` and `/<unit>` rounding, Grafana's units (s m h d w M y; `m`
minutes, `M` months) and meanings: `after:now-1M` the last month, `after:now-1M/M` since the first of last month,
`after:now-1M/M before:now-1M/M` last month (Grafana's "Previous month"), `before:now-1w/w` before this week:
rounding at a range's end gives the unit's end, as Grafana's "to" does (kept's `before:` is exclusive: the next unit's
start), so `before:now/M` is the end of this month. Checked on the real archive: last month's results run from 1 to
30 November. Local time; days, weeks, months and years by the calendar (31 March
- 1M = 28 February), hours and less as elapsed time; a week starts on Monday (Grafana's follows the browser's locale).
The query keeps the text as typed, so the address and a saved link stay relative (`core/dates.moment`). Then the
user: "now should be optional and implied. just after:1M should be enough": `now` may be left out and the sign is
minus unless `+` is written, so `after:1M` = `after:-1M` = `after:now-1M`, `after:7d/d`, `before:/d`.
*Why:* the user named Grafana, whose syntax people already know and which needs no words to translate. Rejected:
words (`after:"1 month ago"`, language-bound and longer); turning a relative time into a date when typed (a saved link
would freeze).

## D225 — The search index keeps its model loaded while it works (2026-12-26)

The user saw a GPU monitor's sawtooth: the mend's index step, after the whole archive, embedded a sync's new texts 8
to 11 at a time, each batch a new `llama-embedding` loading the 4B model onto the card (6 to 10 s, about a second of
it embedding), every 15 to 18 s for hours: the card went from idle to 32 W and back each time. Q241 (a): in modes
`load` and `server` the index runs its own llama-server (`LlamaServer(for_index=True)`) on its device, started at its
first batch and stopped by `EmbeddingStep.close`, which the pipeline calls when the step gives the card to a waiting
step, rests, or ends; no idle timer of its own. Mode `cli` still runs a process per batch. The same vectors (cosine
0.99994 on 32 made-up passages of 1,500 characters), so the index stays one. Serve's queries keep their own CPU server
(D177): the card is the index's while it holds the lease.
*Why:* the model loads once a turn on the card, not once a batch. Rejected: gathering 32 texts or two minutes before
a batch (each batch still reloads the model, and new texts wait); sharing serve's query server (it runs on the CPU,
in another process than a job's run).

## D224 — A kept picture's bigger original, taken from a compared folder on the user's word (2026-12-26)

Q212 (a) built as Q235 chose: a picture in a compared folder that is similar to one kept holds and has more pixels
(the folder's JPEG header against kept's probed size, else its own header) is offered on the Compare page, per file or
for the ticked ones at once. Taken, it is copied into kept's store as it is (`store/originals.py`, `media.store`) and
recorded in `picture_originals` (schema 45) against kept's picture's SHA-256, so every message showing that picture
gets it; the folder's file stays and is then also in kept (the comparison and the Recycle Bin's check count originals).
The card keeps Telegram's copy and adds `<kept-original>`: a mark opening the original, "has location" when its EXIF
holds a GPS latitude (kept is local: the bytes stay untouched), and Remove…, which asks in place, deletes the record
and sends the stored file to the Recycle Bin unless something else holds the same bytes. A page reads the originals
once (bug pattern 10). The JPEG size reader and the Recycle Bin call moved to the core (`store/picture.py`,
`core/recycle.py`), so the core never imports the comparison.
*Why:* the user keeps the best copy without losing Telegram's, and nothing goes in without their word. Rejected:
replacing Telegram's copy (it is what the chat holds); attaching to one message (the same picture is in several).

## D223 — The app builds to the same bytes in CI and here: LF sources, one compiler, one computer name (2026-12-26)

A local and a CI zip of one commit had the same Python side (app\kept.zip byte for byte) but 3 license texts and 9
native files apart, for two reasons. GitHub's Windows runners check files out with CRLF (`core.autocrlf=true`), and
kept's `.gitattributes` does not reach the submodules: TDLib, whisper.cpp and llama.cpp were compiled from CRLF sources,
and MSVC's hashed names (lambdas, anonymous namespaces) and code layout followed. And vcpkg built with the newest
Visual Studio's compiler (14.52 on `windows-2025-vs2026`) where kept's own parts use 14.44 (`scripts/vsdev.cmd`). Now
CI sets `core.autocrlf false` before each checkout, its native cache is keyed `native-lf-` so no CRLF-built part is
restored, and the vcpkg triplet pins `v143` 14.44 (in vcpkg's ABI hash: every package built again once, here and in
CI). `/Brepro` was set already: the link time stamps differed only because the contents did (Q234).
Checked on 494ef63 (2026-12-27): 63 of 69 files alike, 6 apart (TDLib's license, tdjson.dll, libcrypto and three of
llama.cpp's DLLs), the license CRLF in CI. `core.autocrlf false` still writes CRLF for the files a submodule's own
`.gitattributes` marks `text` (TDLib's `* text=auto`, `*.cpp text`): those follow `core.eol`, native on Windows. CI
now sets `core.autocrlf input`, as the PC has it, and its cache is keyed `native-eol-` (the `native-lf-` parts were
built from CRLF after all).
Checked on 188d56c and 56a55a6 (2026-12-27, Q253): 64 of 69 alike, the TDLib license too; 5 DLLs apart. libcrypto:
only the two copies of OpenSSL's `compiler:` string (vcpkg's port passes `CC=` the full path of cl.exe: VS 2022
Community here, VS 18 Enterprise in CI) and the debug id and stamp hashed from them. llama.dll: only the name MSVC
gives the one anonymous namespace (`?A0xef92aa1c` here, `?A0xa37a3ac7` in CI, for `unity_10_cxx.cxx`) and what hashes
it. Here that name follows the source's full path alone (`K:\build\llama\…\unity_10_cxx.cxx` gives ef92aa1c every
time); not its contents, the include spellings, flags, `/Brepro`, the drive letter's case, the subst target or its
volume (D: too), the file's NTFS index, where the headers or the compiler lie, the language, time zone, console code
page or user locale. Both name the lambdas alike (`lambda_121cf0…` in llama-quant.cpp). tdjson, llama-common and
llama-server-impl differ in code (`.text`), same compiler builds and sizes: disassembled (dumpbin), the same functions
in another order, in 38 places in tdjson; built again here, tdjson comes out byte for byte the same.
OpenSSL is now built from vcpkg's own port with `CC=cl.exe` (`scripts/vcpkg_ports.py`: made into `build/ports` by each
build, from the pinned registry, stopping the build when the line it edits is gone); and `build-tdlib.cmd` removes
gperf, OpenSSL and zlib before installing them, since classic mode keeps an installed package whatever changed in its
port (one built from the same inputs comes back from the binary cache). Rejected: a copy of the port in
`scripts/ports`, which would keep OpenSSL's version when vcpkg is moved on to a fixed one.
Found with a probe run here and in CI (`scripts/msvc_probe.py`, `msvc-probe.yml`; 2026-12-27, Q256): the compiler's
files are the same (cl.exe, c1.dll, c1xx.dll, c2.dll, mspdbcore.dll by SHA-256), and a 3-line file at the same path
is named otherwise; what differs is the **computer name**, which cl mixes into every anonymous namespace's name, case
and all. GitHub's image names every runner alike (two runners, one name: CI stable, never this PC's); under other
names set in CI's registry the name moved each time, and here, given CI's name, cl gave CI's names exactly. The
functions' order follows, since the linker orders them by their decorated names. `scripts/build.py` now sets
`_CLUSTER_NETWORK_NAME_=KEPT` for the whole build: GetComputerNameW answers it when set (a cluster feature), so every
machine gives cl one name, with no registry change and no hook. vcpkg clears it for its ports, which are C or tools
run at build time (shaderc), none of them a file that differed. Rejected: setting CI's computer name to this PC's,
which would match one PC and put its name in a public repository.
A new `RECIPE` in `build.py` used to rerun each part's script while Ninja kept every object, since a change in the
environment (the computer name, `/Brepro` through `CL`) is nothing Ninja tracks: the first rebuild here still gave
ef92aa1c. A part whose stamp holds another recipe now has its CMake folder removed first (`Part.objects`).
CI caches outputs and stamps alone, so it compiled from scratch anyway. Checked on 3b45a4f (CI) beside 505dd7a
(here, from scratch; 2026-12-27): all 67 native files and licenses byte for byte alike; the only difference is
the commit in `README.txt` and `build.json`.
*Why:* the same commit should give the same bytes wherever it is built (D124), or nobody can check a release.
Rejected: accepting the difference as "built on another machine".

## D221 — The privacy hooks check pushes, addresses, file names and the user's shared list (2026-12-26)

`scripts/privacy_scan.py` reads, beside the archive's terms, the user's list of private words shared by every project
(`~/.config/private-words.toml`, or `PRIVATE_WORDS`: regular expressions, and `[[allowed]]` verdicts by match,
repository and path). Without the list it stops; without the archive it says so and checks the list. It refuses an
author or committer address that isn't GitHub's noreply one, checks file names (renames too) beside the added lines,
and a third hook, `pre-push`, checks every commit the remote lacks: by the remote's refs and by what the push says the
remote has, since a rebase or `--no-verify` skips the other two. The hooks are turned on with
`git config core.hooksPath scripts/hooks` (executable in git), no longer copied into `.git/hooks`; `test_hooks.py` runs
them with a real git on made-up words. The history's hits (Q236): the project's own former names judged not a leak;
another project's name and this machine's paths taken out of the current files, left in old commits.
*Why:* the same hooks in every project, and a push is the last place a private word can still be stopped. Rejected:
the archive's terms alone, which know nothing of the user's other projects, addresses or paths.

## D220 — depbook in CI, and a weekly look at the dependencies (2026-12-26)

CI's check job runs `depbook lint` and `depbook audit --no-gradle` (offline): a file in `.depbook/` out of order, or
something used without an approval, fails the change that brought it. `depbook.yml` runs on Mondays (and by hand):
`stale` (reminders due, old facts) and `advisories --used`; exit 1 fails the run and GitHub mails it, exit 2 (no source
can tell, as for the GitHub Actions) is a warning. It uses no action and no permission: a public repository is checked
out by a plain `git fetch`. The workflows ask for no permission by default (`permissions: {}`), each job for what it
needs (Q230).
*Why:* a new advisory would fail somebody's unrelated change. Rejected: advisories in every CI run.

## D219 — Dependencies live in depbook, ALLOWLIST.md points there (2026-12-26)

The user's depbook (theaspect/depbook, installed in `.claude/skills/depbook/`, group `personal`) keeps one file per
package: its public facts in `.depbook/book/`, this project's decision in `.depbook/decisions/`, and `check` asks for a
version's approval, age (registries) and advisories (OSV, the project's own feed). ALLOWLIST.md's 29 entries became 36
packages (Lit's four npm packages, the two vision models and the three actions apart), through depbook's own commands:
35 approved (each decision naming the date and question of the user's yes, which `approve` dates 2026-12-26), sqlite-vec
rejected as the unchosen alternative; the two-week exceptions (TDLib, vcpkg, vcpkg-tool, OpenSSL: Q4; Python: Q82) as
`early`, the advisories excluded by build (whisper-server's CVE-2026-150756, llama.cpp's RPC GHSA-j8rj-fmpv-wcxw,
glslang's OSV-2026-1137) as `accept`. The tests that check the submodule commits and the models' SHA-256 against the
approvals read the approved decisions and their facts (`tests/approvals.py`). A new yes is recorded in depbook alone:
kept's entries left the global `~/.claude/ALLOWLIST.md` (the user, 2026-12-26: "cleanup global allowlist from kept
records").
*Why:* two lists of approvals drift. Rejected: keeping both.

## D218 — The provider/consumer core becomes a platform package of its own, like Eclipse's (2026-12-26)

The registry mixes a reusable engine (registration in the build's order, a test's trial manifests, services, each
module's own files, data-type families) with kept's own extension points: about 35 Manifest fields, each one a point
the core knows by name, each new one a change to the core's dataclass. As in Eclipse, an extension point is to be
declared by its consumer (an id, the type of its contributions, one or many, their order) and a module contributes to
it by the point's id, never importing its consumer; the platform knows no point. Named plugpoints (Q223), Python only (Q224: kept keeps
its own loaders of browser files). It started in this repo as `src/plugpoints/` (Q219); the user then chose its own repo at once (Q225-Q227):
theaspect/plugpoints, Apache-2.0, laid out for PyPI (`src/plugpoints/`, its tests, a README, a build of the standard
library alone that is also its PEP 517 backend), kept holding it at `lib/plugpoints/` as a git subtree: ordinary
files changed and committed in kept, sent with `git subtree push --prefix=lib/plugpoints plugpoints master`, taken
back with `git subtree pull`. kept finds it from the source tree through `kept/__init__.py`; app\kept.zip carries it
beside kept. It imports only the standard library (its tests check). Published on PyPI as plugpoints 0.1.0 (2026-12-26): a GitHub release runs
its publish.yml, trusted publishing with no token kept (publish.py, the standard library). In steps (Q220): the engine with kept's registry on it, Manifest unchanged; then Manifest's fields moved to
declared points a group at a time, one commit each, until Manifest is gone.
Amended 2026-12-26: plugpoints keeps its own decision log (`lib/plugpoints/.claude/specs/20-DECISIONS.md`); its
decisions go there, and this entry stays as kept's side of the move.
*Why:* a subtree: one commit per change, and the build's `git archive` takes it as it is. Rejected: a submodule; only
the engine, since every new point would still change the core.

## D217 — A chat's source says how its chats behave, never "is it Telegram?" (2026-12-26)

The last of the places the core knew a module. The pages asked `from_telegram(chat)` to choose "syncing now" or
"importing now", whether to show history coverage and what a retry starts; the store held X's band of chat ids
(`items.CHAT_BANDS`) and the viewer each source's mark on a chat's picture. Now a source's manifest declares its
`chats` (`registry.ChatSource`): its band of ids (None: every other id, Telegram's), whether syncs read its chats
(`synced`: coverage, retries), its "now" words and its mark. `registry.chat_source(chat)` answers for a chat;
`items.synced`, `source_of_chat` and `telegram_only` read it. A chat's place in your Telegram (its lists) stays
asked of Telegram's chats by name: it is Telegram's own notion. The unused "Telegram export" mark is gone.
*Why:* a second synced source would have been shown as an import. Rejected: still asking for Telegram.

## D216 — Help texts name no module: seen: from the modules, engines listed when asked (2026-12-26)

The sixth of the places the core knew a module. The search help listed `seen:text|ocr|transcript|captions` with
each one's words, and the command line's engine Test and checks named Whisper, Windows OCR and the vision models.
Now a manifest's `text_words` says its kind of text in words ("text in its pictures"), `registry.seen_kinds()` lists
them after the message's own text, and the page draws the seen: row from `window.KEPT_SEEN`. `kept models test`
says "the engine's key": an unknown one already lists every engine, from the modules.
*Why:* the index's columns already came from the modules (D105); only their help did not. Rejected: keeping the words in
search-help.js.

## D215 — Modules say their part of the guide's levels and checks (2026-12-26)

The fifth of the places the core knew a module. guide.LEVELS spelled out each module's settings and models for
Light, Recommended and Best, and setup.js named Whisper's checks and gave every check its plain words. Now a
manifest's `levels` holds its part of each level (its settings, its downloads) and `guide_checks` its checks the
guide shows (what -> plain words, and whether it matters only with models, left out on Light); `guide.levels()` and
`guide.checks()` gather them in the build's order, and the guide's state carries the checks. The core keeps the three
levels' names and words, and its own check (Reaching Telegram). The downloads of a level are listed in the modules'
order now (Whisper, the picture model, the search model).
*Why:* a new module with a model had to edit guide.py and setup.js to be offered. Rejected: keeping them in the guide.

## D214 — Modules draw their own parts of a message card (2026-12-26)

The fourth of the places the core knew a module. The parts' data was already the modules' (`card-parts`,
`transcripts-of`, `texts-by-file`), but message-body.js drew them all: Telegram's linked posts and stories, X's
threads and captions, YouTube's video, Whisper's "What is said", the text read in a picture. Now a manifest's
`card_parts` names a file in its `static` folder exporting `parts(kit)`, the renderers of its part types; the page
lists them (`window.KEPT_CARD_PARTS`, `registry.card_part_scripts`) and message-body.js loads them at its end (a
top-level await: no card is drawn before them), handing each the card's helpers (html, video, linkPreview, body...).
A file that fails to load leaves its parts undrawn, never every card.
*Why:* a module's file importing message-body.js while it waits for that file would wait for itself, so the helpers are
handed over; and the files stay real, served and checked like every other. Rejected: importing the helpers; a script
generated by the server.

## D213 — The places a text names: every section and module page, from the server (2026-12-26)

The third of the places the core knew a module. places.js (D168) held every Settings section's title and anchor,
the modules' among them (People, YouTube videos, Text in pictures), and "the People page". Now each page is told
them in `window.KEPT_PLACES` (`viewer.places_view`): every section of `catalog.SECTIONS` by its title (the core's
and the modules'), and every module's page by its title and by its menu's words ("the Compare page", which never
linked before: its title is "Compare a folder"). places.js keeps only the core's own: the parts of Settings that are
no section (Data and models, Chats), shorter names texts use (Copies, Media), and the core's pages.
*Why:* every page needs them at once, as it needs the stages' looks (D212). Rejected: a request for them.

## D212 — Modules provide the circles of a run's strip (2026-12-26)

The second of the places the core knew a module. `progress.STAGES` named every stage (YouTube's among them), the
page's progress.js held each one's pictogram and short name, and Telegram's sync said why text in pictures,
transcripts and the search index were off. Now a manifest's `stages` holds its `registry.Stage`s: the name (the
start of its steps' phases), pictogram, short name, place on the strip (`order`), its meaning for the tip, a nudge,
whether it needs files, and `off(settings, chosen)`: why it does not run, for one chat (its own settings) or for a
run over every chat (None). `progress.stages()` lists them in order; each page gets their looks in
`window.KEPT_STAGES`. A chat's sync now shows YouTube's circle too (crossed out with why while off, lit while its
step runs: it ran without a circle before), and the background run's strip crosses out any stage that cannot run,
not only YouTube's (the "stages-off" service is gone).
*Why:* every new step needed an edit of progress.py and progress.js to get a circle. Rejected: keeping the table in the
core.

## D211 — Modules provide each chat's own switches (2026-12-26)

The user, on the list of places the core still knew a module (all to be done, "one by one"). A chat's text in
pictures, transcripts and YouTube videos switches were the core's (`chat_settings.DECLARED`), and the All chats
table named its columns. Now a manifest's `chat_settings` declares its own (label, kind, default, help, `short` for
its column, and `applies`: what the switch changes in the settings a sync of that chat runs with); the core keeps
its own (in all chats, sync, files, ★, forwards, place) and `chat_settings.declared()` adds the modules' in the build's
order. The table draws a column for each with a short header. Stored as before (`overlay_chat_settings`, by name),
so no data changes.
*Why:* a new module had to edit the core to get a switch per chat. Rejected: keeping them in the core.

## D210 — Modules provide the tray menu's items; the tray only shows them (2026-12-26)

The user: "just to be sure the modules are tray menu providers and tray menu is a consumer". A manifest's `tray`
holds its `registry.TrayItem`s (label, what a click does, and for a switch whether it is ticked, None leaving it out
where it cannot be used); the tray reads `registry.tray_items()` each time its menu opens and draws them above Stop
serve, in the build's order, knowing none of them. The first is Start with Windows (`extensions/startup`). Serve's
own items (the viewer, the folders, the log, the levels, the secret store, Stop serve) stay the tray's: they are
serve's, not a module's.
*Why:* the core would know every module's features, which D101 forbids. Rejected: the tray calling each feature.

## D209 — kept starts when you sign in to Windows: a shortcut in the Startup folder (2026-12-26)

The user: "we don't have a configuration param to run the kept with the system". A third shortcut beside the Start
menu's and the desktop's, in Windows' Startup folder (`shell:startup`), to the program's kept.exe with `serve
--no-browser`: the tray icon and the background run, no browser tab at each sign-in. Switched in the guide's install
step (ticked on a first install, as the Start menu's), in Settings > Start with Windows, in the tray menu (ticked
when on, above Stop serve; the user: "should be in tray menu"), and with `kept setup startup --on|--off`; Remove kept deletes it with the others. Shown in the installed app only: from the source tree there is
no kept.exe to start.
*Why:* the Start menu's and the desktop's are made the same way, Windows' Startup apps page lists and switches either,
and the removal script already deletes shortcuts; the state lives in Windows, and a copy of it could disagree. Rejected:
the registry's Run key; a setting in settings.toml.

## D208 — A queued job's number is never given twice (2026-12-25)

The user: "job numbers should be continious and permanent". The queue's numbers were SQLite row ids: an empty queue
began again at 1, and a run paused for Low power went first as the smallest number minus one (0, -1). Now
`job_queue.id` is AUTOINCREMENT (never reused) and the order is a column of its own, `place` (schema 44). The jobs
queued at the upgrade keep their numbers; the ones given before it and gone cannot be known, so the count goes on from
the highest still queued.
*Why:* a queued job is not a run yet, and many never are (cancelled). Rejected: counting from the runs' numbers.

## D207 — A failure is tried on three days, then skipped (2026-12-25)

The user: "should also be limited, after few retries mark as skipped and go on", then for Telegram's own "yes do the
same" (Q218). A download or a link capture that fails is tried again by the next syncs, counted by day (several syncs
on one day are one try): on the third day (`captures.TRIES`) a file becomes gone, its error "skipped after 3 tries:
<the last error>" (the tries between say "try N: "), and a capture unavailable with that detail, neither asked again.
The same for X's previews and files (FxEmbed, a day apart). A skipped capture says nothing about the post
(`captures.skipped`): not a deleted post, a broken link nor an expired story.
*Why:* counted by day, since one bad hour (Telegram or the network down) would use up every try of everything it
touched; no status of its own, since every query that asks what is settled already reads unavailable, and only the few
that read it as "deleted" check. Rejected: counting by sync; a status of its own.
A skipped download is tried again by hand (the user: "for download you still should be able to manually retry"):
the Errors page lists them (Skipped after 3 tries) with Try again on each and Try all again, and `kept errors retry
[--chat ID]`; the file waits for download again, its tries from zero (`captures.retry_skipped`), and the page starts
a sync of its chats.

## D206 — Remove from kept hides a chat and stops its work; nothing is deleted (2026-12-25)

The user (Q217): "let's do c for now but should also stop any jobs related to that chat". A chat's `kept` switch off
(`chat_settings.removed`): off the main page's lists, out of the Timeline and search, no work for it in any step (the
runner drops its items, `off_sql` and the all-chats syncs pass over it); its queued jobs cancelled and its runs
stopped (`jobs.remove_chat`). Its messages and files stay; All chats says "removed from kept" with Keep, and Keep or
★ brings it back (`jobs.keep_chat`). On All chats (Remove from kept, asked twice) and `kept chats remove|keep
--chat ID`.
*Why:* the user chose hiding for now; deleting from the only full copy needs its own design (a copy first, files to the
Recycle Bin). A list of ids in the pages' queries, since the subquery on every row cost a search 33% more steps with
nothing removed. Rejected: deleting; a subquery on every row.

## D205 — "In kept" for kept's chats, Telegram's lists named as Telegram's (2026-12-25)

The user: "there's terminology mix: kept archived and telegram archived. two different sets" (Q215). Kept's own
state is "in kept" / "not in kept" (the main page's "Chats in kept", "12k messages in kept", the **Keep** button);
"the archive" stays as the noun for kept's store where it never meets Telegram's folder. Each chat's place in your
Telegram is shown apart (`viewer.telegram_place`): active (main list), Telegram's Archived, deleted in Telegram
(kept holds it, no list has it), not in your Telegram (a channel seen in a forward; left and never joined look the
same in its record), with your own folders as chips on All chats and the main page. All chats hides "not in your
Telegram" until picked.
*Why:* the same word named both sets; the chat's record cannot tell left from never joined (every one of 2,228 such
channels has a read marker). Rejected: keeping "archived"; telling left from never joined.

## D204 — Search by meaning: the nearest buckets at once, every bucket in the background (2026-12-24)

A search by meaning took 3.2 s of its 3.9 s comparing the query with every one of 411k vectors: vec1's index had
never been trained. Past 20,000 vectors the indexing step now sorts them into buckets (`vec1_train`, about 1.6 x the
square root of their number: 1,026 for 411k, 6 minutes), and again at twice as many. A search looks in the nearest
16 buckets first (72 ms, 84% of the exact 50 nearest, measured on a copy); the Search page then asks for every
bucket (`exhaustive=1`, 5 s, exact, held 10 minutes) and says when it found closer matches, with a link to them:
the list never reorders under the reader. A vector added after training is in its bucket at once. The user (Q213):
"can we do a immediately and then run b in background?"
*Why:* exact only costs 3 to 4 s every search, 26 s cold; with the buckets only, a sixth of the nearest would never be
seen; and the user's rule is that the page never jumps under them. Rejected: exact only; the buckets only; reordering
the list in place.

## D203 — kept's web requests go direct unless a proxy is set in its own settings (2026-12-23)

The user, on learning kept's requests to outside sites followed this PC's HTTPS_PROXY: "it's a new information that
kept uses proxy", "i assumed it should not if not configured explicitly". `proxy.web` now defaults to `none`
(direct); `system` (the HTTPS_PROXY variable when set, else Windows' proxy when on) and an HTTP proxy of its own stay
as choices, direct listed first. yt-dlp follows the same setting (`--proxy ""` for none, the address for an HTTP
proxy, nothing for the system's), as do the model downloads. Telegram was already direct unless set (TDLib's own).
Amends D058.
*Why:* a proxy the user set for other programs carried kept's downloads unasked, and its tunnel's failures looked like
kept's (today's cut downloads, YouTube's bot check at the tunnel's exit). Rejected: keeping `system`.

## D202 — The YouTube videos the chats link to, downloaded with yt-dlp (2026-12-23)

The archive linked to 3,413 YouTube videos; Telegram gave 235 of them as files, 315 more were queued, the rest never
(only the link). The user: "let's think about yt-dlp library that could use session from the browser" (Q199-Q201).
A module of its own (`extensions/youtube`), off until turned on:
- **A step** goes through the messages linking to YouTube in the chats switched on, and fetches each video once
  however many messages link it, as one MP4 at the quality cap (720p by default), kept as a file of each of those
  messages (`youtube:<id>`, role `youtube.video`): the card plays it, and the picture reader, Whisper and the search
  take it like any video. A message whose link preview Telegram gave a video for is left alone.
- **Its answers** are link captures (kind `youtube`): `ok` with the video's facts; `unavailable` (private, removed,
  members only) never asked again; `error` asked again a day later. YouTube asking to prove this is not a bot, or five
  errors in a row, end the step for the run. One video at a time, 30 s between two starts (`net:youtube.com`).
- **Which chats:** each chat's own setting `youtube`: With ★ (the default), On or Off ("c configurable, start with
  stars").
- **Signed in with:** none (the default), Firefox's cookies, or a cookies.txt file (a copy is handed to yt-dlp: it
  writes its jar back). Chrome's and Edge's cannot be read on Windows (app-bound encryption).
- **Its downloads**, on demand and pinned (ALLOWLIST.md): yt-dlp 2026.12.06's Windows exe (bundling yt-dlp-ejs 0.9.0),
  Deno 2.9.9 (runs yt-dlp-ejs's answer to YouTube's JavaScript challenge), FFmpeg 9.0.2's `ffmpeg.exe` (joins the
  separate video and audio streams 720p comes in).
*Why:* with yt-dlp as a program, the Python side stays on the standard library, and its exe bundles what it needs;
FFmpeg of kept's own gives 720p on any PC (Q201: "b"); Windows locks Chrome's cookies to the browser since Chrome 127.
Rejected: yt-dlp as a Python package; an FFmpeg found on the PATH; Chrome's cookies.

## D201 — A chat's card shows what the runs do for that chat alone (2026-12-23)

The user, on two chats' cards in the background run: "why both blinking? files and ocr" (Q197: "yes, we should tell
truth to users"). Each card drew the run's whole strip: OCR lit on a chat whose pictures it was not reading, and
"2.7k left" and "68.2 GB left", the run's, under every chat. Now a card's circles are its chat's:
- lit while a step works on this chat: its own sync's step, or a batch of a step over every chat (the runner says
  which chats its batch is from, `Progress.on`, from the step's `chat_of`);
- grey while this chat waits its turn, its tip saying what it has left and that the run is on other chats;
- ticked when nothing is left for this chat, said only when the run knows each chat's share (the runner's
  `Progress.chats` from `chat_of`, the links pass's chats in line, the archive's files to download).
Its "left" is this chat's: its files' size to download, its pictures, its messages to check. The whole run's strip
stays in the status bar and on the Jobs page.
*Why:* one strip for the run lit stages that did nothing for that chat and gave every chat the same figures. Rejected:
one strip for the run under the chats it works on.

## D200 — A public channel's post links to its public address too (2026-12-23)

The user, comparing a card's link with Telegram's "Copy link": "why telegram link is different" (Q196: "for publish
show both"). A card's ↗ Telegram is t.me/c/<chat>/<number>, made from ids alone: it opens for members, private
chat or public, and survives a rename. A channel or group with a public username now shows t.me/<username>/<number>
beside it, which opens for anyone. The username comes from TDLib's supergroup (`getSupergroup`, offline for a
user: no request to Telegram) when the chat list is refreshed and each time a chat is synced, kept in
`chat_usernames` (schema 43), and forgotten when the chat goes private.
*Why:* 53 places write `chats` by position; the public link alone breaks on a rename, which t.me/c never does. Rejected:
a column of `chats`; the public one alone.

## D199 — Telegram's rich messages are drawn, searched and fetched whole (2026-12-23)

The user, on a card showing only "[RichMessage]": "why rich message wasn't loaded?". Telegram added a content type,
`messageRichMessage`: a post made of an Instant View's page blocks (10-TELEGRAM-API). Kept stored it whole and
downloaded its photos, but knew nothing else about it.
- The card draws its blocks with the Instant View renderer (`instant_view.page_blocks`); a start-only one says so.
- It is a text message (`items.Item.kind`), its words its blocks' (`raw_messages.rich_message_text`, each block a
  line): the word index, the search by meaning, snippets. Its URL texts and embeds are its links.
- A start-only one (`is_full` false) is completed with `getFullRichMessage` as sync reads it, and when a download
  fetches the message again (`sync.whole_rich_message`); the start is kept when the whole cannot be had.
- The archive kept before: schema 42 (`archive_0042_rich_text`) gives the stored versions their words (what the
  search by meaning embeds); the index's text version 2 indexes them again with their facts (kind, links), once.
*Why:* the blocks are the same type, and one renderer keeps both alike. Rejected: a renderer of its own; a full rebuild
of the index or the facts: 6 messages changed.

## D198 — A chat's search box starts at that chat (2026-12-23)

The user: "when i inside chat search bar should automatically put from:chat name". A chat page's search box holds
`in:"<chat>" ` (with the sidebar's filter after it, if one is on), the caret at its end, so typed words search that
chat; clearing the filter searches everywhere. `in:`, not `from:`: `from:` already means forwarded from a chat or
person.
*Why:* filled only while a sidebar filter was on, a search from a chat left it for the whole archive; a separate
"this chat only" toggle beside the box was rejected: the query would no longer say what it searches.

## D197 — The strip's circles say how much is left; the details in their tips (2026-12-22)

The user, on the main page's sync row: "numbers are too big and hard to read and comprehend, i want to see just how
much left without details under each circle" (Q195: the first layout), "why no circle for search index?", "on hover
you can show in tooltip detailed info", "running or blocked or sleeping 1234 out of 1234123 5%", "keep the progress
disc", "in the circle if it possible you can render failed sector too", "and also how much time left estimated", "so
basically no text under circles", "we moved all information".
- The background run pins one strip for its whole length: Telegram's three stages and every offline step that can
  run here (the search index had none: only the three tracks were pinned).
- Under each circle its name and what is left at a glance ("2.9k left", "87 GB left", "done"; `units.short`).
- Its tip: the state (running, blocked: waiting for the card or another track, sleeping: resting its turn or waiting
  for the next hourly look, done, not started yet), how far ("1,234 of 52,404 pictures (2%)"), how many failed, the
  time left at its pace, and why it waits.
- Its ring: the share done, then the failed share in red; on any stage with figures, not only a running one.
- No sentence under the strip, and no numbers line above it while the circles show; the retry link stays, short
  ("↻ 1.6k to retry"). A run without circles keeps its sentence.
- The figures: the tracks' own (messages in chats, links in messages to check, the archive's files counted every
  30 s), the offline steps' from their live state. `progress.track` keeps them; `Progress.mode` says blocked or
  sleeping.
- Then ("why links and ocr are empty", "why done are different?"): a step waiting for one that goes first shows its
  figures as blocked, a track says it counts while it works out what is left, and the messages between two hourly
  looks are done (ticked), not sleeping. The main page's line wraps whole items, evenly ("wrapping log link looks
  bad"); a row's failed count is a quiet link at the end of its numbers ("33 failed looks off and more important
  than it should, you can wrap to the first line").
- Then ("tooltip saying it's locked. and it's already counting ... don't lie to user about what is going on"): a
  stage's reason is one field each new state replaces (the locked note had stayed beside "counting"), and the tip
  is the strip's own, drawn with each reading (the browser's title stays as it was while shown). Every number on a
  row is a quiet link to the chat filtered to it: messages, images, videos, files, failed, to download ("failed is
  clickable link other should be links too").
*Why:* not recorded.

## D196 — Search marks the words that say something, a short one only whole (2026-12-22)

The user, on a result of "woman post this shit and wonder dawn of civilization" (a paraphrase, found by meaning) with
every "This" and "and" marked: "it highlights irrelevant parts of the text". The cards marked every word of the query
from wherever a word began with it (D184): function words everywhere, and "of" in "offers". Now `smart.highlights`
leaves out function words (English and Russian: `FUNCTION_WORDS`) unless the query is only them, and sends two lists:
`starts`, marked to the word's end (the stems the search found by their beginning), and `words`, marked only whole
(quoted, or shorter than STEM_AT_LEAST and not last: searched whole, so marked whole). The passage snippet of a result
by meaning uses the same pattern.
*Why:* they cost nothing there, and a quoted phrase needs them. Rejected: leaving them out of the search too.

## D195 — Messages, links and files run as three tracks in one session (2026-12-22)

The user, on the page showing links at work and the files crossed out: "does download runig now or waiting? it could
run in parallel with models". The files waited for the links pass over 22 chats (hours; D133's order), not for the
models. Q194: "ok let's run together, but we need some way of configuring it", "so messages could also run as a third
track", "so they won't lock each other". With `background.tracks_together` (on by default) the background run's
Telegram part runs three threads in its one session, sharing its client and throttle as a sync's downloads do beside
its reading (D103): messages (the plan's chats, then the chats due, hour after hour, while the others go on), links
and files (each a second pass after the messages' first, for what they brought). A chat is with one track at a time;
a track that finds its chat with another sets it aside and comes back to it, never waits. One strip on the page for
the three (`progress.pin`): each chat's sync drew its own, over the others'. Off: one after another, as D133, the
chats due read between two chats. The links pass no longer shows the files as "off for this run (--no-media)": "the
files pass downloads them".
*Why:* one Telegram session and one throttle either way; three tracks are what waits on different things (Telegram's
history, the sites, the bandwidth). Rejected: more threads.

## D194 — A model keeps the card for its turn; the background run goes in rounds (2026-12-22)

The card holds one 4B model at a time (the picture reader or the search index's), and each swap loads a model in
about 10 s. The search index went first (D176) whenever it had work, and each batch of pictures read gave it some:
in one run it took the card 122 times and gave it back with nothing left to do 129 times, and the picture reader was
loaded 91 times across five syncs. The user (Q193 a): "we definitely don't want to swap back and forth every
message", "then ocr works for 1 hour, then indexing, also 1 hour", "if no work then stop and wait for 1 hour", "this
is relevant only if models doesn't fit", "have an upper limit for each step run during mend".
- **A turn** (`background.card_turn_minutes`, 60): a model at work keeps the card that long, whatever waits, the
  search index included; then it hands it over after its batch, if a model that does not fit beside it waits. One
  that runs out of work hands it over at once (gpu.Lease.within_turn, turn_over).
- **A rest:** a model that handed the card to one that waited does not ask again for a turn, unless what feeds it
  ends (the pictures read: the index's last round comes at once). Models that fit together never wait, so neither
  rule touches them.
- **The background run in rounds:** after Telegram's passes, it repeats: the chats due for new messages, then a
  round of the offline steps, each working a turn at most (`Runner.step_limit`), while a round keeps anything. A
  long links or downloads pass reads the chats due meanwhile between two chats, each once a period.
*Why:* the turns remove the swaps, and the jobs the user starts keep their own steps. Rejected: one worker for all
offline work (Q193 b), which is bigger.

## D193 — New messages are checked beside another job; a step's pace is its own work (2026-12-22)

The user, on chats "read 1d ago": "why messages aren't refreshed for so long? ... we decided to every hour walk over
messages". The background run started only when nothing ran at all (D134's "if something is running now don't
start"), and from the afternoon of 2026-12-21, 17 syncs of one chat each, queued from the page, ran back to back:
each read its chat in seconds, then its pictures, transcripts and search index for 7 to 8 hours. No chat's new
messages were read for a day. Q190 (a): the background run also starts beside another job when chats are due
(`sync_every_hours`), Telegram's session is free (a sync that closed its session holds it no more, D150) and the
secret store is open; not while one runs or waits for Telegram, nor within `again_minutes` of its own last run. Its
offline steps wait for the card behind the other job's, as any step does.
*Why:* the run already reads messages first (D133) and gives way to any job needing Telegram; a second job would
duplicate it. Rejected: a messages-only pass.
Looking into the slow pictures (the same report) found two things saying the wrong thing:
- A step's bar measured its pace from its creation, before it waited for the card: run 93 read 4 pictures a minute
  alone, and its log said "0/min, about 94 hours left" after six hours of waiting. The pipeline gives the bar the
  seconds the step worked (`Progress.worked`); the time it took is still the clock's.
- "The model looped" was said for 14 pictures, of which 12 were long screenshots stopped by the text answer's limit
  (600 tokens, about 1,800 characters), their text as varied as any reading. A reading now says why it is not whole:
  `loop` or `limit`, and the log and the OCR test page say which. Q192: the limit raised to 1,000 tokens
  (the server's context to 4,608, so a picture and the longest answer fit).

## D192 — The speed test's time is not checked on CI (2026-12-22)

The user: "also previous build failed". CI's run of D190 failed the speed test (D170) on time alone: the timeline's
first page took 17.5 s against its 3 s baseline, its SQLite work, statements and answer the same. A shared runner's
time varies more than any margin allows; on CI (`GITHUB_ACTIONS`) the counts alone are compared, on a PC the time
too.
*Why:* any margin wide enough for the runner would never fail on a PC either. Rejected: a wider margin.

## D191 — A commit is checked against the archive for private content; history cleaned (2026-12-22)

Real names had reached the public repository: a channel's name and its post's address, the user's searches and the
post's words, used as examples in the specs, comments and tests. The user: "do the cleanup, and force push and do
like [another project's] precommit hook to filter out private messages". Every commit, tags included, was rewritten with made-up
stand-ins (`git fast-export` and `fast-import`, built in), the search tests kept testing the same forms, and master
and the tags force-pushed; the published 1.1.0 build stays as it was. Hooks in `scripts/hooks` (installed per clone
by `sh scripts/hooks/install`) run `scripts/privacy_scan.py` on the staged lines and the message. Its terms come from
the archive itself at each run, never written down: chat titles, people's names and @usernames, t.me and X handles,
kept links, and any run of 8 words a message holds (6 matched common English; a run the last commit holds already is
not new). A term judged harmless (a chat titled "Telegram") is recorded in the git-ignored `.private/decisions.tsv`.
*Why:* the archive already knows every private name and grows; a list made once would miss each new chat, and kept in
the repository it would itself be the leak. Rejected: a term list, as another project keeps.

## D190 — A main page row is dragged by any part of it (2026-12-22)

The user, dragging a chat from its handle at the row's right end to Hidden chats at the left: "it's not convenient
to dragg all way to the right". The whole row is draggable now (its picture: the row, not the avatar grabbed); a
click without a move still opens the chat; the handle stays, as a sign that rows move.
*Why:* the drag also orders the ★ list, and one gesture for both is simpler than a second control. Rejected: a Hide
button.

## D189 — The log from the tray; this PC's places in the ☰ menu too (2026-12-21)

The user, on the tray's "Open the app folder", "Open the backup folder": "i want also show log, and duplicate it
into burger menu". The tray has a third item, "Open the log" (kept.log in this PC's viewer for text files, its
folder when there is no log yet), and the ☰ menu a "This PC" group with the same three. The page asks
`POST /api/open` with a place's name ("app", "backup", "log"), never a path: anything else is refused
(`datafolder.open_place`).
*Why:* names, since a page that could open any path on this PC would be a way for anything reaching the page to run
things here. Rejected: paths.

## D188 — The searched words together come first (2026-12-21)

The user, searching "green door" for a lampwick post that has it as written: "why it's not top post?", "it's only roughly
after 15% scroll" (14th of 122). Results holding the words together, at most two words apart in any order
(FTS5 NEAR), now come before every other: before those with the words apart, and before anything found by meaning
alone. The post: 5th archive-wide, behind other texts with "green door" side by side; 1st with `in:`/`from:` lampwick.
*Why:* word ranking favours short texts holding both words anywhere, and the merge with meaning put results by meaning
between.

## D187 — A filtered search by meaning ranks the filtered messages (2026-12-21)

The user's searches by meaning with `from:"lampwick"` found nothing. With filters,
the passages of the messages they keep, and the texts found in their files, are now ranked one by one (`within`:
a chat's 1,792 in 0.2 s); a filter keeping more than 30,000 messages falls back to the archive's nearest, twenty
times as many, filtered after. Found then: 30th to 65th, by meaning.
*Why:* the archive's nearest 100 passages (of 341,000) were taken, then filtered, and lampwick's post, 33rd of
lampwick's own 1,792 passages, was not among the 100.

## D186 — from: is who it is from (2026-12-21)

The user: "search quality is bad i can't find" (`from:"lampwick" ...` for lampwick's own post), "leteral match failed"
(`green door from:"lampwick"`: 0 results). `from:` now means who it is from, as in Telegram: the sender (a person in a
group, a channel posting: `messages.sender_id`) or, for a forward, the original's chat or person; `-from:` leaves out
both.
*Why:* `from:` had meant forwarded from alone; a channel's own posts were never `from:` it.

## D185 — vcpkg builds release only (2026-12-21)

The user, on CI's log of a cold build ("Building x64-windows-dbg", then "-rel", for SPIRV-Tools, then shaderc):
"build is here", "same here". vcpkg built every package twice, debug and release; kept links release alone. Our
triplet (`scripts/triplets/x64-windows.cmake`) now sets `VCPKG_BUILD_TYPE release`, and the three parts built
through vcpkg (TDLib, whisper on Vulkan, llama.cpp) read the triplet in their stamps, so a change to it builds them
again (before, it would have been missed). Rebuilt here from it: the 21 DLLs and programs are the same bytes as
before (D124).
*Why:* nothing of kept's is debugged through vcpkg's packages, and a cold build (CI's first, a new PC's) took about
twice as long for it. Rejected: keeping debug for later debugging.

## D184 — Words found in their other forms; a result by meaning shows the passage it came by (2026-12-21)

The user: "кстати хорошая идея подсвечивать то что найдено", then "188 both". (a) A searched word loses a common
Russian ending (cases, numbers, adjectives' agreement; an English plural's s) and is found by its beginning
(`smart.stem`, `smart.term`): "проект" finds "проекта", "проектов", "проектинг"; a stem under 4 letters stays whole
(the last word still by its beginning, as it is typed); a word in quotes stays as written; words left out (-word)
stay as written. The cards mark each matched word whole, from the stem to the word's end. (b) A result found by
meaning alone had nothing to mark (48 of 50 for "проект дизайн"): the search now keeps which passage of which
text matched (the message's, a picture's text or description, a transcript) and shows it as the result's snippet,
220 characters around the first searched word in it, the words marked, and where it was when not the message's own.
*Why:* a light cut of endings: a full Russian stemmer is a dependency or a few hundred lines of rules; cutting the
common endings and matching by the beginning finds the forms people type, and spelling variants ("прожект") are left
out: fuzzy matching is slower and noisier. Rejected: a stemmer.

## D183 — A reply is found by the words it quotes (2026-12-21)

The user, beside Telegram's results for "проект дизайн": "а телеграм нашел". The post Telegram found was in
the archive, but its words were in the part of another message it quotes (`reply_to.quote`), which the word index
left out. A reply's quote is now part of its searchable text (`raw_messages.plain_text`); the card shows it already.
The index's text has a version, derived.sqlite's user_version (`archive.INDEX_TEXT`, 1): an index made before is
brought to it once when kept opens, re-indexing only the messages with a quote (141 on the user's archive, 2 s to
find); a derived.sqlite made new carries it.
*Why:* a version: the 141 rows change, the other 316,826 do not, and a full rebuild takes minutes. Rejected: rebuilding
the whole index.

## D182 — Times that sync wrote as Unix seconds, made ISO again (2026-12-21)

Found by the type checker (D181): sync.py defined `_now` twice, and the later one (Unix seconds, for the incremental
sync's cutoff) replaced the earlier (an ISO 8601 time), so every row sync wrote since got digits for its time: on the
user's archive 64,874 of 103,105 file rows, 3 chat pictures, 1 recovery. The readers expect ISO: a chat was not seen
as syncing from its file changes, orderings by these times mixed digits with dates, the picture check took such
rows for old. Sync writes ISO again (`_stamp`, the cutoff keeps `_now`), and archive schema 41
(`archive_0041_iso_times`) rewrites a value of digits alone as the ISO time it means, leaving every other value.
*Why:* an upgrade: left as they are, the readers would go on misreading them until each row is written again, which for
a stored file is never. Rejected: leaving them.

## D181 — Types checked by ty; every function annotated (2026-12-21)

The user: "btw it's better to annotate all types and check it", "ok ty" (Q186, Q187). ty 1.2.0, pinned by hash in
`requirements-dev.txt` like ruff (D174), checks `src`, `scripts` and `tests` (pyproject.toml `[tool.ty]`). On the
code as it was it found 392 problems (133 in src, 7 in scripts, 252 in tests: mostly an optional value used as if
present, and dicts typed narrower than they are used). In three stages: src and scripts pass ty, and CI runs it;
ruff's ANN rules on for src, its 516 missing annotations added (`Any` allowed, ANN401 off: JSON-shaped data is
`dict[str, Any]` honestly); then the tests. Stages 1 and 2 done the same night (five agents, one area each):
ty and ruff pass on src and scripts, CI runs both.
*Why:* ty is one binary from ruff's publisher, no dependencies. Rejected: mypy, which needed five packages more (Q186).

## D180 — Telegram's part starts when the store is unlocked during a background run (2026-12-21)

The user, on "Telegram waits: the secret store is locked" (it had been unlocked meanwhile): "saying that telegrams
waits". A background run looked at the lock once, at its start; locked, it left Telegram's part out and showed the
note for its whole length (the search index: 28 more minutes). Now, while its offline steps still have work, it
looks every 15 s: once the store is unlocked the note goes and Telegram's part starts in the same run; when the
offline work runs out while still locked, the run ends as before.
*Why:* within the run: the next starts only after it ends and the scheduler's idle wait, so an unlock could wait an hour
for nothing. Rejected: the next run.

## D179 — The code formatted by ruff, once, and kept so (2026-12-21)

The user: "185 yes". `ruff format` (Black's style, 120 columns) rewrote 212 files in one commit of nothing else
(654d0ef), listed in `.git-blame-ignore-revs` so `git blame` and GitHub's blame view skip it; CI checks
`ruff format --check` beside `ruff check`. The specs' Markdown is left out (its code examples are prose).
*Why:* once and all: a mixed commit hides its real change in the formatting, and blame can skip one commit, not a
hundred. Rejected: file by file as they change.

## D178 — A release is published by CI from its tag (2026-12-21)

The user: "yes you can buidl every commit but release should be on tag". CI builds every push (D175); a pushed tag
vX.Y.Z also runs a release job, the only one that may write to the repository: it takes the zip this run built and
runs `publish.py --ci-release`, which checks the tag is this version's and the zip this commit's, then makes the
release as the script did (title, notes from releases/<version>.md, the SHA-256 section, read back). `publish.py
--publish` now checks, builds and tests here, then tags and pushes the tag only; `--draft` stays local. Pushing a
tag remains the user's word (publish only when told).
*Why:* CI's zip is built from the tagged commit on a clean machine, from the pinned sources; the build is reproducible
(D124), so it is the same bytes a user can make. Rejected: the release built here.

## D177 — A search's model kept loaded (2026-12-21)

The user: "prtty slow" ("Search: opening... 10 s"). The log said why: a search started `llama-embedding`, which loaded
the 4B model for the query each time (8.4 and 11.3 s); the setting's default, "inside the viewer", was never built
and fell back to that. Now serve keeps the query's model in a llama-server (`vectors.LlamaServer`: embedding mode,
the CPU, 127.0.0.1, a random port and key), started on the first search or as soon as the search box is focused
(`/api/search/warm`, so it loads while the words are typed), unloaded after 30 minutes without a search, ended with
serve. Measured on made-up text: its vectors and llama-embedding's agree (cosine 0.99993), so the index made by the
tool is searched as before; loaded in 3 to 6 s, then about 1 s a query. A command still runs the tool. Through the
embeddings module's services (`search-keep-loaded`, `search-warm`): the viewer names no module. The same experiment
answered "does semantic search works for different languages alike?": a Russian query scored 0.82 against the same
sentence in English, 0.86 in Russian, 0.73 in German, and 0.21 against unrelated text in either language.
*Why:* the server is built and proven (picture reading), a crash in it cannot take the viewer down, and it ends with
serve on its own. Rejected: the model inside the viewer (llama.dll through ctypes).
*Amended the same night:* it did not end with serve (only a job's process is tied to its helpers, D089; serve is
not, so its own jobs can stop and save) and held llama's DLLs: the next install removed kept's Python, then
stopped on them, and kept could not start until installed again. Now the server alone is put in a kill-on-close
job object of serve's (`children.end_with_this_process`), and the install refuses, before it removes anything,
while any program runs from the program folder (it names them).

## D176 — The offline steps by rank: the search index first, X's translations last (2026-12-21)

The user: "я хочу понизить приоритет перевода линков из твиттера. если есть незагруженные сообщения или нескачанные
файлы они более приоритетны", "также поисковый индекс важнее поиска людей и распознавания картинок". A step has a
rank (0 unless it says): text in pictures and faces 1, X's translations 2. In a run, a step waits between its
batches, and gives up the graphics card, while a step of a lower rank has work it has not tried (its work left, not
whether it runs: the search index runs until text in pictures ends, as it indexes what that finds); across kept's
processes the card's queue takes the lower rank first, then the shortest work (D089). X's translations also wait
out the background run's Telegram passes (messages, then files): they run in its last round.
*Why:* ranks: the search index's backlog was the longest after a big sync, so text in pictures went first for hours; the
user's order is about what matters, not what is quick. Rejected: the shortest work alone.

## D175 — The build on GitHub's Windows machines, with a cache (2026-12-21)

The user: "запиши в туду что надо будет сделать билд на гитхаб сиай", "вопрос только как сделать его для винды",
"for ci yes we should use cache", "yes, let's target to 2025" (Q182, Q183). `.github/workflows/build.yml` on
`windows-2025-vs2026`: a job that runs ruff and the tests with coverage, then one that runs `scripts/build.py` (the
native parts, then the app tested on its own Python) and keeps the app zip as the run's artifact (14 days; never
published from CI). The cache keeps the parts' outputs and stamps, vcpkg's installed packages and its binary
archives, keyed by the submodules' commits and every file the stamps read; it is restored from the newest entry and
saved after every run, a failed one too, so a long build that breaks late is not built again from nothing. The
actions are pinned by commit (Q182); the checkout keeps no token. The build scripts found Visual Studio 2022
Community at a fixed path: `scripts/vsdev.cmd` finds Visual Studio with vswhere and takes the MSVC 14.44 toolset by
name, which the 2026 image has too; every part's stamp reads it. Rebuilt here through it: the 21 DLLs and programs
are the same bytes as before (D124).
*Why:* the newest image with the old toolset has the same compiler as this PC, on the image GitHub keeps longest.
Rejected: windows-2022.

## D174 — ruff and coverage.py, development tools only; the code passes ruff (2026-12-21)

The user: "ты покрытие тестами считаешь? используешь линтер форматтер и стайл чек стандартный для питона?" (neither:
pyright's settings for the editor only), "which one recommended?", "ok ruff is better", "yes" (Q181, Q182). ruff
0.17.6 and coverage 7.18.0, pinned by their wheels' SHA-256 in `requirements-dev.txt`, installed into `.venv` only:
the app stays on the standard library (D003). `ruff check` passes on src, tests and scripts with pycodestyle,
pyflakes, import order, today's idioms, bugbear and simplify (pyproject.toml): 332 fixed by ruff, the rest by hand,
among them a loop variable shadowing the `icon` module in tray.py, 13 `zip()`s of lists meant to be equal now
`strict=True` and 6 neighbour pairs `itertools.pairwise`, 49 lambdas given names become `def`s. Set aside: long
lines (with the formatter, Q184), SIM108 (an if/else with a comment per branch reads better), nested `with`s in tests
(they show which lock holds inside which). Coverage on 2026-12-21: 76% of lines and branches (18,169 statements);
untested: the export reader (sources/telegram/exports.py, 428), ONNX's binding, the CLI's data and steps groups.
*Why:* ruff is one binary with no dependencies and does what those three (black, flake8 and isort) and their plugins do
(its formatter is Black's style), and each package more is one more trust analysis and supply-chain risk. Rejected:
black, flake8 and isort.

## D173 — The home page: its state in one column at the right, how long ago it was read, the chat in Telegram (2026-12-20)

The user: "align all messages to the rght so it will be aligned foreye scan and add in human readable form how long
ago was read. like "2d ago"", "add telegram link somewhere to the right of name", "should be не сильно привлекать
внимание". A row's coverage (✓ all messages, gaps, older not loaded) and a new part, how long ago a sync last read
the chat ("read 2d ago": `units.ago`; the time itself on hover), stand at the row's right, under its dates, one
column down the page; what is pending or failed stays at the left. After the chat's name, a quiet ↗ (faint, plain
under the pointer) opens it in Telegram: a person by @username (t.me) or id (tg://user), a channel or supergroup at
its newest kept message (t.me/c); Saved Messages and basic groups have no address from their ids. The address is
the source's to give (a `chat-link` service; the core knows no Telegram address). It costs the home page a lookup or
two per chat (140 -> 184 statements, the speed baseline written again).
*Why:* a ↗: Telegram's logo is a brand mark, loud on every row; the arrow says "elsewhere" and stays out of the way.
Rejected: Telegram's logo.

## D172 — kept's icon says the level, a run and the lock, in the tab and the tray (2026-12-20)

The user: "кстати почему то фавиконки нет", "в заголовке хорошо быть иконку сделать динамическую", "чтобы видно было
залочено или нет", "запущено что-то или нет", "в трее тоже", "залочено запущено и уровень". One drawing
(`viewer/icon.py`, the tray's disc and page of D073): its fill is the background work's level, like a gauge (Full
power all teal, Low its lower half, Off grey); a green dot at the upper right while a job runs; the padlock of D142
over the lower right while the secret store is locked. The tray checks every 3 s (its tooltip says the same in
words); the page starts with the icon of the moment (`/favicon.png?level=&running=&locked=`, each state its own
cached file, made as a PNG here) and the header's ☰ menu looks every 10 s, in view or not (`/api/glance`, which
replaces `/api/vault/open` for it), so a tab in the background shows it too.
*Why:* the level as a fill: three colours mean nothing until learned, and amber is the padlock's; a gauge reads at once.
Rejected: a colour per level.

## D171 — Each chat's change counters, kept by triggers (2026-12-20)

The user: "fix it" (the speed tests' first finding, D170). Whether a chat's derived results are still good was told
by counting the chat's rows (its events, its pictures' fingerprints, its files by status) and reading the newest
version's rowid through an index of the chat: 823 of a chat page's 887 thousand SQLite steps in a chat of 20,000
messages, some 60 ms a page in the biggest real chat. Now triggers count each change as it is written
(`store/changes.py`): `chat_changes` in the archive (firm: a version, an event, a tag of the user's; noise: a file's
status, a link capture) and `derived.fingerprint_changes` (a trigger writes in its own database only); the stamp is
a few one-row reads. A counter starts at the clock (ms) and counts up, so derived.sqlite made again never gives back
a number a result kept on disk was stamped with. Archive schema 40 (`archive_0040_change_counters`). The newest page
of that chat: 887 -> 65 thousand steps; the size test passes.
*Why:* every writer (sync, the steps, the importer, the overlays, the doctor) would have to remember a stamp; a trigger
cannot be forgotten. Rejected: a stamp kept by the code that writes.

## D170 — Speed in the tests: costs that are the same on every PC (2026-12-20)

The user: "also i want benchmarks to be in tests to catch performance degradation early". `tests/test_speed.py` runs
every operation of scripts/benchmark.py on a made-up archive shaped like the real one (`tests/made_up_archive.py`:
40,000 messages, Saved Messages forwarded from 2,500 sources, pictures with their files, links, edits, copies;
seeded, recorded through the real store, cached in the temp folder by a key of the generator and the schema: 10 s a
run, a minute when made) and compares each with `tests/speed_baseline.json`: SQLite's virtual machine instructions
(`set_progress_handler`), statements, the answer's size, first (results made) and again; a 10% margin; time only as
a backstop (4 times, plus 150 ms). A second test checks a chat's page costs no more in a chat twice as big; it found
at once that it does (`chat_stamp` counts rows: 30-TODO), so it stays an expected failure until fixed.
*Why:* counted work: times differ by PC and by what else runs (kept's own background work), so a time limit tight enough
to catch a 2x regression fails by chance, and a loose one catches nothing; instructions and statements are the same each
run, and a full scan, a sort or a query per message shows in them at once. Rejected: timed work.

## D169 — Finding people offered in the setup guide, apart from the levels (2026-12-20)

The user: "also don't forget to add faces to initial setup". The guide's step "Photos, videos and search" ends with a
switch, *Find people in pictures*, off until turned on; on sets `faces.enabled` and queues the Faces download (59 MB),
as a level queues its models. A module declares what the guide offers (`registry.Offer`: its switch, its words, its
models), so the guide (core) names no module; `kept setup offer people [--off]` does the same.
*Why:* a switch of its own: faces are biometric data (D144), found only when the user asks, whatever else they chose.
Rejected: part of Recommended and Best.

## D168 — A place a text names is a link there (2026-12-20)

The user, on the People page's "turn it on in Settings > People": "if you have a reference should be clickable right
away, what the point of telling people without letting to navigate". The page's own texts write their links
(Settings > Chats, Settings > Media storage, Windows' sign-in options, X's export page); the texts the server words
for the command line too (This PC's checks, a module's state, the Doctor's notes, the People page's state) go
through `places.js`'s `linked`, which makes "Settings > People", "Settings, Data and models", "Data and models" and
"the Secrets page" links (`/settings#faces`...). The Settings page scrolls to a part named after `#` while open too.
A test keeps `places.js` naming every section of the Settings page.
*Why:* a helper for the server's texts: the same words print on the command line, where a link is noise. Rejected: links
in the texts.

## D167 — SQLite's statistics, measured first (2026-12-20)

The user: "ANALYZE ... can you do it?", "and benchmark in case we could find ways to improve". `scripts/benchmark.py`
copies a data folder (the archive and derived.sqlite; media linked, read only), times what a user waits for, and
with `--analyze` alternates rounds without and with statistics on the copy, listing the plans that changed. With
them (median of 9 runs each, the real archive): the home page 217 -> 109 ms, All chats 687 -> 399 ms, the status
numbers 149 -> 90 ms, the Timeline 463 -> 315 ms, a chat's newest page 255 -> 160 ms, tag counts 925 -> 558 ms: a
message's files were looked up through `message_files_pending` (status, chat), every stored file of the chat read,
instead of the key (chat, message). Slower with them, then fixed: the rail's file counts started from the chat's
every message (now from the files waiting or failed, `CROSS JOIN`: 50 ms); the search by meaning (0.5 -> 0.7 s): the
statistics are not gathered for derived.sqlite. `archive.optimize`: `PRAGMA optimize` on the archive and the media,
sampled (`analysis_limit` 1000: 0.5 s), when serve starts and after each background run.
*Why:* with `optimize`, the statistics follow the data as it grows, gathered only where they went stale. Rejected:
ANALYZE once.

## D166 — Reading the archive through connections kept open, mapped into memory (2026-12-20)

The user: "is it possible to cache messages? we could have settings for it to speedup even more". Serve's pages
opened the archive anew for every request: SQLite's 2 MB page cache started cold each time, and the files were
read through it. Now serve keeps its read connections open (`store/reader.py`, a pool of up to 8, POOLED in serve
only: a command reads once, and tests must let their archives go), and maps each database file into memory, up to
`viewer.read_memory_mb` (Settings, Viewer, "Memory for reading the archive", 2 GB by default; 0 turns it off).
Measured on the real archive (1.3 GB, its search index by meaning 1.8 GB): a chat's page 0.25 -> 0.15 s, the
Timeline 0.50 -> 0.40 s, a search for a word 3.9 -> 0.76 s (meaning: 1.8 -> 0.5 s with the vectors mapped). Search's
results take their chats' derived results as they are when recent, as the Timeline does (each chat's state looked
at cost 35 ms a big chat).
*Why:* mapped pages are Windows' file cache, shared by the connections and given up when another program needs memory; a
page cache is each connection's own, never given back (each keeps 16 MB). A page's cards depend on its chat's files,
captures, tags and blocks; the connections' cache is always right, a page cache only as right as its invalidation.
Rejected: a bigger page cache; a cache of whole pages (yet).
*Also measured, not done:* ANALYZE (the planner has no statistics: `CROSS JOIN` fixes the one plan it got wrong);
VACUUM (no free pages: nothing to reclaim, little to gain).

## D165 — A forward stands at its original's time (2026-12-20, Q175, Q176)

The user: "I tend to move it to original date's time. In that case we can join together and hide duplicates more"
(the investigation in 30-TODO: 50,017 forwards, 90% forwarded the same day, 1% two years or more later). Each message
has a `place`, the time it stands at: its own, or a forward's original's (`origin_time`, `forward_info.date`, kept
when it is recorded). Settings > Copies: "Forwards at their original's time" (on) and "Move a forward back at most"
(0 days: no limit); a chat's own setting turns it off for that chat (Q175: "configurable, by default for all"; Q176:
"by default no limit"). A chat's pages, its rail, the date filter and the Timeline go by place; a moved forward's
card says "forwarded <its own time>"; an automatic group is drawn whole at its first member; a hole in the history
is looked for between messages at their own time. Links keep their numbers: "before N" is the message N, or for a
number that is no message, its neighbour by number (`_cursor`).
*Stored, kept by the store:* schema 39 adds the two columns, `place_rules` (the settings' rules: chat 0), two
indexes (a chat's pages; the Timeline's) and a trigger placing every new message by the rules, whoever writes it;
`places.refresh` places them again when a rule changes (the settings page, `kept settings set`, a sync's start
for settings.toml), `refresh_chat` when a chat's switch does. On the real archive: the upgrade 3.4 s; a rule's
change 0.3 s; a page 0.2 to 2.4 ms, read from the messages in place order (`CROSS JOIN`: SQLite otherwise read the
chat's every version and sorted them, 0.4 s).
*Why:* stored: the Timeline sorts every message; without an index each of its pages would sort 316,967 rows. A trigger:
an import writes messages too, and one place decides. Rejected: worked out per page.

## D164 — The Jobs page says who holds what (2026-12-20, Q174)

`kept jobs list` printed the record's holders and waiters (Limits, Steps); the page had only the queue's "waits for".
The Jobs page now has **Who holds what** above the queue: each named lock (Telegram's session, a chat by its title,
the search index), whether its holder reads or writes it (D150), and each step's turn on a graphics card (its memory
and card), each row naming the run (a link to its log) and what it does; the waiting ones under "waits for".
`jobs.turns()` gives both the page and the command the same rows (`describe` names a chat and the index now).
*Why:* above the queue: the queue says what waits; this says for whom.

## D163 — Quieter runs of messages: each card says what changed since the one above (2026-12-20, Q174)

The user (2026-12-16, with screenshots): "very distractive: if the user is the same we could hide the title
information but allow to see it on hover; same for a chat discussion", "message numbers are even incremental". In a
list, a card now folds what the card above it said: the date once a day (then only the time), the number when it is
the previous one + 1, the sender for consecutive messages by one person, "Forwarded from X" for a run from one origin
(its `key`), the Timeline's chat for a run of one chat. What is folded is the header's tooltip ("... (said once
above)"). `web/components/quiet.js` marks the cards (same-day, next-no, same-sender, same-origin, same-chat), the
stylesheet hides what they name; the list folds right after cards land, before it measures the page, and its first
card keeps its marks (a page trimmed above it would otherwise make it grow out of sight and move the view).
*A card names its sender now:* it never did, and in a group who said what is the point; in groups and private chats
(`SHOWS_SENDER`), not in a channel (it is the channel) nor in Saved Messages (it is you). The neutral item has a
`sender` ("user:ID" or "chat:ID", D060), Telegram's from `sender_id`.
*Why:* folded, since a faded part keeps its space, and the run stays as tall as before; the tooltip, since a header
growing under the mouse moves what is below it. Rejected: faded; shown on hover.

## D162 — The command line takes nothing from the viewer (2026-12-20, lean core item 17b, Q173)

`kept status`, `kept errors list` and `kept setup ...` read the viewer's Archive, its status and errors data and the
setup page's functions; `kept messages search` its search (`viewer/smart.py`). Now the read-only reader is the
store's (`store/reader.Reader`: the connection, a chat's container id and title, a person's name; the viewer's
`Archive` extends it with what the pages draw); the archive's numbers and failures are `store/status.py` (the viewer
adds the live progress's sentence and bars, `progress_view`, to its own `status_data`); reading the live progress
files is `core/progress.live_states` and the log's recent warnings `core/log.problems`; the search is
`store/smart.py`; the setup guide's state and choices are `kept/guide.py` (beside upgrade.py: it knows the store,
the vault and the install), its page keeps `page_html`. A test fails when cli/ imports the viewer but for `kept
serve`'s start, or core, store, runs or steps import it at all. The layers and their rules, each with the test that
keeps it, are in DEVELOPMENT.md ("The lean core"), as the user asked ("for lean core i want some kind of architecture
documentation").
*Why:* `kept/guide.py`: the guide changes settings, the vault's Windows Hello key and the install: above the store, as
the upgrade is. The reader in the store: it is the archive's reading. Rejected: core/ for both.

## D161 — The Timeline's first visit: one computation at a time, and made ahead (2026-12-20, Q173)

A chat's derived results (grouping, stored files, tags, tag counts; `remembered`) took 1.5, 0.8 and 0.85 s for the
biggest chat (70,748 messages) alone, but 10 to 19 s in the log: the Timeline's requests computed the same result at
once (one chat's tags four times in parallel at 03:13, 2026-12-20), each slowing the others. And every install made
them all again (the code's stamp). Now: one computation per result at a time, a request finding it under way waiting
for it (`_one_at_a_time`); and serve's warmer makes them ahead, 20 s after it starts and then every 5 minutes, the
most recent chats first, skipping what is still good (a round with nothing to make: 0.2 s for 57 chats), not while
the background work is off. *Not done:* stopping on the server a
request the reader left (a rail jump replaced by the next): with one computation at a time, its result is the next
request's.
*Why:* in serve: serve owns the cache and its code's stamp; a job of another build would make results serve throws away.
Rejected: the background run (the to-do's idea); a cheaper chat stamp (0.2 s for every chat: not where the time goes).

## D160 — Stop kept from the page and the command line (2026-12-20, Q173)

The tray's Stop serve was the only way to end serve (D153 wants every action on both sides). Serve now writes
`rebuildable/run/serve.json` (its process, address and the page's write token; mode 600; removed when it ends), and
answers `GET /api/serve/stop` (the runs it started, which stop and save; the queued jobs, which wait) and `POST
/api/serve/stop` (`confirm: true`), which ends it as the tray does. `kept stop [--yes]` reads the file, says what
stops, asks, sends the stop and waits for the process to end; Settings > Stop kept (<kept-stop>, above Remove kept)
does the same.
*Why:* the agent is another process, with no way to reach serve but serve's own address and token, which this file gives
directly. Rejected: through the key agent (the to-do's first idea).
*The run files in the data folder:* serve's beside its environment's data, the agent's (`agent.json`, in the profile
until now) beside the secret store it holds: a viewer started from the source tree (dev-data) took the installed one's
agent file when they shared the profile's, and on ending left it naming a dead process.

## D159 — A profile picture's download is checked against its photo (2026-12-20)

The user: a group's picture in Kept was not the group's. The pictures of chats and people that messages mention
are downloaded by the file id in their chat or user object as saved earlier; after a new login (12-18) that id
named another file, stored under the group's photo id. `store_small_photo` now checks the answer's unique id, as
message files' downloads do (`WrongFile`), and renews the id from the photo's remote id. Pictures
stored before this fix are not known to be right (161 of 1,972 chat pictures are also a message's file). *Their
repair (Q171):* the job "Check the pictures" (`kept telegram pictures`, sources/telegram/pictures.py) downloads
every stored picture again and replaces the ones that differ; a picture now without one, or out of reach, stays. It
notes when it began (`meta` pictures_check_from), so a stopped run goes on with the rows not written since.
*Why:* the saved id is right within a session, and the check costs nothing; the pictures of chats never synced (forward
sources) and of people would stay wrong if repaired only on each chat's next sync. Rejected: always asking
`getRemoteFile` first; only on each chat's next sync.

## D130 — The main page: ★ chats in the user's order; the eye merged into the star (2026-12-18)

The user: "in all chats a button like favourite to show chat on the main page", "on the main page I want to
manually reorder chats like I have in chat messages" (Q148: the main page shows the ★ chats; Q149: every chat
in the user's order, unstarring to the top of the other list, starring to the bottom of the ★ one; Q150: the
star and the eye merged, the others folded under Hidden chats as before). One switch per chat, `favourite`: an
archived chat is ★ unless unstarred (so an Archive, a sync or an import shows the chat without a second click),
a chat not archived is ★ once starred (it shows with its Archive button). Its place in its list is
`home_order`, a chat setting the page keeps (internal: not in the chat's dialog nor `kept chats set`); a chat
never dragged comes after the dragged ones of its list, the most recently active first. Each row has a ⠿ handle
(dragging within its own list, as messages in a chat, D023) and its ★; All chats has the ★ on every row, and its
Archive stars the chat. The Timeline's switch shows the ★ chats only. The background run works through the
chats in this order, the ★ list from the top first (the user: "higher priority chats will receive updates
first"). *Later the same day:* no star on the main page ("main page is favourite by definition"), and the
messages' own drag handle on each row's right edge. Archive schema 36 turns each chat hidden with the eye into one not
starred; nothing else moves.
*Why:* the user merged them; the default (archived means ★) needs no row for the many, and a new archive shows at once.
Rejected: two switches (★ and the eye); storing ★ for every archived chat.

## D158 — The settings' catalog and layering in the core (2026-12-20, lean core item 17a)

The settings' declarations (SECTIONS, SETTINGS), their checks, `change` (kept in `overlay_settings`), `state`, this
PC's `health` and the known mirrors lived in viewer/settings_page.py, which the command line, the background run and
the setup guide imported to change a setting. They are now core/catalog.py; settings_page.py only shapes them for the
page (and names them again for the viewer's own callers). The background run imports nothing from the viewer.
*Why:* core/catalog.py: settings.py reads and layers the files (436 lines); the catalog is the page's and the command
line's description of them, another 400. Rejected: core/settings.py (the to-do's place).
*Left (17b, 30-TODO):* cli/manage.py still takes the Status and Errors data (viewer.Archive, status_data, errors_data)
and the setup guide's state from the viewer.

## D157 — The build and the install know no store, vault or agent (2026-12-20, lean core item 19)

core/build.py read the archive's and the vault's formats, core/install.py asked the key agent's client whether it
still ran. Now `formats()` lives in kept/upgrade.py, which compares the data's formats and knows both already;
the build script hands them to `build.for_release`. The install waits through `processes.agent_running()`: the
process the agent's file names (its place, `config.agent_info()`, shared with keys/agent.py). A test keeps both
files free of the store and the keys.
*Why:* they are no modules (not in installed.py, which D152 enforces), and a registration only counts once something
imports them: the upgrade record could then miss the archive's format. Rejected: the store and the vault publishing
`formats` as modules do (the to-do's way).

## D156 — The Doctor asks each module what cannot run (2026-12-20, lean core item 18)

runs/doctor.py read the settings by step name to say "on in Settings, but cannot run here" (OCR, Whisper for
videos and for voice, the search index). A manifest's `doctor` hook, (settings, the step names that came) ->
[(key, what, unit, why)], says it for the module's own steps; the Doctor asks every module and names none.
People has one too: finding people on, its models missing (before, nothing was said).
*Why:* OCR's health checks Windows OCR alone, not whether any engine of the list runs. Rejected: each module's `health`.

## D155 — The manifest's shapes beside the registry (2026-12-20, lean core item 16)

A module took its shapes from the frames that use them: `Action` from cli/tree.py, `Job`, `Param` and `CHATS` from
runs/jobs.py, the word readers from cli/options.py. They now live in core/shapes.py, beside the registry; the
modules (steps, extensions, sources) import them from there, a test keeping it so. The frames import the same
ones from core/shapes.py, so their callers (`tree.Action`, `jobs.Job`, `options.option`) keep working.
*Why:* the frames use the shapes themselves; only the modules had to stop reaching into them. Rejected: dropping those
names.

## D154 — Each module declares its models (2026-12-20, lean core item 15)

steps/models.py named every module's models (Whisper, the embedding and vision models, the Faces models) and
which settings need each. Now a manifest's `models` holds the module's Model entries, each with `needed`
((settings) -> why, or ""); models.py keeps the machinery (resume, SHA-256, a file inside a zip) and gathers the
catalog from the registry the first time it is asked (`MODELS`, filled lazily: the modules import models.py for
File and Model). The core's Download a model job is made with the modules' jobs, its choices from their models.
`needed()` answers as before for 648 combinations of the settings; the six models and their pinned files are the
same.
*Why:* lazily: the jobs file and models.py load before any module, and a module imports them. Rejected: at import.

## D153 — Every command in the UI and on the command line (2026-12-20)

The user: "every single command should be available both in UI and CLI, walk over it and synchronize" (D093 said
the UI's on the command line; this adds the other way). An inventory of both sides (80-COMMAND-LINE) found:
- **On the page, not the command line:** the main page's lists (`kept chats home|move|star|unstar`), the background
  level (`kept background show|off|low|full`, its tips now `power.TIPS`), a secret saved or removed (`kept secrets
  put|remove`), one person's faces and a face moved (`kept people faces|move`), Compare's result and Recycle Bin
  (`kept compare result|recycle`), the X exports found (`kept x exports`), the guide's install and Windows Hello
  steps (`kept setup install|hello`), Remove kept (`kept uninstall`, not while serve runs).
- **On the command line, not the page:** Log out of Telegram (the Secrets page's Log out…, confirmed; it and the
  command now refuse while Telegram's session is open, where the command used to delete TDLib's database under a
  sync), the models hashed again and moving a kind of file by hand (jobs: Check the models, Move files out of / into
  the database, with a job parameter of one word, `text`), where the files are (Data and models).
What only one side can do, by its nature, is listed in 80-COMMAND-LINE; the tray's Stop serve is left (30-TODO).
*Why:* jobs for the models' check and the moves: they read gigabytes; a job has its log and its Stop.

## D152 — Only the installed modules count (2026-12-20, lean core item 14)

A module registered itself when imported, so one left out of installed.py still counted if anything imported it.
`registry.modules()` now keeps the manifests registered from the packages installed.py names; any other is left
out (logged). A test registers its made-up manifests for its length with `registry.trial`. A test keeps every
module's code out of the core: a file outside the module packages importing one (`from kept.steps import speech`)
fails it (Telegram's own test stays).
*Why:* `register` runs at import time, before the build's list is read, and a refusal there would break an import.
Rejected: refusing the registration itself.

## D151 — A chat not archived yet dropped into Hidden chats leaves the page (2026-12-20)

The user, dragging a ★ chat not archived yet: "I can't drag into archived" (D147 kept such a chat among the ★,
silently). Q170 (a): dropped on Hidden chats (the button or its rows) it loses its ★ and leaves the main page, a
note saying it is still in All your chats, where ★ brings it back; nothing is downloaded. Hidden chats stays the
archived chats without ★; a hidden chat dragged up gets its ★ back as before (the user: "backward move should also
work").
*Why:* a drop that starts a download surprises; and the user asked for the drop. Rejected: archiving it on the drop (b);
refusing with a reason (c).

## D150 — Read and write locks, held only while used (2026-12-20)

A sync of one chat (16,779 messages, started 02:57) read Telegram for 49 minutes and downloaded until 06:00, then
held Telegram's session for 5.5 more hours while it read text in pictures (3 a minute) and made the search index of
the whole archive; four syncs queued behind it. Two causes: the sync closed its session only after its offline steps
ended, and the queue counted a running job as holding what it declares (`Job.holds`) for its whole life. The user:
"you should not lock a resource you are not writing", "let's distinguish read and write locks" (Q168: a).
- **A limit is taken to read or to write** (`limits.take(..., mode=)`): readers share; a writer is alone (or one
  of `slots`); a reader waits for a writer holding it or waiting ahead (writers are not starved). One run never waits
  for itself but for a second writer.
- **Held only while used:** a job counts as holding what it declares until its process takes it; once it lets go,
  it holds it no more, and the queue starts the next.
- **Telegram's session** (to write, as before: TDLib opens its database once) is held while Telegram is asked: a
  sync closes it when the last chat's downloads and chat refresh end; that chat's offline steps go on after. An
  earlier chat's steps stop after their batch when the next chat's turn begins and run again once the session is
  closed.
- **`chat:<id>`:** a sync's (and a link capture's) Telegram part writes it; a step of one chat reads it for each
  batch, without waiting: when another run writes the chat, the step leaves its work to that run, whose own steps
  read what it stores.
- **`index`:** the search index step writes it for as long as it works, without waiting: a second run's leaves the
  passages to the first, which looks for new ones until it ends (a second one embedded the same passages). What it
  leaves when it ends, the background run does. Searching takes nothing: SQLite gives a reader its snapshot.
*Why:* the user's rule is about the lock, and a chat's steps still begin beside its downloads. Rejected: a longer
session hold with the steps elsewhere (a separate job for them); letting an earlier chat's steps run beside the next
chat: one runner per chat, each loading its own models onto a card of 4 GB; a read lock for search: a search would wait
behind an index of hours.

## D149 — A faster Timeline, and a bottom line saying what loads (2026-12-20)

The user: "timeline open is really slow, can we make it faster? also when we're loading something I want some
signal that content is loading", "a status line in the bottom ... showing what exactly is loading and how much time
it took; after load don't remove it". Its pages took 5 to 19 s in the log while the background run stored pictures
(one page of 50 profiled: 34 s cold, 23 s warm). Now 0.65 to 0.76 s for a page whose chats were seen in the last
10 minutes:
- a duplicate group's reply check was quadratic (a list searched per member): 8.5 s; now a set;
- the Timeline uses a chat's derived results (groups, tags, files) as they are when younger than 10 minutes, without
  looking at the chat's state (seven aggregates, 0.1 s a big chat) or recalculating (every stored picture changed it:
  a duplicate scan, 2 s); a chat's own page stays exact;
- the fingerprints and the edit histories are read for the page's messages, not the whole chat's.
A first visit to chats changed meanwhile still takes seconds (6 to 9 s while the background run writes): 30-TODO.
`<kept-activity>`, on every page: "⏳ Timeline: older messages… 1.4 s" while loading, then "Timeline: older messages
· 340 ms · 60 KB", kept until the next; an error stays with its reason. The list's pages, the main page, All chats
and People report themselves (`track`); polls and background refreshes stay quiet.
*Why:* new messages and the user's own changes would wait for it to expire. Rejected: caching the Timeline's page
itself.

## D148 — Each module's commands go by its own name (2026-12-20)

Q165: a module's command group is named after the module, and only it uses that name: `kept ocr read` (was `kept
steps ocr`), `kept whisper transcribe` (was `kept steps transcribe`), `kept compare folder` (was `kept folder
compare`), `kept people list | name | merge | hide | show` (new), as `kept telegram` and `kept x` were. The core
keeps `kept steps run` (every module's steps at once) and `kept models`. The Read text in pictures and Transcribe
jobs moved into their modules under the same job names (saved schedules keep working). A test checks every
module's groups against its name. Several modules sharing one name is the user's to evaluate later.
*Why:* the user: "much cleaner" with one name per module. Rejected: merging module actions into a core group.

## D147 — A chat dragged between the ★ list and Hidden chats (2026-12-20)

The user: "I want to be able to drag chat into archived and back". The main page's handle now drops on either list:
a ★ chat dragged into Hidden chats loses its ★ and lands where it is dropped; a hidden one dragged up gets its ★
back, at its place among the ★. The folded Hidden chats button takes a drop (the top of that list) and unfolds
under the pointer; during a drag it shows even with none hidden. A chat starred but not archived yet stays among
the ★ (hidden, it would leave the page). `/api/home/order` takes `moved` and `on` with the list's order: the star
and the place in one transaction.
*Why:* the user dragged; D130 left the star to All chats. Rejected: a ★ button on each row again.

## D146 — The secret store stays open 24 hours unused, a setting (2026-12-20)

It locked itself after 15 unused minutes, silently: the background run then waited all night for an unlock (the
user: "without it I could not run it for the night ... otherwise mend job is unusable", Q164). Now `[secrets]
forget_after_hours` (24; 0: only kept stopping or Lock), on the settings page (Secret store), read again at most once
a minute, so a change applies without a restart. The store keeps its last use and compares at each check. Every
change to the store is logged with who asked, the idle lock too (469e335, D124).
*Why:* a PC left unlocked for days still forgets the key; a night of work fits in 24 hours. Rejected: no limit by
default.

## D145 — The lean core, first part: items 1 to 12 of the structure analysis (2026-12-20)

The user: "remodularizator wrote few recommendations into todo, analyze it and implement". The twelve agreed items
of 30-TODO's lean core, one commit each, the suite passing after each:
- Telegram's sync names no offline module: its "index only" run asks `registry.steps(..., accepting="text:")`,
  which asks only the modules taking text (the others' engines are not even made) (1, 2).
- A stored file's bytes and path come from the store (`media.bytes_of`, `media.path_on_disk`): OCR no longer
  borrows Whisper's helper, nor People OCR's (3).
- The card and `kept messages get` ask the registry: OCR publishes `texts-by-file` and `texts-in-files`, Whisper
  `transcripts-of`; `registry.ask` answers nothing when no module publishes them (4).
- The Doctor counts pending work through each module's step and its `doctor` line (5); one list of graphics cards,
  gpu.py's (6); the engines' phrase lives in steps/modules.py (7).
- OCR is a package, `kept/steps/ocr/`, with vision.py and readings.py beside it (8).
- No package cycle at import time: `SITES` in core/urls.py, the models asked for by the page, processes checked
  through core/processes.py (9).
- The card's helpers are the core's: core/render.py, core/message_data.py (10).
- X's import runs its steps through the registry, not a command line (11); TDLib's proxy object is Telegram's (12).
Checked on a copy of the real archive, upgraded to schema 38: the main page, the biggest chat's newest page, a
search, the Timeline, People and Settings draw with no script error; `kept messages get` shows the texts read and
heard (bug pattern 5). Items 13 to 19 wait for the user's choice (Q165-Q167).
*Why:* one commit per item: each is a small change of its own, as the analysis asked; a regression points at one.

## D144 — People: faces found by YuNet, told apart by SFace, on ONNX Runtime, grouped on this PC (2026-12-20)

The user: "can you identify person faces like Synology does? So I could merge photos into one person or extract",
"we should use model, not windows one", then Q163 ("approve", "start implementation and testing"). A module of its
own, `kept.extensions.people`, off until the user turns it on (Settings > People): faces are biometric data.
- **Finding and telling apart:** OpenCV zoo's YuNet (faces and five points) and SFace (a 128-number fingerprint of
  the face turned upright on those points), run by Microsoft's ONNX Runtime 1.32.0 through its C interface with
  ctypes (`steps/onnx.py`), on the processor, two threads, low power: 0.047 s a picture, so 35,152 pictures in
  about half an hour. The three files download as the "faces" model (59 MB stored), pinned by SHA-256; the
  runtime's DLL is taken out of its checked zip and checked by its own hash.
- **No outside decoder:** pictures are decoded by Windows (win_ocr.dll's new `wo_pixels`, EXIF orientation
  applied, the longer side at most 1280), and the models' inputs made by two plain loops beside it (`wo_planes`,
  `wo_warp`: 0.16 s in Python, 3 ms there). The arithmetic follows OpenCV's FaceDetectorYN and FaceRecognizerSF.
- **Telemetry off:** ONNX Runtime's official build reports to Microsoft by default; `ORT_DISABLE_TELEMETRY=1`
  before the DLL loads and `DisableTelemetryEvents` keep it quiet (no connection seen in a 25 s run).
- **Grouping:** a new face joins the group whose average fingerprint is most alike, from 0.45 (a setting; SFace's
  own "one person" line is 0.363: fewer wrong faces, more groups to merge by hand); a change groups all again.
- **The user's word is backed up:** `overlay_people` (name, hidden, merged into) and `overlay_face_people` (a face
  placed with a person, or taken out), archive schema 38. A face is its picture and its place left to right, so
  names, merges and moves outlive derived.sqlite and a regrouping; the faces themselves are derived.
- **The page:** /people (🧑 People in the menu): people seen in two pictures or more, ticked ones merged; a person's
  faces (its name, Hide, "Not them", Move to a named person), each linking to its message. A face is cut out of its
  picture by CSS, so no crops are stored.
*Why:* these models are small; the processor keeps the graphics card for the vision and Whisper models, and the CPU
build has no CUDA or DirectML to fetch. Rejected: the GPU (30-TODO had it); InsightFace's stronger models,
non-commercial only (Q163); Windows' FaceDetector (the user: a model; it gives boxes only, no fingerprint).

## D143 — What a component drew, only it writes; pages drawn from data (2026-12-19)

The main page's rows broke when a syncing chat was moved: chat.js rewrote a row's badge inside `<kept-home>` and the
next render stopped halfway (fde603c, bug pattern 5c). The user: "why it rewrites? isn't it reactive?", then
"identify all places that weren't yet migrated" and "implement it". Each part now draws itself from data and
owns its changes; shared news travels as events, never as writes into another's part:
- `kept-status` (each reading of `<kept-status-bar>`, which owns the status poll): the main page's rows, the
  progress bars, the message list's ends and its cards' tints, a chat's rail;
- `kept-tag` (a card's own tag added or removed, by `<kept-message>`): the sidebar's "My tags";
- `kept-coverage` (the rail's refresh while a sync runs): the head's coverage line.
New components: `<kept-status-bar>`, `<kept-menu>`, `<kept-rail>`, `<kept-chat-head>`, `<kept-timeline-head>`,
`<kept-tags>`, `<kept-all-chats>` (`/api/chats/all`), `<kept-moved>` (`/api/card/<chat>/<id>`, JSON),
`<kept-run-log>`; block editing is `block-edit.js`, started by the list. `?part=rail` answers JSON. Lists whose
rows move are keyed (`repeat`). chat.js went from 937 lines to 110: page-wide helpers only. Left on the server:
a message's history and an Instant View, plain pages no script writes into (30-TODO).
*Why:* two owners of one element is the bug itself; a guard per write would be needed again for every new one. Rejected:
keeping chat.js and guarding each write.

## D142 — The locked store shows itself: a padlock on the tray icon and in the header (2026-12-19)

After an install restarted kept, the background run said "Telegram waits: the secret store is locked" and the tray's
item was a greyed "Secret store: locked". The user: "I want to be able to unlock via UI, have some kind of lock
icon that user will see, and in the tray".
- **Tray:** while the store is locked, the icon carries an amber padlock (drawn with the icon, no image file) and
  its tip says Telegram waits; the menu offers *🔒 Unlock the secret store…*: Windows Hello's dialog, off the tray's
  thread; a store without a Hello unlock opens the Secrets page instead. The icon looks every 3 s (a timer of its
  window), so the padlock goes when the store is unlocked anywhere, and comes back when it locks itself.
- **Header:** every page has a **🔒 Unlock** button beside the menu, shown while the store is locked (`GET
  /api/vault/open`: exists, open, has a Hello unlock; nothing more), looked at every 10 s while the page is in view.
  A click unlocks with Windows Hello in place; cancelled or refused, it opens the Secrets page. The ☰ menu has a
  row under Secrets that unlocks (🔒) or locks (🔓) the store, as it stands (the user: "put here lock unlock too").
*Why:* unlocking at start means a Hello prompt popping up at every boot, before the user asked for anything; a key kept
across restarts would be on disk (D072 keeps it in the agent's memory only). Rejected: unlocking at start, unasked;
keeping the key across restarts.

## D141 — X posts and likes translated, as tabs beside their text (2026-12-19)

"I want translation for this, twitter definitely supports it" (a German liked post), Q161: "every non-ru post like
should get one". FxEmbed's post API takes the target language (`/2/status/{id}?lang=ru`, docs.fxembed.com, read
2026-12-19) and answers `translation: {text, source_lang, source_lang_en, target_lang, provider}`: X's own (Grok)
translation when X has one, else FxEmbed's translation service (checked live on post 20: provider `grok`).
- **Which:** every own post and liked post whose language is not a language of *Translation tabs*: X's language
  for it (the export's `lang`, FxEmbed's `lang`, now kept in the like's preview), else, for Russian, its text does
  not read as Russian; no language (`zxx`, `und`, mentions, media) and no text: none.
- **How:** a like not previewed yet gets the first language's translation in its preview's request (no request
  more); the step `x-translations` (low power, FxEmbed's pace) asks for the rest, once per post and language. Each
  answer is a link capture (kind `x_translation`); no translation in the answer is kept as `unavailable`, never
  asked again; an error is, a day later. The list of posts to translate is looked for once, then every 10 minutes
  (1.5 s over the archive's 133,000 X items; the pipeline asks after every post).
- **Shown:** tabs over the post's text, "Original" open, one per language, the tip saying from which language and
  by whom. The translation joins the word index (the X module's `captions` column), so a Russian search finds it.
*Why:* the user chose every post; Telegram's preview of FxEmbed's `/ru` page (D040, for linked posts) costs a Telegram
request per post, on the user's account, for 30,000 posts. Rejected: a Translate button only; Telegram's preview of
FxEmbed's `/ru` page.

## D140 — Faster pages while the background run writes (2026-12-19)

"Can we make the UI even faster?" Measured on the user's archive (197,000 messages) while the background run
downloaded: the Timeline's first page 8.4 s cold, 2.2 s warm; the main page 0.4 to 2 s for its frame and 0.6 to 2 s
for its list. Four causes, four changes:
- **The Timeline's page** joined every version of every message, then sorted them, for 50 (0.65 s): the messages
  are read in time order from a new index (`messages_in_time`, schema 37), then the latest version of those 50.
- **Counts recounted on every download:** each stored file changed the files' stamp, so the status and the chat
  list recounted every request (0.25 s). A file stored shows within 10 s; a new or failed file at once.
- **The chat list's numbers** (`archived_chats`, 0.38 s) were never kept: now from the status's held aggregates.
- **A chat's state looked at twice per request** (16 ms each, a dozen chats a Timeline page), and its stored
  files listed anew (26 ms): once per request, and the files with the chat's other derived results.
*Why:* a background cache filler is a thread recounting for pages nobody opens; the counts are kept where asked.
Rejected: a background cache filler.

## D139 — The Timeline has the date rail too (2026-12-18)

"Where's the time machine on the global timeline?" The chat page's rail, over every chat the Timeline shows (the
chats without a star left out with them): its ticks count every chat's messages and files per period, a tick opens
the Timeline at that period's first message (`after=<second before>_<max>_<max>`, a place before every message of
that second). Dragging and clicking work as on a chat's page.
*Why:* one way to move through time on every page. Rejected: a date picker.

## D138 — Liked X posts previewed: FxEmbed's answer, the files from X (2026-12-18)

Q127's plan, built (Q156: "everything, videos too"; Q157: "try X and allow FX in configuration"). Two
background steps of the X module (network: low power, D132; paced by its limits, one request at a time; a
generic User-Agent): `x-previews` asks FxEmbed's API once per liked post (`/2/status/{id}`: author, time, full
text, pictures, videos); the answer becomes a newer version of the like (append-only; `posts.content_of` leaves
the preview out, so the same export imported again is "the same"), its author the card's header, its files
pending in `message_files` (`xpost:<address>`); a deleted, private or suspended post (FxEmbed's tombstone, or
404) is not asked again; an error is, a day later; five errors in a row end the step for the run. `x-files`
downloads the files from X's file servers (a picture at its original size, a video's best MP4), then
FxEmbed's copy (`d.fxtwitter.com/i/status/{id}/photo|video/{n}`) when *Liked posts' files also through
FxEmbed* is on (off by default); a file that failed is tried again a day later. Every answer is a link capture
(kind `x_post`). The doctor counts both, so the background run picks them up beside Telegram's passes (D135),
whose syncs now take Telegram's chats only. Settings: *Previews of liked X posts* (on), the FxEmbed copy
(off). The stored files go through text in pictures, transcripts and the search index like any other. FxEmbed's
answer shape read in its documentation (docs.fxembed.com, 2026-12-18): `{code, status}`, `status` a post
(`author.name`, `screen_name`, `media.photos[]` `url`/`width`/`height`, `media.videos[]` with `formats[]`
`container`/`bitrate`/`url`, `filesize`) or a tombstone (`type: tombstone`, `reason`).
*Why:* Telegram's link preview first means 70,000 requests on the user's Telegram account; the user chose X first.
Rejected: Telegram's link preview first; FxEmbed's copy first.

## D137 — Remove kept from this PC (2026-12-18)

The guide installs kept with shortcuts (D128); removing it took deleting them by hand. Settings ends with
*Remove kept from this PC* (the installed app only): it says what goes (the program folder, the Start-menu and
desktop shortcuts) and what stays (the data folder: the archive, the secret store, the Telegram login, found
again by a later install), and waits for a tick. Then serve ends (its jobs stop and save, D127) and a script
left in the temp folder waits for it, deletes the program folder (retried while its key agent and jobs end)
and the shortcuts, then itself. Refused unless the folder is a kept program folder (kept.exe, app), or when
it holds the data. The script calls Windows' `find.exe` by its path: Git's `find` on the PATH never matched,
so nothing waited (caught by the test that runs the script).
*Why:* the archive cannot be made again; the user deletes that folder knowingly. Rejected: deleting the data too.

## D136 — A cheap look before the full count (2026-12-18)

D134's look for work every minute ran the full count of what the archive lacks (doctor.check: 15 to 40 s at low
priority on the user's archive) each time: an idle kept counted half the time. Now the scheduler first takes a
fingerprint in a few quick queries (the level and the background settings, the secret store open, how many
chats are due for new messages, the newest message, the files by state, the newest link capture); unchanged
since the last background run, which ended by itself, means nothing new to find, and no run starts. A run
stopped or failed, an unlock, or any change in the fingerprint lets the next look run in full.
*Why:* the user wants a minute's cadence; with a running count every writer would have to update it, while the
fingerprint needs no one's help. Rejected: counting less often; keeping a running count.

## D135 — The offline steps beside Telegram's passes, from the top chat (2026-12-18)

The user switched to Full power while the background run was in its links pass and the models did not start. Now the
background run's syncs run no step (`sync_chat(with_steps=False)`); the run itself runs the offline steps
beside its Telegram passes (they share nothing with Telegram), a round on what is there, then again every
minute while the passes go on (new files, or Full power chosen meanwhile: the models start within a minute), and
a last round when they end; Stop ends it at once. Each step's work goes in the main page's order ("the LLM
track should also start from the top chat"): a step says each item's chat (`chat_of`), a file counting under
the highest of its chats. A sync the user starts still runs its own chat's steps beside its downloads.
*Why:* D133 ran the offline steps after all three passes (hours, with 24 GB to download), and each chat's sync ran its
own steps inline (the messages pass even embedded the whole archive's texts in its first chat).

## D134 — Two cadences: can it run every minute, new messages every hour (2026-12-18)

The user: "there's two different cadences: re-check for messages and re-check if you can run; for downloading
new messages you check 1 hour, for can you run a job 1 minute", "both configurable", "if something is running
now don't start". *Look for work every* (`background.again_minutes`, 1): after a background run of its own,
the next starts this long after it ended (was a fixed 30 minutes), only when nothing runs; after a job the
user started, *Start after* (5) still applies. *New messages: check each chat every* (`sync_every_hours`, 1;
was 6). An unlock of the secret store starts the run at once (its Telegram part waited for it). Each look
counts what the archive lacks (15 to 40 s at low priority on the user's archive): the setting says so.
*Why:* not recorded.

## D133 — The background mend: messages, then links, then downloads, each over every chat (2026-12-18)

The user: "each job should also prioritize: getting messages should be higher priority than downloading
videos", "messages > links > downloads", "in background mend I want all chats download messages, then check
links from all chats and only then downloads", "and order inside each subgroup should be the same as order on
the main screen". The mend's Telegram part is three passes in one session: every chat with history to read or
not checked for a while, synced without its files and links; then every chat with links never asked about
(their files left for later); then every chat with files to fetch. Each pass in the main page's order (D130),
then the most to do first; the second and third passes are planned again after the ones before them (new
messages bring links and files). Then the offline steps, as the power level allows (D132).
*Why:* a big chat's videos held up every other chat's new messages for hours. Rejected: one chat at a time (as before).

## D132 — Three power levels: Off, Low power, Full power; every job and step marked (2026-12-18)

The user: "three levels of background jobs both in tray and on the site: disabled, low power consumption, high
power consumption", "you should mark all jobs with power consumption level" (Q153: the split below; Q154:
"make it configurable and by default respect power settings"; Q155: Full power by default). The background
work is Off (D131: everything paused), Low power or Full power: the tray's three items, Settings' switch and
its *Power* choice (`background.power`). Every job is marked (`Job.power`): low (reading Telegram and
downloading, links, the chat list, verify, the doctor, rebalance, model downloads, compare), high (the offline
steps, OCR, transcribe: the graphics card or every core), or low then high (sync, the X import, the mend: a
high part after a low one). Every step too: reading pictures, transcribing and the search index are high
(`step.power`). At Low power a high step waits inside its run (the runner asks again before each batch, so a
change reaches a run going now, and says so once in its log); a job that is only high waits in the queue, and
one running is paused as D131's are. The jobs the user starts follow the level too, unless *Jobs you start
follow the power level* is off (`background.own_jobs`). The Jobs page marks each job (⚡ / ⚡⚡) and says why a
queued one waits.
*Why:* steps: a sync's reading of what arrived is the heavy part, and the user's split keeps the sync itself going at
Low power. Rejected: only jobs.

## D131 — Background work off pauses every job (2026-12-18)

Q151: the user unticked the background run in the tray and found a sync and llama still running (a job queued
from the page, not the mend): "you should pause processes", choosing "background off pauses all". The
switch (`background.enabled`, now *Background work*) is the pause: off, serve's scheduler stops each running job
it started as Stop would (its log says it was paused) and puts it back at the front of the queue with the same
values (the background run itself is not queued: it restarts by itself); the queue and the schedules hold, and a
job started from a page joins the queue, saying it is paused. On again: the queue runs in order, the paused jobs
first, each continuing where it stopped. A command typed in a terminal is not paused.
*Why:* a frozen llama keeps its 3.5 GB on the graphics card, and Telegram drops a frozen connection; the user chose the
one switch. Rejected: freezing the processes; a separate Pause button.

## D129 — A Windows Hello step in the guide, also when a key is there (2026-12-18)

The user: "have a step for windows hello or whatever is instead even if we have it", "just say we detected
a [key]", "do you want to recreate it or use it". A step before the lock says what this PC has: Windows Hello
not set up (the lock uses a passphrase; how to set Hello up), set up with no kept key yet (the lock makes one),
or **kept's key found from an earlier install**: *Use it* (recommended: an earlier kept's lock keeps working) or
*Recreate it* (the key deleted, so the lock makes a new one; an earlier kept's lock then opens with its recovery
key only, so the button waits for a tick saying the user has that key or does not need it). Refused once this
kept's own lock exists. What Windows says is asked once per serve, never with a prompt.
*Why:* not recorded.

## D128 — The guide installs kept: a program folder, Start menu and desktop shortcuts (2026-12-18)

The user: "have a step to install start menu, desktop link and choose of the folder during guide" (Q146: both
folders; Q147: right after Welcome). A new step, *Install on this PC*: the program folder (default
`%LOCALAPPDATA%\Programs\kept`, Browse... opens Windows' own folder picker), a Start-menu shortcut (ticked)
and a desktop one. Install copies the unzipped program there (an older kept there is replaced, its own
`settings.toml` kept), makes the shortcuts, and starts kept again from there: the running serve starts the new
`kept.exe` with `KEPT_AFTER` and ends; the new one waits for it and its key agent to be gone, opens no second tab,
and the page reloads itself when kept answers. The folder you unzipped can then be deleted. *Where your archive
lives* lets a fresh install choose the archive's folder there (Browse..., *Use this folder*): the move is noted
and kept restarts the same way, moving the still-empty data as it starts; once the lock exists, Settings does it.
*Why:* right after Welcome: a restart then interrupts nothing (no store unlocked, no download). kept copies itself: no
tool to add (CLAUDE.md), and the zip stays the one thing to download. Rejected: an installer (MSI).

## D127 — Stopping serve stops its jobs, after a grace period (2026-12-18)

Q136, answered "b with some graceful period": twice the user stopped serve and found its jobs still running
(a sync, llama-embedding, a model download). When serve stops (the tray's Stop serve, Ctrl+C), each run it
started (the page, a schedule, the background run, a queued job it dispatched: `jobs.started_here`) is asked to
stop as the Jobs page's Stop does (its log says kept was stopped); serve waits up to 30 s (`GRACE_SECONDS`), then
ends what still runs by force with its children (`taskkill /T`), recording the run as ended by force. Queued jobs
stay queued for the next start. A run typed in a terminal is the user's, so it goes on. The jobs stop before the key
agent, which a stopping job may still ask.
*Why:* the user expects Stop to leave nothing running, and chose (b). Rejected: (a), the jobs going on; (c), the tray
asking.

## D126 — The setup guide, from a fresh install (2026-12-18)

The user ran a full install from nothing (the data folder renamed aside) and found what the guide got wrong:
- **Connected means signed in.** The guide ticked Connect Telegram once TDLib's files existed, which a login
  leaves as soon as it begins; the user went on while the login waited for its code, and it held Telegram's
  session, so every Telegram job waited behind it. Now TDLib saying "ready" leaves a marker beside its database
  (`kept-signed-in.txt`); an archive from before the marker counts as signed in when it has the chat list
  (only a signed-in session fetches it). A job that needs a login says so in words for the page.
- **A chat list step** ("Your chat list", after Connect Telegram): a fresh install knows no chats, so All chats
  was empty and the guide's Archive Saved Messages had nothing to offer. The user: "it makes sense to have
  another step to get list of chats". The same button (`<kept-chats-refresh>`) is on All chats, in place of the
  command to type.
- **Nothing looks done before it is:** no size of "Photos, videos and search" shows chosen until clicked (the
  defaults match Best), no model says queued without a download; "wait until the downloads are done", and the
  checks run again when they finish.
- **Next turns red** with what is not done beside it, "but still allow to go next" (the user). A choice (a size,
  Windows Hello, Install) stays on its screen and turns Next back to normal; *Check everything* stays red until
  each line is ✓, the model checks aside when Light was chosen, and shows the downloads live.
- **Each field says what to paste, with a made-up example, and what comes next** ("paste code like 12345 from
  telegram app here and click send").
- **Every action is logged** (each POST, however fast; the user: "you should log important actions no matter
  if it's less than 100ms"); reads stay at TRACE unless slow.
*Why:* not recorded.

## D125 — The program is one zip: app\kept.zip (2026-12-18)

The user: "compile and zip a module" (Q143, Q144). The app's `app\` holds one file, `kept.zip`, instead of 973
(121 modules, the viewer's ~850 web files). Python imports kept from it (`python314._pth` names it), as it does its
own library from `python314.zip`:
- **Compiled at build time** by `scripts/pack_kept.py`, run on the app's own Python so the code matches it; Python
  never writes compiled code into a zip, so without it every start would compile kept again. Each `.pyc` is
  *unchecked-hash* (PEP 552): no timestamp, loaded without checking the source; the zip's entries sorted and
  stamped with the commit's time, so it keeps D124's same bytes.
- **The source goes in too** (Q144): a traceback in a log or a bug report shows the line that failed, and anyone
  can read what runs. 0.42 MB of a 64 MB release.
- **Everything in it** (Q143): `build.json`, the viewer's and the extensions' web files, read through
  `importlib.resources` (`config.package_file`, `registry.static_dir`); static files are found by their name parts,
  never stepping out of their folder.
- `config.ARCHIVE` is the zip (None in the source tree); the program's folder is the zip's folder's parent. The
  viewer's cache stamp is the zip's time. The build ends with a smoke check: the app's Python runs kept from the
  zip, reads a file inside it, and shows a source line in a traceback.
*Why:* one file is the whole program. Rejected: .pyc alone, which saves almost nothing and loses both (the line that
failed in a traceback, and reading what runs); the web files loose beside it.

## D124 — A release builds again to the same bytes (2026-12-18)

The user: "release should be binary reproducible, with the same hash from the specific tag". Building a release's
tag again, from nothing, makes a zip with the published SHA-256. Three layers:
1. **Packaging (built):** the build's one clock is the commit's time (`git log -1 --format=%ct`, or
   SOURCE_DATE_EPOCH): the build metadata's date and `built_at`; the zip's entries in one order, each stamped with that
   time and no attributes, no compiled Python; the launchers compiled and linked with `/Brepro` (no time stamps).
   Checked: two builds of one commit, one zip hash.
2. **Native parts (built):** `/Brepro` for every compile and link (our .cmd scripts; CMake's flags for TDLib,
   whisper.cpp, llama.cpp; a vcpkg triplet's flags for OpenSSL, zlib and the Vulkan pieces), SOURCE_DATE_EPOCH for
   tools that stamp a date (OpenSSL's "built on": the pinned vcpkg's commit time, not this repository's, which made a
   cached OpenSSL differ from one built from the tag in the second proof), and every build run from a fixed drive (`subst K:` onto the
   checkout): the binaries carry source paths (`__FILE__`: 56 in tdjson.dll), which then read `K:\...` wherever the
   checkout is. Needs one rebuild of every part.
3. **Proof (built):** `scripts/reproduce.py vX.Y.Z` checks the tag out into a new folder, builds it from nothing on
   K: (vcpkg's cache off), and compares the zip's SHA-256 with the release's. Run before publishing: a build takes
   hours, so `publish.py` does not run it itself.
   The toolchain is part of the input: build.json records MSVC's, the Windows SDK's, CMake's and Ninja's versions, and
   reproducing needs the same ones (Visual Studio 2022 Community, MSVC 14.44, SDK 10.0.26100).
**First proof (2026-12-18, night):** two builds from nothing (this checkout, and a new clone in another folder)
gave the same TDLib, OpenSSL, zlib, llama.cpp, whisper.cpp (CPU) and our own DLLs, byte for byte. Two causes left:
our own files carried the working copy's line endings (an editor's CRLF): the app's files now come from
`git archive HEAD` when the tree is clean; and whisper-cli-vulkan.exe differed in one shader constant, 0.0 in one
build and +infinity in the other (`D_TYPE(0)` in ggml's tri_f16): glslang's `TConstUnion` set only the 4-byte int of
its 8-byte union, and a constant read back as a double took the other 4 bytes from whatever memory held, so the
Vulkan shaders were not only different but could be wrong. vcpkg's glslang is built with a patch zeroing the union
(`scripts/ports/glslang`, an overlay port), which makes every such read 0.0, as the correct build had it.
**Proven (2026-12-18, the third night build):** a new clone of ac7c8ba in another folder, built from nothing, made
the same zip as this checkout's build, SHA-256 fd00e9cc…78bf, every test passing in both.
*Why:* a fixed drive: a drive letter maps every tool's paths at once. Rejected: the compiler's undocumented path
trimming (`/d1trimfile`), which vcpkg's and CMake's builds would each need passed through.

## D123 — Check for a newer kept, when asked (2026-12-18)

The user: "a button check version to check github and propose update, could be a separate command". The Status page
shows this kept's build and a *Check for updates* button; `kept version check` does the same. It asks GitHub's API
for the newest published release of theaspect/kept (drafts and pre-releases are not "latest"), compares the tags by
Semantic Versioning, and proposes the update: what changed (the release's description), the
`kept-<version>-<commit>-win64.zip` to download, how to put it in place. A failure is said in words (GitHub's hourly
limit, no network).
*Why:* only on request: nothing leaves the PC unasked, and the request tells GitHub this PC's address. Not installing
it: replacing the running program needs it stopped first; downloading and swapping folders could come later. Rejected: a
check at every start; installing it.

## D122 — The name is lowercase: kept (2026-12-18)

The user: "i propose to have lowercase kept everywhere". Every place the name is written says "kept": the pages and
the tray, messages and logs, the docs and specs (not the decision and question logs, which quote), the files
(`kept.exe` beside `kept.com`, `kept-<version>-<commit>-win64.zip`, the Start menu's `kept`), the folders
(`%LOCALAPPDATA%\kept`, `Programs\kept`) and TDLib's application name ("kept 1.0.0" in Telegram's Devices). Windows
paths ignore case, so the data and the program stay where they are: nothing moves. The data folder's README is still
recognized by its old heading ("Kept's data"). Not changed: the Windows Hello key's name (`telegram-sync.vault.v1`,
never "Kept"), a passkey's site (only its display name said "Kept"). On Linux, where case matters, the data folder
would be `~/.local/share/kept`; there is no install there to move.
*Why:* not recorded.

## D121 — The first release is 1.0.0; the zip names its commit (2026-12-18)

The user (Q141): "let's have 1.0.0-hash-win64 [...] you should propose version number yourself", "using semantic
version". The first public release is **1.0.0**. The commit stays build metadata (`1.0.0+20261218.<commit>`, `kept
version`); only the zip's name spells it: `Kept-1.0.0-<commit>-win64.zip` (`-dirty` when built from uncommitted
changes). From here Claude proposes each release's number by the rules of 70-RELEASES (PATCH fixes, MINOR features and
forward-only data changes, MAJOR a dropped upgrade path or a broken command or setting). The transitional modules
written before it (schema 33 to 35) stay: the installed archive still needs them.
*Why:* the archive's formats, commands and settings are what users will upgrade from, which SemVer's 1.0.0 says; only
the zip's name spells the commit, since a GitHub asset name cannot hold `+`. Rejected: the commit as a pre-release,
since `1.0.0-<commit>` would rank below 1.0.0.

## D120 — Chats hidden from the home page (2026-12-18)

The user: "hide or archive irrelevant chats so it will be hidden from main screen but still be accessible somehow and
appear in search", "something like eye icon". A chat setting `hidden` (D080's overlay, so it survives a rebuild):
the eye on a home row hides it (the covered eyes on a hidden one bring it back); hidden chats are listed folded under
"Hidden chats (N)" at the end of the home page, marked "hidden" on All chats, and stay in search and in the Timeline,
whose header link leaves them out (`/all?hidden=0`, Q139).
*Why:* a chat archived in Telegram's own archive folder is still one you follow, and Kept does not write to Telegram;
with a setting, the messages stay. Rejected: Telegram's own archive folder; removal.

## D119 — Every source read, heard and indexed as Telegram is (2026-12-18)

The user: "all sources should be ocred transcribed and indexed". An X import (D115) wrote the word index itself, and
the meaning index covers every chat, but its pictures, videos and voice reached OCR and Whisper only through the
background run. `kept x import` now runs every offline step for the X chats when it ends (`steps.work` with their
titles), as a sync does for the chat it syncs; `--no-steps` leaves them to later. A new source does the same.
*Why:* after the import: the import stores files from a zip in minutes, the steps take hours, and running them once at
the end needs no producer wiring. Rejected: beside it as a sync's steps are (woken by each stored file).

## D118 — One registry of limits (2026-12-17)

The user: "we need some kind of semaphore registration so jobs or actions will limit themselves". `core/limits.py`
is the one registry of the named resources Kept's work shares (Q134, Q135):
- **Declared by the modules:** a manifest's `limits` and its engines' (D068), by name: `slots` at once, `every`
  seconds between starts, `most` (a cap no setting passes: `source:telegram` is 1, TDLib's database opens once), and
  `setting`, the module's own whole-number setting that sizes it (Q135: "configurable via settings supplied by
  modules"; the first: `ocr.windows_at_once` for Windows OCR's `cpu`). A name nobody declares allows one.
- **Taken where the resource is used:** opening Telegram's session takes `source:telegram` until it is closed,
  whoever opens it (a job, a command in a terminal, the background run, the mirror Test); the Secrets page's login
  takes it for its length. `jobs.HELD_HERE` and the busy checks written again in weblogin.py and mirror_check.py
  are gone.
- **Across processes:** a record (`rebuildable/limits.json`, under a lock file shared with the GPU record's code,
  `core/filelock.py`), counted with the running jobs that declare the name (`Job.holds`), each holder once, a job's
  own run never against itself. A job is queued while its names are full, whoever holds them (a command typed in a
  terminal now queues a sync started from the page, where TDLib used to refuse the second opening).
- **Every wait ends (Q134, D110):** an action or a command waits ACTION_WAIT (30 s), a job's process JOB_WAIT (10
  min: the queue started it when its names were free), then `limits.Busy` says who holds it: the page shows it, a
  command exits 5 with it, the background run skips Telegram's part and does its offline part. First come, first
  served; the pause between two looks varied.
- **Not here:** the graphics cards (shared by memory, not by a count: steps/gpu.py's leases) and the throttle (it
  paces requests inside a session, it admits no holder). The steps' semaphores inside one process
  (pipeline.Resources) are sized by the registry (`sized()`). `kept jobs turns` lists the record's holders and
  waiters beside the cards'.
*Why:* taken at the resource, since a caller that forgets would open TDLib's database twice, which a declaration cannot
prevent. Rejected: each caller declaring what it takes (a route's `takes=`, planned first).

## D117 — Articles kept whole (2026-12-17)

The user: "links to telegra.ph sites, we should download it as whole too; it's backup copies of some articles". An
article site (settings `links.articles`, telegra.ph by default) is kept whole: every link to one of its pages (not
its files, `telegra.ph/file/...`, which are pictures) gets Telegram's Instant View, its text, pictures and videos,
whatever the message shows (a caption, a preview turned off, a second link). Telegram's copy only (Q132).
- **An article shared twice** is asked once; the second message gets a copy of the capture (detail "the same page as
  capture N") so its card links it too, its files found in the archive by Telegram's permanent id (not downloaded
  again).
*Why:* not a lookup by address on every card; the card stays one message's captures. Every Instant View
  benefits, not only articles.
- **The doctor** counts a message whose article link has no Instant View of its own as "links never asked about",
  so the links job fills the gaps of the earlier code (found 2026-12-17: 7 articles asked about by no capture).
- **Look again (Q133):** the article's page (/iv/N) has a button starting the job `article-again`
  (`kept telegram article-again --capture N`): Telegram is asked again; changed (its blocks, without file ids and
  view counts), a new capture is kept beside the old one and the page lists the versions; unchanged or gone,
  nothing is recorded. *Why on request:* the user's choice; Telegram's server answers a known page cheaply (its
  hash), so a periodic look by the mend stays possible (30-TODO).
- The button is a generic `<kept-job-button>` (any job with fixed values).

## D116 — A folder compared with the archive, as an extension (2026-12-17)

The user: "I put you a folder on this machine and you check by hash codes if there are duplicates" (Q128-Q131).
`kept folder compare PATH` and the page /compare compare a folder with the archive and with itself: each file is
**kept** (the same bytes as a stored file: SHA-256), **looks** like a picture Kept keeps (the 64-bit difference hash
of the thumbnail a camera or phone puts in a JPEG's EXIF, against the archive's picture fingerprints; decoding whole
pictures with the standard library would take minutes a file), a **repeat** of another file in the folder, or
**only** here. The page is a tree with the states as chips ("think of GitHub diff"); what the user ticks moves to
the Recycle Bin (Windows' own, with undo), each file checked again first: inside the folder, unchanged since the
comparison, never a file found nowhere else, one copy of a repeat always stays. Nothing is copied into Kept (Q131).
Hashes are kept by path, size and time (`folder_files`, derived): a second look reads only what changed.
- **An extension, not the core** (the user: "it looks like an extension that we could keep separately, same as the
  mend job"): it lives in `src/kept/extensions/compare/` with its manifest; the core gained what any such module
  needs: a manifest's `jobs` (added to the Jobs table), `pages` (a page and its header link, drawn as the module's
  component) and `static` (its browser files at `/static/modules/<name>/`). The core names none of it.
*Why:* not a
  route and a page written into viewer.py, which every further tool of this kind would grow.
- *Why the EXIF thumbnail:* not decoding each picture (a pure-Python JPEG decoder runs seconds a file) nor a
  dependency (Pillow; the Python side stays on the standard library). A JPEG without one is compared by its bytes
  alone.

## D115 — X data exports: the second source (2026-12-17)

D060 step 5. An X export (Settings → Your account → Download an archive of your data: a ZIP of `data/*.js`, each
`window.YTD… = [ … ]`, and media folders) is imported beside the Telegram chats (Q124-Q127): the account's posts,
replies, reposts, deleted and community posts in one chat ("X · @name"), its likes in another, each conversation in
its own; their pictures and videos into the media store (each once). The page /import lists the exports in
Downloads (or takes a path), looks into one without importing it (what it holds, what is new against the archive,
the account's earlier imports) and imports it as a job (`kept x import PATH [--dry-run] [--no-media]`).
- **A second source in the core:** a raw message names its source (`"@source": "x"`; Telegram's raw messages are
  TDLib's JSON and name none); `registry.service(name, source)` gives that source's own normalizer and card
  (store/items.py chooses by the message). Each other source keeps its chats in a band of ids Telegram never gives
  (items.CHAT_BANDS), so a chat's source shows from its id; Telegram's syncs, link captures and the doctor's
  history pass over those (`items.telegram_only`); the chat page has no Sync for them.
- **Ids:** X's ids pass 2^53, which a browser's numbers do not hold; an item's message id is its time in ms × 1024
  plus ten bits of its id (from the id alone: the same post always gets the same one), an id older than late 2010
  its own number. The raw record is the export's own object, kept whole.
- **Merging, losing nothing** (the user: "other imports may contain records later deleted; merge gracefully, to
  preserve as much information as possible"): an item is one message by its id; versions and numbers are dated by
  the export's own date (`archiveInfo.generationDate`), so the order of imports does not matter: an older export's
  different content met after a newer one is kept as an event (`x_earlier_content`, its whole record), never over
  the newer; older numbers never replace newer. Nothing an export lacks is removed: `import_items` keeps the first
  and last export that held each item (what a newer export dropped: deleted or unliked on X since); `imports`
  keeps each export, its date and counts (schema 35).
- **Previews (Q127):** a like or a repost is text and a link; its preview will be fetched slowly in the background,
  from X's own side first (FxEmbed), Telegram's `getLinkPreview` when that fails: Telegram one preview provider
  among others. Not built yet.
Checked on the user's export in memory (nothing written): 62,553 posts, 70,748 likes, 435 messages in 36
conversations in 2 min 23 s without media; every item drawn; the same export again: nothing new, 30 s.
*Why:* D060's neutral layer and the Q124-Q127 answers. Rejected: X's items in tables of their own (the viewer,
search, tags and the Timeline would each need a second path); X's ids as message ids (the browser would round them);
the order of imports deciding the latest version (an old export brought in last would undo every edit since).

## D114 — No MCP server: the command line is the assistants' way in (2026-12-17)

The user: "you can drop MCP for now, CLI should be enough, record that there was MCP and how it was implemented".
`kept mcp`, `src/kept/assistants/`, its settings (`[mcp]`, the settings page's *AI assistants*), the per-chat
sharing (the header's 🤖 switch, the chat setting `mcp`, `kept chats share|unshare`, the AI column in Settings →
Chats) and its tests are gone. Its reading moved to the command line's `cli/archive_view.py`, reading the neutral
layer (the Item, the messages' sender column) instead of TDLib's JSON, with viewer links by container id (D111).
How MCP was built, and how to bring it back: [30-REMOVED](30-REMOVED.md). Old settings and rows need no transition:
an `[mcp]` section and the page's `mcp.*` changes are ignored, the chat setting `mcp` is no longer read.
*Why:* the command line answers the same questions (Q102-Q105) to any assistant that runs commands; one surface to
keep in step, not two. Rejected: keeping MCP on top of the command line's reader (a second surface nobody asked to
keep).

## D113 — What the viewer computes again only when its data changed (2026-12-17)

The user: "the lists blazingly fast". Measured first on the real archive (Saved Messages: 28,600 messages, 12,303
pictures with fingerprints): the status poll every page makes every 3 s took 0.2 to 0.6 s, recounting tables that
had not changed; a chat's first page took 11.4 s, and again 9 s after each message a sync added, two thirds of it
finding pictures that look alike. Now:
- the status's aggregates are kept with a cheap look at their table (`_aggregate`: the newest row id of a table that
  only grows; the files' counts and newest change), made again only when it differs;
- the similar-picture pairs are kept per chat until its fingerprints change (`picture.chat_pairs`), and found by a
  sharper pigeonhole (`close_pairs`: beyond a distance of 3, `distance // 2 + 1` slices looked up with their one-bit
  flips; 4.7 s -> 0.9 s for the same pairs, checked against comparing every pair);
- progress files left by dead processes are deleted when met, not read on every poll.
*Why:* nothing changed in most polls and most pages. Rejected: precomputing every derived list at sync time (the
viewer's results depend on settings and on the user's own blocks too; a cache checked against its inputs stays
right without the writers knowing about it).

## D112 — Telegram's raw store is Telegram's (2026-12-17)

What made `store/versions.py` read TDLib's JSON moved to `sources/telegram/raw_messages.py`: recording a TDLib
message as a version (its canonical form, content hash, state, placeholders for self-destructing messages, sender)
and its text and transcript. The store keeps what is the same for every source: the word index of each message's
newest version (`versions.index`, `reindex`) and deletions. The store asks a message's own text and transcript of its
source (the `index-text` service, `items.search_text`). Not `raw` as the module's name: that is the local name of a
raw JSON everywhere, and hid the module twice in one change (85-BUG-PATTERNS #4). Left reading TDLib's JSON outside
Telegram's package: the archive's raw tables, the assistants (to be removed), the proxy's and the throttle's requests.
*Why:* D060: only the adapter knows its raw format; the raw layer is the adapter's. Rejected: a generic raw store
taking any source's records (each source decides what counts as a new version of its own data).

## D111 — Stable ids, and the user's overlay keyed by them (2026-12-17)

D060 steps 3 and 4. The archive (backed up, never rebuilt) holds a registry: `sources` (one per account: Telegram's
is noted by the account's own id, its Saved Messages chat id), `registry_containers` (source, external id ->
`container_id`) and `registry_items` (container, external id -> `item_id`, with the source's `sort_key`: Telegram's
message id, Q122). A chat gets its id when first written (the chat list, a sync), a message when first kept
(`versions.record`), through `store/ids.py`. The overlay (blocks, block members, separations, view choices,
"not a duplicate" marks, tags, chat settings) stores container and item ids; the block log's snapshots are in item
ids, its requests as the viewer sent them. The rest of the code still works in Telegram's ids: readers go through
views mapping the registry back (`container_keys`, `item_keys`, `block_members`, `message_tags`, `chat_settings`:
"the old keys kept as a mapping"), writers through `ids`. Schema 34 re-keys an archive in one transaction after
the usual backup (the first transition written in Python: `transitional.ARCHIVE` takes a function too); containers
are numbered in the order their chats were first archived. Step 4: the viewer's page links name containers and
items (`/chat/<container id>`, `/message/<item id>`), no redirects (Q123: nothing is bookmarked yet).
*Why:* the user's own decisions are the one layer nothing can recreate; keyed by stable neutral ids, a second
source or a second Telegram account cannot collide with them. Rejected: moving every query to item ids at once
(the order, paging and grouping logic all assume the source's order, which the views keep); ordering by time
(same-second messages would swap, undated pictures would have no place).

## D110 — Every wait for a lock has an end and a varied pause (2026-12-17)

The user: "make sure all the locks are timed, with a variable delay between retries". A wait for something another
thread or process holds looks again after a pause from `core/waiting.jittered` (the pause, give or take half of it)
and has an end:
- the pipeline's resource slots: a look every ~5 s, a warning every 10 minutes, given up after an hour (the step
  stops with an error in the run's report);
- the GPU record's lock file: given up after 30 s;
- the GPU lease, the archive's write retries and a job's wait for the background run: these already had an end
  (a stop flag, LOCK_TRIES, 120 s); now their pauses vary too.

The short guards around a few lines of in-memory bookkeeping (the throttle's, the registry's, progress's,
`Resources._guard`) and the waits woken by a notify (`tdjson`'s turn, the runner's `_changed`, both with a 1-5 s
timeout) are left as they are: nothing inside them waits on anything else.

Beside it, a step with nothing to do gives its GPU lease up when another step waits for the card. The search index
had kept it while waiting for text from the picture reader, which waited for the card: 46 minutes without
progress (2026-12-17).
*Why:* a wait without an end turned two bugs into a hang with nothing in the log (the GPU deadlock), and waiters
that look on the same beat keep colliding. Rejected: a timeout on every `with lock:`, including the in-memory
guards (noise around code that cannot block).

## D109 — The messages' facts are the stored neutral item row (2026-12-16)

The user: "migrate". D060's step 1, without a new table: `message_facts` (derived.sqlite) is each message's
neutral row, made from its Item (D108), never from a source's JSON: `time`, `kind` (text, photo, video, round,
voice...), `album`, `links` (items.links_of), `sites`, the forward's `forward_key` and `forward_time`, its origin
(chat, person, hidden name), `hashtags` (the Item's: marked by the source), `reply_to`, `transcribed` (the source
gave its own transcript), and the copy finder's `own_text` and `dup_keys`. The store reads these columns instead of
`json_extract` on the raw JSON: the tag filters (by kind), `site:` in search (`link_site(links, ...)`), forwards one
by one (D107, `blocks._between`), the copy finder, the picture fingerprints (a picture from Telegram's
`picture-preview`), Whisper's voice messages. A table with another build's columns is made again and filled from
every message's newest version when the archive opens (`archive._ensure_facts_columns`; about 8 s per 100,000
messages). A forward's key is the Item's: a channel post signed by its author is `chat:<id>:<signature>`, so posts
by two authors of one channel no longer join one-by-one. Left reading TDLib's JSON outside Telegram's package: the
raw store (versions.py) and the archive's raw tables, the assistants (mcp.py), and the proxy's and throttle's TDLib
requests. Stable item ids and the overlay re-keyed to them are D060's steps 3 and 4.
*Why:* the facts were already the derived per-message row every filter reads; giving them the Item's fields makes
them the neutral layer without a second table to keep in step. Rejected: a new `items` table beside them (two rows
per message, rebuilt together).

## D108 — The core reads messages as Items before the neutral tables exist (2026-12-16)

D060's order put the neutral tables first and the consumers after. The consumers move first: `store/items.py` holds
the core's view of a message, an `Item` (time, edit time, kind, text, link preview title, album, `Reply`,
`Forward`), read from the raw JSON by its source's normalizer (Telegram's `card.item_of`, its `item-of-message`
service), with the card's body and previews (`card-body`, `card-preview`) and a version's cause (`version-change`)
asked the same way. When the neutral tables come, the normalizer fills them and `items.item` reads them: the
consumers do not change. A test lists the files outside Telegram's package still reading TDLib's JSON
(`READING_TDLIB_JSON` in test_registry); it only shrinks. The user (2026-12-16): "go on with refactoring".
*Why:* each consumer moved is a step that keeps the archive working, without first a migration and a rebuild over
every message. Rejected: the tables first (nothing gains until every consumer is moved anyway).

## D107 — Forwards one by one join as an automatic group (2026-12-16)

"Perfectly mergeable going one by one" (two forwards of one person's posts, a minute apart). Neighbouring messages
join an automatic group (dashed, ✂ breaks it, a break is kept forever: D010) also when the same sender forwarded them
from the same origin (person, chat or channel, a channel's signing author apart since D109; a hidden sender by name), within `[duplicates]
forwards_within_minutes` (5, Q11's gap; 0: never) of each other both when forwarded and when first posted. The rule
judges each boundary, so a chain goes on as long as each next forward is close; another message (one's own words
after the forwards) ends it. The group says "forwarded one by one, 23:44–23:45 · same sender, same source".
*Why:*
the forward-in-one-action rule (same second) missed messages forwarded singly; the spec's "same source and close
original times" signal was never built. Rejected: the time gap alone (REQUIREMENTS: weak alone; unrelated messages
would join), only proposing (D010: rules propose by showing joined, the user breaks).

## D106 — The archive mends itself in the background (2026-12-16)

"If you start the app you know what's pending; work in low priority in the background over pending tasks" (Q121: "a,
make it configurable, so ideally the database heals itself over time"; then "if you have nothing pending you can start
to check chats periodically, incremental sync"). While `serve` runs, the scheduler starts the `mend` job (`kept doctor
mend`, runs/mend.py) once no job has run for `[background] after_idle_minutes` (5; after a mend run of its own, 30 at
least). It runs below normal priority and does what the Doctor would queue, in place: the quick things; an
incremental sync of each chat with files to download or history to read (most first; its files download while it
reads, D103); links never asked about; the offline steps left; then an incremental sync of each chat no sync has
checked for `sync_every_hours` (6; 0: never). Each part has its switch on the settings page ("In the background");
the tray icon's menu has "Mend the archive in the background" as a check item (the same `background.enabled`, kept as
a page change; off also stops a run going now).
Telegram only while serve's key agent holds the secret store open: a background run never asks for Windows Hello (it
says Telegram's part waits). It yields (Job.yields): any job needing what it holds (Telegram's session), from the page,
a schedule, the queue or the command line, asks it to stop and starts once it has (it ends within seconds, D089); it
comes back when Kept is idle again, going on from what it kept.
*Why:* the user should not have to start syncs and
fixes for an archive to become whole; a run the user starts must never wait behind one they did not. Rejected: a
schedule per chat (the user would set up what Kept can work out), background work beside the user's own (one process
may hold TDLib's database).

## D105 — The word index knows where each text came from: `seen:` (2026-12-16)

"To search in OCR or in transcripts" (Q119: `seen:`). The word index (FTS5) has a column per kind of text: `text`
(the message's own text, caption and link preview), then one per module adding text to messages, named by the type it
produces (`ocr`, `transcript`, `captions`: registry.text_kinds(); X's captions moved out of the core into X's
module); Telegram's own transcript of a voice message counts as a transcript. `cats seen:ocr` looks for the words only
in text read in pictures; `seen:speech` is `seen:transcript`; several `seen:` widen, `-seen:ocr` leaves one out; a
`seen:` without words is said to be a mistake. Every result says where its words were found ("in its text, what is
said"), in the viewer and to the assistants (`words_found_in`). An index made with other columns (an older build's one
column, a module added or removed) is made again on the next start (archive._ensure_search_columns).
*Why:* a word read
wrong in a picture or misheard can now be told from one written. Rejected: prefixes on the words (`ocr:cats`), one
filter per kind of text, and none for leaving one out.

## D104 — Files by kind and type in the search (2026-12-16)

The user asked "do you have file type?" (Q120: "both"). `has:document`, `has:audio` and `has:file` (any file) join
`has:video`, `has:photo` and `has:voice` (which worked but was not in the list), as tags in the sidebar too; a kind
counts a file of the message or of its link previews. `type:pdf` (or `type:.pdf`) finds messages with a file of that
type: a stored file by its extension, any file by its MIME type (Telegram gives every one; MIME_OF maps the extensions
whose type is named otherwise: mp3 is audio/mpeg, docx is wordprocessingml). Telegram's file names are not in the
files table, so a type is not matched by name.
*Why:* the archive kept the type of every file; only the search could
not ask for it. Rejected: `has:` kinds only (no way to ask for PDFs).

## D103 — A sync downloads its files while it reads its messages (2026-12-16)

The Saved Messages sync read for an hour and a half (its history not wholly archived) while 8,444 files (9.8 GB)
waited for the reading to end; an interrupted run downloaded none of them. The user: "probably it makes sense to run
pending first, and if not blocked run message sync in parallel", "overall try to increase throughput and don't waste
time waiting if you have work to do". Now the downloads run beside the reading, in their own thread with their own
connection: the files pending from earlier runs at once, then those the reading finds (a pass every 20 s while it goes
on, one more after it ends; a later pass takes only pending files, what failed was tried already). The TDLib client
serves several threads (one receives at a time and hands each answer to the thread that asked); the throttle hands out
request slots under a lock, and a flood wait holds every thread back, so Telegram sees the same pace as before. A file id
lasts one TDLib session and is then reused for other files, and the downloads now begin before the reading refreshed
any (the user: "will it break file ids? we don't want to try incorrect files"): a download uses the id this session
gave for the file (the reading's, a renewal's), else looks it up again by its permanent remote id (getRemoteFile,
offline), else, with the old id, asks a small first part (64 KB) and checks it is the file before the rest; a wrong
file was never kept (its unique id is checked), now it is not fetched either. An
error in the downloads ends the sync after its reading.
*Why:* the download and the reading use different limits
(bytes, requests), so neither needs to wait for the other. Rejected: downloading the pending files first, then reading
(new messages would wait hours behind 9.8 GB).

## D102 — Two jobs writing at once wait for each other; the GPU's shortest work first (2026-12-16)

The Saved Messages sync died with "database is locked" (run 17): its page's transaction, deferred, had written the
archive and read derived.sqlite (the text read in pictures), then the offline steps' OCR committed to derived, and the
page's write to the word index was refused at once (a stale snapshot is not waited for). Now: write transactions
begin IMMEDIATE (every attached file's lock at once: a second writer waits its busy_timeout instead); a write still
locked out is tried again (archive.writing: 6 tries, 2 to 30 s apart, only while nothing of ours is in the
transaction) and every wait is logged ("archive locked by another job's write: ... waits", "archive busy: ... took
3.5 s"); the sync's records, link captures and kept downloads, and the runner's keeps, go through it. The user:
"looks like you need retries and log contention". And the GPU queue (D089) serves the shortest pending work first
(each step asks with its pending items times its pace, measured in the run or its default), ties first come, first
served: "transcripts much faster and could go first".
*Why:* a sync must not die because the offline steps write;
hours of OCR must not hold minutes of transcripts back. Rejected: one process for every job (the jobs are processes
for Stop and the job object, D089).

## D101 — A lean core; modules declare what they publish, consume, accept and produce (2026-12-16)

Q116 (a). The user's architecture, written in 20-technical/90-MODULES (draft): the core holds the type catalog, the
registry, the scheduler, provenance and the settings' layering, and knows no implementation; each module's manifest
has four parts: services it publishes (search, card parts, commands, pages, findings, checks), services it consumes
(its dependencies, found by what they publish), data it accepts and results it produces (run by the scheduler, each
result with its provenance), and settings it publishes; everything published is drawn dynamically (the settings page,
the command tree, the card's parts, the Doctor). A module's storage is its own, reached only through its services:
its own tables in the shared databases (Q117, "use shared db"; a cross-module query stays one SQLite query). The data exchanged are D060's neutral kinds.
*Why:* new sources, engines and views
without touching the core or the UI. The move: D100 finished with card parts as typed contributions, then the offline
steps as the pilot, then search providers, sources, commands and pages. Rejected for now: restructuring before the
card's migration ends (Q116 b). *Steps 2 to 5 done (2026-12-16):* the offline steps, search, the sources' services,
and the commands and routes modules publish (`commands`, `routes` in the manifest); outside Telegram's package only
the build's list names it. What is left is D100 (the card from data) and the frontend's Telegram login component.

## D100 — The message card drawn in the browser from its data (2026-12-16)

Q115: "go on, I want Python as small as possible"; then "I love the idea about drawing from CLI JSON" and "it will
force us to keep the UI up". The card is `<kept-message>` (web/components/message.js): the server emits it with its
identity as attributes (class `msg ...`, the message's id, its day and block place, its download tint) and its view
model as JSON (`data-card`); the component draws it once, synchronously when it lands on the page (lit-html's
`render`), so the message list measures real heights and chat.js finds the card as before. Python keeps the data
logic (which captures become tabs, what is archived, joins and copies); every bit of markup moves to the component,
slice by slice: (1) the header's marks, the handle and tools, the collapsed line, the footer's numbers and tags; (2)
the body by kind and the version tabs; (3) link previews and their tabs; (4) the capture notes; (5) forwards,
replies, picture text, transcripts; (6) Telegram's text formatting; (7) blocks, placeholders, gap notes. Parts not
yet moved travel as HTML in the view model (`*_html`). From slice 2 on, what the message holds comes from the same
JSON `kept messages get --output json` prints, so the page and the command line show one format. Done: (1); (2) with (6) moved up (the body's text keeps its
entities: `viewer/message_data.py` shapes the body, and `kept messages get` prints the same `body`); (3) to (5); (7)
(2026-12-16): the list's pages carry typed parts (message, album, block, moved, gap) drawn by
`web/components/message-parts.js`, no HTML; only the server's own pages (one card, its versions) still emit the
`<kept-message data-card>` tag. Left: the card's data still read from TDLib's message shape (render.py,
message_data.py), for the neutral items of D060. Tests read the
view models (`tests/cards.py`: `cards`, and `unfold` for the HTML still made on the server); the markup is checked in
headless Edge.
*Why:* the user wants Python small and one data format for the page, the command line and the
assistants. Rejected: Jinja2 templates on the server (a dependency, and the page would still not share the command
line's JSON); leaving the card in Python (Q115 c).

## D099 — One message list for the chat page, the Timeline and search (2026-12-16)

Q114: "a, also search results should be the same, with modifications relevant to search: highlighting, and the
reason it came up". `<kept-message-list>` (web/components/message-list.js) owns the list of cards on all three: it
loads pages of messages as JSON (`/api/list/chat/<id>`, `/api/list/all`, `/api/search`: `items` of card HTML, the
`older` and `newer` pages' addresses), loads more near either end while scrolling, keeps the view still when a page
lands above, holds the opening place (the newest message, a chosen day, a linked message) while pictures load, and
on a chat page follows the address bar, grows the ends while a sync runs and redraws cards whose file arrived. The
chat page's rail and block editing stay in chat.js and drive the list through its methods. In search, results come
in rank order and load on while scrolling (no more pager); each card has the query's words highlighted in it, under
the reason it came up (words, meaning or both, and the snippet where the words matched). The cards stay server-made
HTML until `<kept-message>` (D095's last step).
*Why:* the scrolling was written once for the chat page and the
Timeline and parsed whole HTML pages for every load; one list over JSON serves all three. Rejected: the Timeline
alone first with a copy of the scrolling (b), stopping the migration (c).

## D098 — Our own Instant View templates, through their rhash (2026-12-16)

The user: "yes try, because Thread Reader could have deleted tweets" (FxEmbed cannot bring a deleted post back;
Thread Reader keeps the thread's text). Telegram has no Instant View for threadreaderapp.com, so we wrote one
(`resources/instant-view/threadreaderapp.com.txt`, how to make one: `resources/instant-view/README.md`), in
Telegram's editor with the user's account: the thread's own posts only (not the other threads' cards), pictures in
X's large size, videos with their mp4 sources, a quoted post as a quote; the author's name and profile, the date;
the link preview from the first post's words and the thread's first picture, not the page's screenshot of a cut-off
start (it would be read again by OCR). Checked against Telegram's checklist (site name, author, picture sizes) and
in the editor on threads with text, pictures and a video. A template is used through
`t.me/iv?url=<page>&rhash=<hash>` (`18b43263d5276e`), without Telegram's approval; through a session, TDLib gets the
whole page (checked). In Kept it is a built-in mirror rule, "Thread Reader Instant View": the t.me/iv link is the
mirror, so its preview and Instant View are captured as any mirror's (role `mirror_preview.instant_view.*`, files
kept), shown in its own tab, with a Test on the settings page; the Doctor counts older Thread Reader links never
asked about it. A template's "no Instant View" does not mark the post deleted (`links.tells_deleted`): a page has
none when one picture cannot be fetched. Asking again after the template changes: Q111.
*Why:* the thread's text
survives at Thread Reader; a mirror rule needed no new setting, capture path or tab (rejected: a site-to-rhash
setting of its own). Limits: one picture Telegram cannot fetch means no Instant View for the page (so no avatar in
it, Q113); the template lives on the user's account.
Rejected: fetching Thread Reader's page ourselves (a second outside site, HTML to keep up with).

## D097 — Thread Reader links bring their X thread; `site:` takes any site (2026-12-16)

Q110. A Thread Reader page (threadreaderapp.com/thread/<post id>.html) unrolls an X thread, but Telegram's preview of
it holds only a picture, the title and the start of the first post, and there is no Instant View for the site. Now:
a built-in mirror rule "Thread Reader to X" asks Telegram for FixupX's preview of the post (`fixupx.com/i/status/
<id>`: FixupX answers a post by its number alone, checked), and the thread step (`x_threads`, FxEmbed's API) reads
the post number from a Thread Reader address too, so the whole thread is kept as for an x.com link. In search,
`site:` takes any other site by part of its address (`site:threadreader`, `site:threads.net`), matched against the
host names in the message's links; a query whose only filter is wrong shows what is wrong instead of the empty help.
*Why:* the user could not read the thread past its first lines. Rejected: fetching the Thread Reader page itself (a
second outside site seeing what is archived, and HTML to parse), and an Instant View template of our own (Telegram's
platform; worth a test, 10-TELEGRAM-API).

## D096 — The Doctor reports what near-copies of videos would free (2026-12-16)

Q109. `store/near_copies.py` finds videos kept more than once at different encodings: inside one message the same
length (a post's video and its preview's, mirror's or translation's copy), across messages a post's own video with
the same preview fingerprint (within 2 bits) and length (within a second). The Doctor's new finding "videos kept
again at another encoding" counts the extra copies by chat and says what keeping the best copy of each (the highest
resolution, then the biggest file) would free; so `kept doctor check` prints it and the Doctor page lists it. Nothing
is removed: that is a to-do (30-TODO). The real archive (2026-12-16): 169 clips, 184 extra copies, 1.15 GB.
*Why:*
the user wants to see the saving now, and the removal later. Rejected: merging them under the exact-copy rule (their
bytes differ, and the match by look and length can be wrong).

## D095 — The pages become components over JSON, page by page (2026-12-16)

Q107, Q108. The server-drawn pages (home, chat, Timeline, search, status, errors) become web components (Lit, as the
settings, jobs, doctor and setup pages already are) drawing JSON that the Python side answers with the same functions
as the command line (cli/answers.py, D093): one data layer, the page and the command line its two faces. Page by
page, small first (status, errors), then search and the Timeline, the chat page and its message card last (one
`<kept-message>` drawn from the message JSON that `kept messages get --output json` prints). First step, done:
viewer.py's stylesheet and script are files (`web/viewer.css`, `web/chat.js`, served as static files with the
build's version in their address); viewer.py went from 4,542 to 2,983 lines, and the script can use backslashes
again. After the migration, a template engine for whatever HTML is still made in Python is looked at again (30-TODO).
Done since: Status, Errors, Search; Search and the assistants' search are now one function (`smart.find`: words,
filters, the merge with meaning), where they had been two copies. Then the chat page, the Timeline and search's
results as one message list (D099), and the home page (`<kept-home>` over /api/home; its numbers per chat are
`archive.archived_chats`, which `kept chats list` prints too). Left: the message card (`<kept-message>`).
*Why:* the HTML moves out of Python without a dependency, and every page gets its command for free. Rejected for now:
a web framework (Flask, FastAPI: routing and sessions Kept does not need) and Jinja2 alone (a dependency, and the
pages would still not share their data with the command line).

## D093 — Everything the UI does, the command line does too (2026-12-16)

The user: "everything we have in UI should be possible to do via CLI". The rule, with its inventory: 20-technical/
80-COMMAND-LINE (each page and control, its command, done or to do). First (Q106): `kept settings list|get|set|reset`
(the settings page's own checks and layers, recorded as made from the command line), `kept health` (This PC's
checks), `kept models test NAME` (a module's Test: an engine reads three of your pictures), `kept links list CHAT ID`
(a message's links, clean, their mirrors and what was captured), `kept links expand URL`, `kept links mirrors`,
`kept links test MIRROR [--url]` (`cli/manage.py`). The commands that answer share `cli/answers.py` (options,
--output, paging, JSON input, help; a command that changes the archive gets a writable connection).
*Why:* an agent,
a script or a person over ssh can do what the page does, and every feature is testable without a browser. Rejected:
calling the viewer's HTTP API from the command line (it needs serve running and its write token).

## D092 — The command line as a tree, shaped like the AWS CLI (2026-12-16)

Q104, Q105. `kept GROUP ACTION [options]` (`cli/tree.py`): `telegram` (login, logout, keys, whoami, proxy-secret,
chats, sync, capture-links, verify-files), the archive's reading commands `chats list`, `messages search|get|list`,
`files list|get`, `tags list|add|remove` (`cli/reading.py`), `steps run|ocr|transcribe`, `jobs list|stop|log`,
`doctor check|fix`, `models list|download|check`, `media stats|rebalance|move-out|move-in`; `serve`, `view`, `mcp`,
`version`, `upgrade` on their own. Taken from the AWS CLI (its user guide, read 2026-12-16): help at every level
(`kept help`, `kept GROUP help`, `kept GROUP ACTION help`); for the reading commands `--output text|json|table|off`
(KEPT_OUTPUT sets it once), paging with `--max-items` and `--starting-token` (the answer's `next_token`), every
option also from `--cli-input-json` (JSON, or file://PATH) with `--generate-cli-skeleton` printing one, answers on
stdout and refusals on stderr; exit 0 done, 1 failed or refused, 2 a wrong command line. The reading commands read
every archived chat (Q105 b: the sharing switches are MCP's) through the assistants' own tools, so a message reads
the same to both; `files get` saves any attachment, not only pictures. The jobs' commands follow (`telegram sync`,
`steps run`, `doctor check|fix`...); runs and schedules are stored by job name, so nothing stored changes. The old
names (`kept sync`, `kept work`, `kept tool`...) are gone, not aliased: "no one uses them yet". This replaces D091's
`kept tool`.
*Why:* one shape for every command, readable by people and by agents. Rejected: flat names (`kept
search`, `kept message`) beside the existing `kept chats` (two meanings of "chats"), and MCP's tool names on the
command line (snake_case operations, one flat namespace).

## D091 — The assistants' tools on the command line (2026-12-16)

Q102. `kept tool` (`cli/tool.py`) runs the MCP server's tools (`assistants/mcp.py`) from the command line, for agents
and scripts that run commands rather than speak MCP: `kept tool` lists them with their options (from each tool's
schema); `kept tool NAME` takes the required values in order or by name (`--chat-id`, `--before-message-id`...), or
all as `--args JSON`; the answer reads as text (each message: number, date, sender, chat, text, link preview, text in
its pictures, transcripts, tags, the viewer link) or, with `--json`, exactly as an assistant receives it;
`get_picture --save FILE` writes the picture. It goes through `mcp.call`, so the same limits hold: nothing while the
archive is not shared with assistants, only the chats shared one by one, changes and pictures only when allowed, and
every call is logged as the assistants' are; logging stays off the console (stdout is the answer).
*Why:* one set of
tools and one set of switches for every kind of agent. Rejected: separate `show`/`search` commands with their own
rules (a second policy to keep in step) and reading every chat from the command line (the sharing switches would mean
nothing to an agent with a shell).

## D090 — Every engine's reading of a picture is kept; the best one counts (2026-12-16)

The user: "preserve what was done by different model: if I ran Windows OCR and then switched model I want you to
still have the OCR results, but turned off per image if a better version is available", "so even if the LLM has done
50% we still have 100% coverage in the search index". `media_text` already kept one row per picture and engine; what
changed is what counts. `store/readings.py`: per picture, the reading of the best engine that read it (the order of
`ocr.engines`, then 4B, 0.8B, Windows) is what the search index (`versions.picture_texts`), search by meaning
(`vectors.documents`), the chat page and the assistants (`ocr.texts_of`) use; before, every engine's text was used
at once. The chat page shows the best reading and folds the others inside it ("also read by Windows OCR"); a best
reading that found no text says so, with the others still folded. A new reading rebuilds the message's search text
also when it is empty and another engine's exists.
*Why:* a better engine reaches an archive over hours; until it
reaches a picture, the earlier reading keeps it searchable, and after, the earlier one no longer adds its mistakes.
Rejected: deleting the earlier reading (the user asked to keep it), and the newest reading wins (a switch back to a
weaker engine would hide the better text).

## D089 — Steps take turns across jobs; Stop stops (2026-12-16)

The doctor queued a sync of three chats and the Offline steps; both started at once and each ran text in pictures,
Whisper and the search index: 32 videos were transcribed by both (32 transcripts written, 64 reported), and two
copies of the 4B vision model shared a 4 GB card at 100% (about 135 hours left). Stop then took no effect: the
flag reached the job, but its main thread waited in `Thread.join()`, which on Windows a stop cannot interrupt (checked
on Python 3.12 and the bundled one: a 6 s join ends after 6 s). The user: "don't run LLM simultaneously if they
don't fit into GPU, run one after another", "if Whisper fits and the LLM fits, you can run parallel".

- **Leases** (`steps/gpu.py`, a JSON record under a lock file in rebuildable/): in a job's process each step takes
  one before it works and asks for its work again once it has it. One holder per step and engine ("ocr:vision-4b")
  across Kept, so nothing is done twice. A step on a GPU also needs room on its card: its model files x 1.2 + 512 MB
  (Whisper per worker), granted while the holders on that card fit in 92% of its own memory (vulkaninfo's
  device-local heap), or when the card is free; a model bigger than the card runs alone. First come, first served;
  a holder that kept its card 10 minutes while another waits gives it up after its batch (its server stops) and
  queues again. A step of one chat waiting for a run of every chat leaves the work to it once its own downloads are
  done. On a 4 GB card: Whisper (1.2 GB) and the 0.6B embedding (1.3 GB) together; the 4B vision model (4.6 GB)
  alone.
- **Stop:** the runner and the sync wait for their threads in half-second joins, so KeyboardInterrupt lands; the
  steps' threads end with the process.
- **Helpers end with their job:** a job's process puts itself into a kill-on-close Windows job object
  (`core/children.py`), so a llama-server or whisper-cli it started ends with it, however it ends.
*Why:* the runner's limits (D061) were per process; jobs are separate processes. Rejected: one Offline-steps job at a
time for all of Kept (a sync's own steps would wait for a long reading, holding Telegram's session), and per-item
claims (they stop duplicates but not two models on one card).

## D088 — Known mirrors and a mirror Test on the settings page (2026-12-16)

The user: "record all working options with descriptions", "I meant in the UI", "don't forget to add test", "like we
have for image recognition". `KNOWN_MIRRORS` (core/settings.py): every mirror service Kept knows, with the links it
is for, what Telegram's preview of it gives, whether it worked when tried (works, gives nothing, not tried yet) and
the day. The settings page lists them under the Mirrors editor: Add puts a working one in the list (Save keeps it),
a rule of the list shows its catalog description, and each has a Test (`/api/mirror-check`,
`sources/telegram/mirror_check.py`): Telegram is asked for the mirror's preview of up to three links of the archive
(or of the link typed in the tester), and each answer is shown as the OCR engines' Test shows pictures: the kind of
media, its length and size, the title and caption, the tiny picture Telegram sends. A site that does not answer is
asked once (two minutes). The Test borrows Telegram's session as the web login does (`jobs.HELD_HERE`), refused while
a run holds it.
*Why:* mirror services come and go; a list of what was tried, and a Test on the user's own links,
says which still work without reading the specs. Rejected: a Test on made-up links (a mirror answers only for real
posts) and a background check of every mirror (it would ask Telegram unasked).

## D087 — The 4B vision model reads pictures by default (2026-12-16)

The user: "make bigger model default for image ocr and annotation". `ocr.engines` defaults to `vision-4b`, then
`windows`: the Qwen3.5 4B model reads the text of each picture and describes it (the annotation); Windows OCR reads
while the model is not downloaded or cannot run here (the first engine that can run reads). The setup guide's
Recommended level uses it too (its downloads: Whisper, the 0.6B embedding, the 4B vision model, about 4.6 GB); Best
adds the 4B embedding. The built-in defaults now match Best, so the guide ticks its step only once a level is chosen
there (meta `setup_level`) or the matching models are present. An archive whose settings page set the engines keeps
them.
*Why:* the 4B model reads screenshots and memes far better and only it describes pictures. Rejected: the 0.8B
model as the default (faster, less careful) and Windows OCR first (instant, no descriptions).

## D086 — Instagram links through uuinstagram.com (InstaFix) (2026-12-16)

Q97, Q101: a built-in mirror rule `InstaFix`: a link to an Instagram post, reel or IGTV video (instagram.com,
www./m., and the ddinstagram/kkinstagram front-ends; `/p/`, `/reel/`, `/reels/`, `/tv/`, with or without a user
name before them) is also asked about as `https://uuinstagram.com/<same path>/`; Telegram fetches that page and its
preview carries the reel's video or the post's full picture, with the title and caption, kept as `mirror_preview`
like FixupX's for x.com. Instagram links only. The user asked for vxinstagram, but the trial on two real links gave
Telegram nothing from it (404), while uuinstagram gave the media and the text and kkinstagram the media only
(every option tried, with what it gave: 10-TELEGRAM-API); kkinstagram stays a commented example. A picture that a
preview carries as an image file (InstaFix sends the post's picture as a JPEG document) is drawn as a picture.
Instagram joins the hosts whose links lose their whole query (`NO_QUERY_HOSTS`): its share tag changes its name
(`igsh=`, then `bqrl=`, `fqnt=`), so a list of names would always lag. The existing Instagram links of the archive get
the mirror on the next link capture (the doctor counts them as links to capture).
*Why:* Instagram does not answer
Telegram's fetcher (two-minute timeouts, 10-TELEGRAM-API), so its own preview is empty. Rejected: sending the links
to @SaveAsBot from the account (Kept would write to Telegram as the user, and the bot's operator would see every
link; the user chose the mirror), and a hard-coded list of Instagram's tag names.

## D085 — A setup guide for the first start (2026-12-16)

The user: "some kind of initial setup where you will answer the most important questions explaining what this is
for, like master key, login into Telegram, choosing models, testing; think about non-technical users", then "build
yourself, I'm stepping aside". `/setup` (`viewer/setup_page.py`, `web/components/setup.js`): seven steps, each
saying what it is for in plain words: welcome (what Kept keeps, that it stays on this PC and only reads, what is
needed, the free space), where the archive lives, a lock for the Telegram login (the secret store's essentials:
create or unlock, `<kept-secret-store essentials>`), connecting Telegram (my.telegram.org step by step, then
`<kept-telegram>`), photos, videos and search as three levels (Light: nothing to download; Recommended: Whisper
and the 0.6B embedding, 1.2 GB; Best: the 4B embedding and the 4B vision model too, 6.5 GB, suggested when a
graphics card is found), the checks of the settings page in plain words (only those the chosen level uses), and a
first chat (Saved Messages). A level changes the settings as the settings page would and queues the model downloads
(one after another, the `models` job). Steps tick from the real state (the components announce changes); finished
or skipped is the meta key `setup_done`. Until then the home page offers the guide and serve's first browser tab
opens it; the settings page links to it.
*Why:* every piece existed, but on four pages in the order of their
code, with words like api_hash and secret store; a wizard that walks the order of need, built from those pieces,
keeps one implementation of each. Rejected: a separate desktop installer (a second UI to keep).

## D084 — Every link of a post gets Telegram's preview and Instant View (2026-12-16)

`links.capture` asked Telegram for a preview only when the message had none, and stopped at the first link it could
build one for: in a post with three links, two were never asked. Now every link is asked (`getLinkPreview`, then
`getWebPageInstantView` when the preview has one: the short preview and the full one, Q94), except the link the
message shows a preview of already; Telegram posts, X mirrors and threads were per link already. On the card the
tabs under the text stay the main link's (the one Telegram shows, else the first captured); each further link gets
its own row of tabs below, under its address. The doctor counts a message missing while any of its links is unasked.
*Why:* a post often cites several sources; one preview each is cheap (one paced request per link, settled once per
address). A headless browser in a private profile for what Telegram cannot preview (Q95, Q96) was postponed while
Telegram's previews serve: 30-TODO.

## D083 — The doctor: what is missing, and a fix that queues the rest (2026-12-15)

`kept doctor` (the Doctor job, the 🩺 Doctor page) walks through the archive and counts what Kept's own rules would
make or fetch and have not, by kind and by chat: the text search's entries, facts, picture fingerprints and file
headers (made here, in seconds, by `--fix`); text in pictures, transcripts and the search by meaning (`--fix` queues
the Offline steps); stored files missing or wrong, files not downloaded, stretches of history never read and links
never asked about (`--fix --telegram` queues one sync of those chats and one link capture). It changes nothing
unless asked to fix; its last report is `rebuildable/doctor.json`. Each chat's settings count (D080); chats out of
"all chats" are not checked against Telegram. Fix queues through the queue (D081, `jobs.enqueue`), so the Telegram
work stays one run at a time and honours FLOOD_WAIT; serve starts the queued jobs. Manual only for now (Q92).
*Why:* the fills were scattered (the viewer's start made some only when the whole index was gone, the offline steps
only ran at the end of a sync with files) and nothing said what was missing: 4,000 messages had no vectors and the
search silently used words alone. A single job doing everything without a check first was rejected (Q90): the
check shows the cost before reading time on the account is spent.

Found with it: a sync without downloads now still makes the search by meaning (message texts need no files); and
Stop sets the run's `stop_requested` flag, which each run watches every 2 s (`jobs.watch_stop`), since Windows
delivers Ctrl+Break only within one console: a viewer started again could not stop a run it found.

## D082 — The program in subpackages (2026-12-15)

`src/kept` was 60 modules side by side; it is now grouped by what each part works on: `cli`, `core`, `store`,
`keys`, `sources/telegram`, `sources/x`, `steps`, `runs`, `viewer` (with the frontend's `web/`), `assistants`;
`__main__.py`, `upgrade.py` and `transitional/` stay at the top, where the project's rules name them (10-ARCHITECTURE).
Every import is absolute; loggers keep their short names (`kept.sync`), so log lines and the log settings read as
before. `kept/keys`, not `kept/secrets`: `.gitignore` keeps every `secrets/` folder out of git, a guard worth more
than the name. `-m kept <command>` is unchanged (the MCP setups on other machines keep working). `viewer/viewer.py`
(4,168 lines) is split with frontend step 4: the message cards and the timeline become components, and most of
what the file builds moves to them. Q89.
*Why:* subpackages by subject, rather than a flat package with name prefixes (`tg_sync.py`): the sources are
several now (D060), and a folder says which part a file belongs to.

## D081 — A job queue: one run per resource, the rest wait (2026-12-15)

A job that needs a resource another run holds (Telegram's session: sync, links, chats) is queued instead of refused:
`job_queue` in the archive (schema 33, `transitional/archive_0033_job_queue.py`), oldest first per resource; a job
queued behind others for its resource waits behind them even when the resource is free a moment. The same job with
the same values is not queued twice. Serve's background loop (the scheduler's thread) starts queued jobs every 2 s
as their resources free up; a due schedule whose resource is held is queued too (it used to be retried every 30 s).
**Cancel** takes a job out of the queue; **Stop** interrupts the running one as Ctrl+C does (it ends after its
current step), and the next queued job then starts by itself. Values are checked when queued, not when started. A
sync started on the command line holds the session too (it records its run), so queued jobs wait for it; the queue
itself runs only while serve runs. The user: "we need some kind of jobs queue, one sync at a time, with ability to
cancel and interrupt".
*Why:* a queue in the archive survives a restart of serve; refusing and asking the user to come back later was the
alternative, and a queue in memory would lose waiting jobs on restart.

## D080 — Per-chat settings (2026-12-15)

Each chat has its own settings beside the MCP share (D059), kept in `overlay_chat_settings` (the latest row per
chat and name wins; no migration): **in all chats** (left out of `--loaded` and the jobs' "all archived chats"
when off), **sync** (incremental or full, D079), **files** (all, up to a size in MB, or none: files over the size,
or all of them, stay pending, so a later change downloads them), **text in pictures** and **transcripts** (off: the
OCR and Whisper steps pass over the chat's files, in a sync and in the offline jobs; transcripts off also stops
asking Telegram and X for them), and **shared with AI assistants**. Declared once (`chat_settings.py`), set in the
chat's header (⚙) and in the Chats card of the settings page with the same controls. Q88.
*Why:* per-chat rows in the overlay the MCP share already uses, rather than per-chat sections in settings.toml
(chat ids in a file the user edits, and a second place to look).

## D079 — Incremental sync by default; full on request (2026-12-15)

A sync reads a chat newest first. A message older than `[sync] reread_days` (7 by default) inside a stretch an earlier
run read (a coverage span) is not read again: when that stretch reaches the chat's first message the read stops
there; otherwise it jumps below the stretch and goes on, so an interrupted first sync is finished and holes are
filled by the next run. So: new messages, the last days again for edits and deletions, and whatever was never
reached. Deletions are concluded only above the first message passed over. A chat never read before is read in
full; so is any run with `--full` (the Sync job's Full flag) or a chat set to full (D080); a run with dates, skip or
limit reads its range as before. The run's span reaches down to the stretch passed over, so the spans join.
Q87 (Q19 a).
*Why:* re-reading whole histories on every run costs hours and Telegram's patience (account safety); stopping at the
newest archived id alone would never see edits.

## D078 — Logging in to Telegram from the Secrets page (2026-12-15)

The Secrets page's Telegram section takes the API keys into the secret store and runs the login one step at a time
(phone number, code, email and its code, two-step password), each answered on the page: one login at a time, in the
viewer's process, on its own thread, holding Telegram's session meanwhile (`jobs.HELD_HERE`: no sync starts beside
it, and it does not start beside one), closed when ready (the account's name shown), cancelled, or idle ten
minutes. What is typed goes to this PC's viewer with the write token and is never logged. `kept login` stays.
*Why:* a double-clicked Kept has no terminal, and the first login was terminal-only (the user: group 1 of "what's
next", "go on"). Rejected: a job for the login (a job has no way to ask the page), TDLib kept open in the viewer
(it would hold the session against every sync).

## D077 — The git sources are submodules; one script builds everything (2026-12-15)

TDLib, vcpkg, whisper.cpp and llama.cpp are git submodules (`.gitmodules`: shallow, build leftovers inside them
ignored); the repository records their commits, a test checks each is the one ALLOWLIST approved. `scripts\build.cmd`
builds everything from a fresh clone: missing submodules by `git submodule update --init --depth 1`, the files
(vcpkg.exe, vec1) by SHA-256 and signature, each part skipped while its stamp shows the same inputs, then the app.
*Why:* the user: "I want a single script that could rebuild everything without any manual work, but skip existing
parts"; "can we use subrepos for that?"; Q86 "yes, do". Rejected: commits kept in the build script (a second
record); full clones (llama.cpp's history); submodules for vcpkg.exe and vec1 (a release binary, and headers from a
release archive: files with SHA-256 instead).

## D076 — Versions, builds and upgrades: Semantic Versioning, a plan at start, transitional code apart (2026-12-15)

The version is Semantic Versioning 2.0.0, from `pyproject.toml` alone; a build adds its date and commit as build
metadata (`0.1.0+20261215.a4f9da8`; `+dev.<commit>` from the source tree). The build knows the version of each data
format it writes (the archive's schema, the secret store's format, TDLib's version); the data records which build
wrote it last (`backup/kept.json`). Every command first compares the two and makes a plan: nothing, a migration
after a backup, or a refusal (newer data, or no way up), untouched; `kept upgrade --check` prints it. The archive's
schema constants are the current schema; a new archive is made at once from them, an older one is migrated. Code
that only upgrades from older versions lives in `kept/transitional/`, each module with a card saying when it may go,
imported by `kept/upgrade.py` alone (a test checks).
*Why:* the user: "write a spec that all transitional code should live separately; also we need some kind of build
concept so we could know do we need to run migration or not"; "build should conform to semantic versioning".
Rejected: migrations inside archive.py (transitional code mixed with the current); a build number apart from the
version (two sources); deciding from `kept.json` alone (each format keeps its own marker, the authority).

## D075 — The app is called Kept (2026-12-15)

The product, its command (`kept`), its data folder (`%LOCALAPPDATA%\Kept`), its window and tray titles are **Kept**.
The Python package keeps its name (`tg_sync`) for now; renaming it is a separate change, as is the repository.
*Why:* the user: "tg-sync is outdated, we changed to tg-keep and it's not tg anymore"; Q81 "Kept". Rejected: Trove
(the National Library of Australia's service), Cairn, Hoard.

## D074 — The first distribution: a self-contained Windows app (2026-12-15)

A folder (zipped) with python.org's embeddable Python 3.14.11, the program, its native binaries and a launcher,
installed to `%LOCALAPPDATA%\Programs\Kept`; nothing else needed on the PC. **No models in it**: the app downloads
them, each checked by its SHA-256 from ALLOWLIST. **Data apart from the program**, in a folder the user chooses
(`%LOCALAPPDATA%\Kept` by default), laid out by what it takes to get it back: `backup\` (copy it: it cannot be made
again), `rebuildable\` (Kept makes it again; safe to delete), `downloadable\` (fetched again when needed). The
repo's data moves there once (Q80). Docker and a Python package are later shapes (50-DEPLOYMENT, To do).
*Why:* the user: "create a distributive so I will test on the real production app, not from inside the src"; "the
distributive should be self-contained"; "the first distributive is a Windows app, Docker as todo"; "Python package is
the third option, todo"; "make sure you don't pack huge models, the app should allow to download them"; Q78-Q80,
Q82. Rejected: the repo as the install (code and data mixed); copying this PC's Python 3.12.10 (no security fixes
after it); models in the zip (7.6 GB).

## D073 — serve's icon in Windows' notification area (2026-12-15)

On Windows, `tg-sync serve` puts an icon in the notification area: a left click opens the viewer; the right-click
menu opens it, locks the secret store (shown only while it is open) and stops serve. Windows' own
`Shell_NotifyIconW` through ctypes, a hidden window and its message loop on a thread of their own; the icon is drawn in
code; it comes back when Explorer restarts (`TaskbarCreated`). `--no-tray` leaves it out; there is none on Linux or in
Docker. A failing click is logged and never takes serve down. *Later (2026-12-18):* the menu also opens the app
folder (where kept is installed) and the backup folder (what to copy to back up) in Explorer.
*Why:* the user: "on Windows I want a small icon in the tray". Rejected: pystray or another package (a dependency for
about 200 lines of ctypes); a separate tray program (one more process to start and stop).

## D072 — A key agent, in Python, as serve's child: one unlock for the viewer, jobs and commands (2026-12-15)

`tg-sync serve` starts `tg-sync agent` as its child; it holds the open secret store and answers on 127.0.0.1 (a port
the system picks) to whoever shows its token, written to a file in the user's profile (`%LOCALAPPDATA%` on Windows,
`$XDG_STATE_HOME` or `~/.local/state` elsewhere, mode 600). It hands out named secrets, each one logged with who
asked, never the master key; it ends with `serve` and removes the file. The viewer's store is the agent; a command
uses it while it is open and otherwise unlocks its own store as before. The master key lives in memory locked out of
the page file (`VirtualLock`, `mlock`) and wiped when the store locks; on Linux the agent cannot be attached to or
dumped (`PR_SET_DUMPABLE` 0). The same code on Windows, Linux and in Docker.
*Why:* the user: "agent should be subprocess of serve, I don't want it run constantly"; "compatible with Windows,
Linux and Docker"; Q76 "a" after the analysis (20-KEY-STORAGE). Rejected: plain C (a hand-written JSON parser and
crypto beside the key, a second copy of the store's format, libcrypto or hand-written scrypt on Linux, a build per
CPU, for memory hygiene of one 32-byte key whose secrets reach Python processes anyway); an agent that runs on its
own (a service); ssh-agent or the OS keyrings (no Windows Hello, no passkeys, nothing shared across the three).

## D071 — Vision models read pictures: OCR engines in the user's order, tested in place (2026-12-15)

The OCR step's engine is the first of the user's ordered list (`ocr.engines`: `vision-4b`, `vision-0.8b`, `windows`)
that can run here. A vision engine (Qwen3.5 through llama-server, 127.0.0.1, a random port and key, thinking off,
started on first use and stopped with the step, the GPU slot held) returns the text and a one-sentence description,
forced into a JSON shape by a schema; loops are cut and marked; split emoji are made whole. Pictures reach the model
only as a BMP that Windows decoded (WIC, `wo_to_bmp`), so llama.cpp's image decoder never parses a chat's file.
Descriptions are kept per engine (`derived.media_description`) and join search by meaning. On the settings page each
engine has Test: it reads three of the archive's pictures with it and shows them with the reading, the description
and the time.
**Measured on 40 of the archive's pictures (the user's ticks, 2026-12-15):** Windows OCR 17 right, Qwen3.5-0.8B 38;
the 4B "visibly better" (the user). On the RTX 3050 Ti: 0.8B about 1 s a picture, 4B about 5 s (llama.cpp places the
layers that fit; forcing all on the GPU ran out of its 4 GB).
**Refined (2026-12-15):** the text and the description are two questions (each forced into its own shape, streamed,
and dropped the moment it loops: lines for the text, a repeated phrase for the description), not one answer holding
both: the 4B's loop in the text cost the description (the user: "still"), and asking for the description first would
lose the text to a loop in the description (the user: "it could loop description"). The second question reuses the
first one's work on the picture (0.5 s more on the 0.8B). Asked alone, models wrote paragraphs: the description asks
for at most 25 words and keeps the first sentence.
*Why:* the user: "investigate a vision model, could be better than old-style OCR"; "the third column is visibly
better, but we should allow the user to choose and somehow test all modes in place". Rejected: one fixed engine;
parsing free-form answers (small models echoed the template or dropped the description); llama-mtmd-cli (no switch
to turn thinking off in this version; `llama-cli --reasoning off` has one).

## D070 — Passkeys open the secret store from the browser (WebAuthn PRF) (2026-12-15)

The store's master key can also be wrapped by a passkey: on the Secrets page the browser makes a passkey for tg-sync
(Windows Hello's PIN, face or fingerprint, or a phone) and asks it, through WebAuthn's PRF extension, for a secret
computed from a salt; that secret (through HKDF) wraps the master key. Unlocking asks the passkey for the same secret.
The server keeps the credential id, the site and the salt, never the secret; no signature is checked (nothing to
verify: only the right authenticator yields a secret that opens the store). Passkeys need a site name, so the viewer
is opened as http://localhost:8765 (127.0.0.1 is refused by browsers); a hub needs HTTPS. "Check this browser" says
whether the platform authenticator and PRF are there.
*Why:* the user: "I thought it's a PIN-lock API that modern browsers support: PIN, face or fingertip scanner, and it
doesn't need server support"; then "let's do a". Rejected: WebAuthn sign-in with signature checks (the standard
library has no ECDSA, and it would only prove presence, not open the store); Windows Hello from the viewer's process
alone (it prompts on the viewer's PC, never on the browser's).

## D069 — The scheduler: `serve` starts scheduled jobs like the Run button (2026-12-15)

`python -m tg_sync serve` is the viewer plus a scheduler thread. A schedule (the Jobs page: a job, its parameters,
every N hours) lives in the archive (`job_schedules`, migration 31); every 30 s the scheduler starts each enabled
schedule whose time has come through the same launcher as the page (a child process, recorded as "schedule"). A run
missed while the machine was off runs once at the next start; a job whose source's session is held by another run is
tried again at the next tick. On Windows a scheduled Telegram job still asks for the fingerprint each run, until `serve`
can hand unlocked keys to its children (planned).
*Why:* the user: "how will it work with cron if I don't want to run it manually all the time"; Q70 "go on"; "run
yourself and serve". Rejected: OS cron or Task Scheduler as the only way (Windows Hello needs a person, and the page
could not show or change them); catching up every missed run (three days off would start 72 syncs).

## D068 — Modules: each declares its check and its limits; the settings page tests and orders them (2026-12-15)

`modules.py` registers the modules of each extension point (video and voice transcript sources today; OCR engines,
embedding engines, capturers and sources next): a title, a check (can it run here, and what fixes it; a check that
would ask an outside site runs only when the user presses Test) and the limits of the resources it uses (slots at
once, seconds between starts: FxEmbed and X's video server one request at a time, a second apart; Whisper the GPU's
one slot). The runner builds its limiters from these declarations (the strictest when two modules share a resource).
On the settings page every ordered list shows each module's state, a Test button, the switch and the drag handle.
*Why:* the user: "each module configures its own pacing and throttling"; "in the configuration UI you add different
modules, test them and, if available, reorder their priority". Rejected: limits hard-coded in the runner (a new
module would need a runner change); checks that ask sites on page load (every visit would tell FxEmbed and X).

## D067 — FxEmbed's captions first, X's own playlists as the fallback (2026-12-15)

Transcript source "fxembed" (Q65): the thread request to FxEmbed's API carries `?captions=1`, and its answer lists each
video's caption tracks with their WebVTT segment URLs (FxEmbed#2858, merged 2026-12-14); only the segments' text is
read from X's video server, two requests fewer per video. Where FxEmbed leaves the field out (it could not read them),
the next source of the user's order is tried ("x", X's playlists); an empty list is a known "no captions". The default
order becomes fxembed, x, whisper; the order stays the user's on the settings page.
*Why:* Q65 "yes, switch for the future; you see it as one of the reorderable extractors". Rejected: replacing "x"
(FxEmbed may lag behind X, or be down); asking FxEmbed's status endpoint separately (the thread request already
fetches the same post).

## D066 — Three files: what cannot be made again, static media, and what is computed (2026-12-15)

`archive.sqlite` keeps what cannot be made again (the sources' raw data, the overlay, settings, job runs) and is the
only file backed up before a migration; `media.sqlite` keeps the small media files (static, keyed by hash, never
touched by a migration); `derived.sqlite` keeps what is computed (facts, the full-text index, fingerprints, probes,
text read in pictures and videos, transcripts, vectors): it can be dropped and made again (the expensive parts, OCR
and Whisper, are kept across upgrades but need no backup). Every connection attaches the two others
(`archive.connect`, `archive.connect_readonly`), so queries name tables without their file; a migration creating a
derived table names it `derived.<table>`. An older archive is split once after its migrations: copy, check every
count, drop from the main file in one transaction (foreign keys off: the old references cross what moves), compact,
rebuild the full-text index (compacting renumbers the rows it points at). The references to `media` are dropped:
SQLite cannot check them across files.
**Measured on a copy of the real archive (2026-12-15):** schema 28 to 30 plus the split in 10.7 s, every table's row
count unchanged, search working; `archive.sqlite` 216 MB to 56 MB, `media.sqlite` 158 MB, `derived.sqlite` 12 MB.
The copy was made and deleted in the scratch folder on this PC.
*Why:* the user: "now splitting fixed and rebuildable parts became important: we don't need to back up static files
and automatic overlay caches and indices, as they can be rebuilt locally". Rejected: a backup of chosen tables only
(a restore would have to stitch tables back into a live file); one file per table kind beyond three (more files to
attach for little gain).

## D065 — Jobs: one registry, the same from the web page and the command line (2026-12-15)

`jobs.py` declares each job once (command, parameters, exclusive resources such as a source's session); the command
line runs it in place, the Jobs page starts the same command as a child process with its own log, follows its live
progress and stops it as Ctrl+C would. Every run from either side is recorded (`job_runs`, migration 30); a run whose
process died without saying is closed as such. Two runs holding the same resource are refused, whatever the source;
offline jobs run alongside.
*Why:* the user: "all jobs should be manageable from the web UI alike with the CLI", and "why mention Telegram
specifically? It's one of the sources". Rejected: running jobs inside the viewer's process (a long sync would block
it, and a crash would take the viewer down); a separate job list for the page (the two would drift apart); a
`telegram` flag on jobs (the next source would need its own).

## D064 — Upgrades keep everything: a backup before migrating, newer archives refused (2026-12-15)

Before applying migrations, `archive.connect` copies the archive (SQLite's online backup) to `output/backups/`,
keeping the last three, and refuses to migrate when the disk cannot hold the copy; an archive whose schema is newer
than the program is refused untouched; each migration runs in its own `BEGIN IMMEDIATE` transaction, and one applied
meanwhile by another process is skipped. Release rules ([50-DEPLOYMENT](../20-technical/50-DEPLOYMENT.md)): the raw
layer is never dropped or rewritten, derived data is rebuilt by steps rather than migrated, the overlay keeps a key
mapping, golden archives of each release are upgraded in the tests, and a neutral export keeps the data readable
without tg-sync.
*Why:* the user: "we should think about data migration so everything downloaded is kept when we release a new
version". Rejected: migrating without a copy (a faulty migration would have no way back); letting an old version open
a newer archive (it would write rows the newer schema does not expect); one transaction for all migrations (a long
lock on a large archive, and a partial upgrade could not resume).

## D063 — One secret store for every account, on Windows and Linux, managed in the web page (2026-12-15)

Secrets are named per account and module (Telegram accounts, proxies, Google cookies for yt-dlp, mailboxes, cloud
APIs, worker tokens), sealed with the portable `secretbox` under one master key; a platform unlocker unwraps that key:
Windows Hello on Windows, a passphrase (scrypt) anywhere, or a key file / Docker secret when opted into. The web page
lists every account and what is stored (never the values), adds, replaces and removes them, and locks and unlocks.
Planned in [20-KEY-STORAGE](../20-technical/20-KEY-STORAGE.md); today's single vault record is migrated into it.
*Why:* Q67 ("generic enough to work on Linux and Windows and manageable through the web page"), "we could have many
accounts", and yt-dlp's Google sign-in. Rejected: AES-GCM through Windows CNG (Windows only: the standard library
has no AES, and secretbox runs anywhere); Windows Hello as the only unlock (a NAS has none); secrets in the settings.

## D062 — Deployment: a hub, workers that come and go, a built-in scheduler (2026-12-15)

One program in three shapes ([50-DEPLOYMENT](../20-technical/50-DEPLOYMENT.md)): a single PC; a **hub** (a NAS in
Docker: the archive, the viewer, the scheduler, the sources, the light steps, always on); **workers** (the laptop's
GPU) that pair once, lease batches of heavy steps from the hub's queues, and give them back when they leave (leases
expire). `serve` runs the scheduler: jobs and their schedules on the settings page, missed runs caught up; it holds
the unlocked keys in memory, so it runs unattended after one fingerprint or passphrase. The viewer outside localhost
gets a login and HTTPS. Native pieces sit behind a platform layer (TDLib, Whisper, llama.cpp, vec1 built per OS;
OCR and video decoding need Linux counterparts, each a dependency to approve).
*Why:* the user: "how will it work on a small NAS, offloading heavy jobs to my laptop, which isn't available all the
time; how will it work with cron if I don't want to run it manually". Rejected: OS cron alone (Windows Hello cannot
unlock unattended); workers with a copy of the archive (a laptop needs only its batch's inputs); the NAS running the
GPU steps (most have no GPU).

## D061 — The runner: steps in parallel, limited by the resources they name (2026-12-15)

Every derived step (OCR, speech, embeddings now; Telegram's reading, downloads and link captures later) is a `Step`:
its queue is a query for what lacks its output at its engine@version, `process` does the heavy work without
writing, `keep` writes briefly. The runner (`pipeline.py`, [40-RUNNER](../20-technical/40-RUNNER.md)) gives each step a
thread; a batch holds the resources the step names (`gpu`: one at a time; `cpu`: a few; `net:<host>`: one per host;
`telegram`: TDLib's budget and FLOOD_WAIT), and every `keep` holds `db.write`. What shares no resource runs at once;
no step paces itself. A step waits for work while a step it comes after (the sync's downloads) is still running, and
is woken when it produces. One failing item is logged and tried again next run; one failing step stops alone.
*Why:* the user (Q61): "yes, let's start with it", and "for runner we should think what could be run in parallel
without need to pace telegram sync; limitation should be built in". Rejected: a fixed sequence of phases (OCR waited
for the whole chat's downloads, Whisper for OCR); each step pacing itself (two GPU steps would fill 4 GB together);
worker processes (ctypes calls and subprocesses already release Python's lock, and only one process may open TDLib).

## D060 — A neutral data model: TDLib becomes one source adapter (2026-12-15)

The archive gets a source-neutral layer ([30-DATA-MODEL](../20-technical/30-DATA-MODEL.md)): sources, containers,
items, versions, attachments, links, identities; documents (every text worth indexing: item text, link pages, text
in pictures and videos, transcripts, descriptions, summaries) with their full-text index and vectors; annotations
(tags, summaries, captions, entities, topics) with their origin (user, rule, source, model@version) and status
(suggested, accepted, rejected). Each source (Telegram, WhatsApp, X, Toggl, mail) is an adapter: it keeps its raw
data verbatim and normalizes it into the neutral layer, which is **derived and rebuildable**; containers and items
get stable integer ids from a registry that rebuilds never touch, and the overlay refers to those. Everything
downstream (search, tags, enrichers, MCP, the viewer's common card parts) reads only the neutral layer. Moved in
steps, the archive working after each.
*Why:* the user: "we should generalize the data model so TDLib will be just an implementation, not the base", with
WhatsApp, Twitter, Toggl and mail to come. Rejected: forcing other sources into Telegram's tables (TDLib's JSON would
stay the model, and every consumer would grow source cases); writing the neutral layer as the only copy (a better
normalizer could not redo old imports); per-message link captures (the same link shared in three places would be
captured three times).

## D059 — An MCP server for AI assistants: off until wanted, shared chat by chat (2026-12-15)

*Removed by D114 (2026-12-17); how it was built: [30-REMOVED](30-REMOVED.md).*

`python -m tg_sync mcp` (mcp.py) speaks MCP over stdio (newline-delimited JSON-RPC 2.0; protocol versions
2025-06-18, 2025-03-26, 2024-11-05), standard library only; started by the assistant (Claude Code: `claude mcp
add`; Claude Desktop: `claude_desktop_config.json`; both lines are on the settings page, "This PC"). It reads the
archive only: no TDLib, no fingerprint.
**What it hands out goes to the assistant's provider** (Q57: "yes, if the user wants to"): `mcp.enabled` is off by
default (every tool call refused), and only the chats the user shares are visible (Q59): each chat's header has a
switch, kept in the overlay (`overlay_chat_settings`, migration 28; view `chat_settings`, name `mcp`). Pictures only
with `mcp.pictures` (off; text, including text read in pictures, otherwise); changes with `mcp.changes` (on: the
user's own tags, joining and splitting blocks, undo; the overlay only, never Telegram's data) (Q60). At most
`mcp.max_results` messages per answer. Every call is logged with what went out ("4 message(s) from chat(s) …").
**Tools:** list_chats, search (the viewer's smart search: words and filters, newest first without words), get_message
(text, preview, text in pictures and videos, transcripts, tags, earlier versions, files), context (neighbours and the
block), timeline (paged), list_tags, get_picture, tag_message, join_messages, detach_messages, undo_block_change. Each
message carries its viewer link for citing. Search by meaning joins `search` once the vectors exist (D053).
*Why:* the user: "let's think about MCP server"; Q57-Q60. Rejected: the official MCP Python SDK (a dependency; stdio
JSON-RPC is small); an HTTP transport (a port, when both clients start a stdio server); every chat visible once the
server is on (the provider would see private chats the user never meant to share).

## D058 — Proxies: TDLib's own for Telegram, urllib's for other sites, secrets in the vault (2026-12-15)

**Telegram:** the settings page's *Proxy* section (`proxy.telegram`: none, SOCKS5, HTTP CONNECT or MTProto; host,
port, user). At every session start, right after `setTdlibParameters` and before login, TDLib's own proxy list is
made to match: the matching entry enabled (added if missing), or any proxy disabled for a direct connection. TDLib
keeps the list in its encrypted database. **Other sites** (FxEmbed, X's video server): `proxy.web`, `system` by
default (urllib's own lookup: HTTPS_PROXY, NO_PROXY and Windows' Internet Settings, as before), `none`, or a given
HTTP proxy. A **password or an MTProto secret** is kept in the vault record, sealed under the Hello-derived key
(`python -m tg_sync proxy-secret`, one fingerprint), never in the settings. The "This PC" panel checks the connection:
a TCP connection to a Telegram data centre through the proxy (SOCKS5 or CONNECT), no data sent; a proxy with a login
is only checked for an answer (its password opens with the vault, at sync time).
**This PC (2026-12-15):** `chisel.exe` serves SOCKS5 on port 1080 (no login) and `privoxy.exe` HTTP on 127.0.0.1:8118,
with `HTTPS_PROXY=http://localhost:8118` in the environment. SOCKS5 127.0.0.1:1080 passed the check, but **no proxy is
set by default, nor on this PC** (the user: "for proxy don't set it up by default"): Telegram connects directly
until the user picks one on the settings page; other sites stay on `system` (privoxy, through HTTPS_PROXY). Chisel
answers slowly (1.2-1.7 s for the SOCKS greeting, about 2.4 s to reach Telegram), so the check waits up to 15 s.
*Why:* the user: "let's setup proxy" (and earlier, "you should allow proxy configuration"). Rejected: Telegram
through privoxy's HTTP CONNECT (one more hop, and privoxy may limit CONNECT ports); our own SOCKS client for urllib
(privoxy already gives an HTTP proxy); the password in the settings (they are not secret storage).

## D057 — OCR of video frames: the first, then every N seconds, distinct texts only (2026-12-15)

The OCR step also reads stored videos and animations (not round videos or video stickers): our Media Foundation
helper (`win_audio.dll`, `wa_frames`) writes the first frame, then one every `ocr.video_every_seconds`, at most
`ocr.video_frames`, as BMP pictures; each is read like a picture, and only texts that say something new are kept
(blank ones and near-repeats, 80% alike after dropping case and punctuation, are dropped), joined in one text per
video. **Defaults 0 seconds and 1 frame: the first frame only** (the user: "set it by default 0 and 1"); 0 frames
turns videos off. The frame settings are part of the stored version, so changing them reads the videos again. A
video Windows cannot decode is kept as read with no text (not retried). The text shows under the video ("Text in the
video") and is searchable.
*Why:* the user: "sometimes there's a caption in the first frame of the video, run it through OCR", then "try to save
every N seconds and up to X images and run OCR, save only different labels". On the archive, a clip with nothing on
its first frame had its caption two seconds in. Rejected: Telegram's video thumbnail (too small to read); ffmpeg (a
dependency, while Media Foundation decodes MP4 already); keeping every frame's text (the same caption 10 times).

## D056 — Tags on the card: hashtags, filters and the user's own (2026-12-15)

Each card's last line carries its tags on the right (views and reactions stay on the left): the user's own tags
first (accent), then its Telegram hashtags, then every sidebar filter it matches (video, Twitter / X, edited...).
Each chip filters the chat by itself, like the sidebar. "+ tag" opens a field suggesting the tags already used (the
user's own, most used first, then the hashtags of every chat) and takes a new one as typed; × removes one of the
user's own (hashtags and filters come from the message and cannot be removed). A new tag appears at once in the
sidebar's "My tags" section (first), with its count; at 0 it leaves. Search: `tag:<name>`.
Stored in the overlay, append-only (`overlay_message_tags`, migration 27; the view `message_tags` holds the newest
state per message and tag), in the stored form: no `#`, lower case, spaces as `_`, no commas (filters are
comma-separated in links), at most 64 characters. The viewer's derived results count a tag change as a firm change.
*Why:* the user: "i want here in the right side tags be rendered. use derived tags from tg #tag, and filterable
attributes from the left menu, make it clickable. allow to add custom tags, propose existing but allow new tags,
custom tags could be removed. new custom tag appear to the left filter menu". Rejected: storing the user's tags as
hashtags edited into the text (the archive never changes what Telegram sent); a tag table updated in place (the
overlay keeps every change, like blocks).

## D055 — OCR: the reading with the most plausible words wins (2026-12-15)

With several OCR languages, each Windows recognizer reads the picture and the reading with the most letters in
plausible words wins: one alphabet per word, lower case, Capitalised or ALL CAPS, no digits inside; a tie goes to the
recognizer whose alphabet the text is in.
*Why:* checked after the user installed the OCR languages: on a Russian screenshot the English recognizer made
lookalike garbage ("nepBbllh 3aKOH P060TOTeXHVIKl") with 206 letters against 202 for the right Russian reading, and
the old rule (most letters) picked the garbage. Rejected: a fixed language order (English pictures are common), a
dictionary (not in the standard library, one per language).

## D054 — A file missing from the fresh message: replaced first, gone last (2026-12-15)

When a download needs the message again (`getMessage`, to renew a file id) and the file is no longer in it:
1. **The fresh message is kept as a new version** whenever it differs (source `download`), its new files queued. The
   viewer's version tabs show both: the newest selected, the earlier one with its old preview (the user: "have it as a
   new version showing the previous one"); a version that differs only in its link preview is labelled "link
   preview rebuilt by Telegram".
2. **A new copy of the same kind** (a preview video for a preview video) in the fresh message: the old file is `gone`
   with "the new copy is in version N", and the new copy is downloaded in the same run (a second pass).
3. **Otherwise, for a link-preview file,** Telegram's preview of the link is asked afresh (a `link_preview` capture
   with the note "rebuilt", asked even when one was captured before); a new copy there is downloaded the same way and
   shows as a preview tab.
4. **Only when neither has one** is the file `gone` as before (D036).
Migration 26 puts the link-preview files marked gone back in the queue once (59 on 2026-12-15: 49 videos, 649 MB,
9 photos, 1 animation), so the next sync applies this.
*Why:* posts on FxTwitter were shown as "video gone" while the videos are still on X (one even had X's captions):
a link preview is shared by every message linking to the page, and Telegram rebuilds it now and then, uploading its
files again under new ids, so "not in the message any more" usually meant "replaced", not "deleted". Rejected:
keeping only the newest preview (the earlier version is history, D015); treating any file of the new preview as the
replacement (a photo is no copy of a video). Downloading the video from X itself is the later fallback (TODO).

## D053 — Semantic search: local embeddings, SQLite's vec1, merged with full-text search (2026-12-15)

**What gets a vector (Q51, "everything possible"):** each message, each block (its messages as one text), and each
text attached to a file or a link: the text read from a picture, a transcript, a link's preview, an Instant View or
page text. A text longer than the model's comfortable length is cut into passages of about 400 words that overlap a
little. Every vector points back to a message, so any hit opens that message (in its block). Each vector stores a
hash of its text, the model and its dimensions: a changed text (an edit, a new transcript) is embedded again, and a
changed model rebuilds the index.
**Model (Q49):** local first, chosen in settings (provider, model file, device); OpenRouter is a later provider of
the same setting (it sends the archive's text out of the machine: off by default, with its own yes). Default model
Qwen3-Embedding-0.6B (Apache 2.0, multilingual, 1024 dimensions, Q8_0 GGUF of 639 MB); queries carry the model's
search instruction, stored texts none; vectors are normalised.
**How the model runs (Q53), a setting with three modes, one pinned llama.cpp version for all:**
`load` (default): `llama.dll` loaded into the viewer through ctypes, the model kept in video memory after the first
query (a query then takes milliseconds) and unloaded after 10 idle minutes; `cli`: `llama-embedding` per batch or
query (about a second each, nothing kept loaded); `server`: `llama-server` started by us on 127.0.0.1 with a random
port and API key, stopped with us. Indexing runs in large batches on the GPU in every mode, the CPU when no Vulkan
device is free.
**Store (Q50, Q55):** SQLite's own vector extension `vec1` (in SQLite's source tree, public domain; first planned
as sqlite-vec, replaced on the user's pointer to https://sqlite.org/vec1.html), its tables inline in `archive.sqlite`
by default, or in a separate
`output/vectors.sqlite` attached to it (a setting). No pure-Python fallback: this Python's SQLite loads extensions
(checked: 3.49.1, `enable_load_extension`); without the extension, search by meaning is off with a clear message,
and search by words still works.
**Search (Q52):** one search box, both kinds merged: FTS5 ranks by words (BM25), the vectors by meaning, and the two
lists are fused by rank (reciprocal rank fusion); each hit says whether it matched by words, by meaning, or both.
Each message gets "Similar messages" (its own vector, no model call).
**When:** "making the search index" is the last step of a sync (its own progress step), and `tg-sync embed` builds or
resumes it alone.
*Why:* the user: "SQLite has a vector extension, let's think how can we implement semantic search". Rejected: an API
model first (private messages leave the machine); a pure-Python fallback (the user expects no other SQLite build);
a process per query as the only mode (about a second per new search); llama-server as the default (a network port,
the kind of server already refused for Whisper); meaning search alone (it misses exact names, numbers, rare words).

## D052 — Live progress bars from a file per running process (2026-12-14)

progress.Progress, given a phase (reading messages, checking links, downloading files, reading text in pictures, transcribing videos or voice messages), writes `output/live/<pid>.json` at once and then at most every 2 s (done, total, bytes of total for downloads, the part of the file being downloaded, time left), and removes it at the end; the viewer reads the fresh ones (under 60 s old) into /status.json and draws a bar on the chat's home row, its page, and under the status line for runs over all chats. A running process counts as "syncing" (the page polls every 2 s), even when it writes nothing to the archive for minutes (a Whisper batch).
Every bar measures something (the user: "don't show if done, if running don't run around, can you calculate overall progress?"): the reading of messages counts against the archived messages of its dates ("1,102 of about 3,073", never shown past 99% while it runs); a first sync, with nothing archived, goes by how far down the message ids it has read (ids count up within a chat); with no measure at all the sentence shows alone, never a sliding bar. Each bar names its step of the run ("Step 2 of 4": reading messages, downloading files, reading text in pictures, transcribing, as the settings enable them). A hidden bar is really hidden (`display:flex` had outranked the `hidden` attribute: a finished chat showed a full bar).
A live file older than 60 s still counts while its process runs (the viewer asks Windows: OpenProcess and the exit code), up to 6 h: the reading stood still for minutes while it checked a page's links against X's video server, and its bar vanished during a sync. Between counted items a step says what it is doing ("now checking links: message 12 of 50 of this page"), which also keeps its file fresh. Rejected: a longer age limit alone (a crashed run's bar would linger for that long).
*Why:* the user, on the home page's "● syncing now · 1,568 pending (9.0 GB)": "i want some kind of progress here". Rejected: a table in the archive (a write every 2 s from every phase, and the write lock the downloads already avoid holding); inferring progress from the archive alone (it cannot see a file half downloaded, or a Whisper batch running); a percent of files instead of bytes for downloads (one 2 GB video among photos would freeze the bar).

## D051 — Fixes shown as commands; Windows OCR installed with DISM (2026-12-14)

The settings page's "This PC" lists, for each problem with a known fix, where to run it and the commands, with a Copy button; the log warning carries the same lines. Windows OCR languages: `dism /Online /Add-Capability /CapabilityName:Language.OCR~~~<tag>~0.0.1.0` in a terminal opened as administrator, one per configured language (`ru` → `ru-RU`, `en` → `en-US`).
*Why:* the user could not find the Settings route on a Russian Windows ("i can't find in russian windows"); command names don't depend on the display language. Rejected: `Add-WindowsCapability`, which failed on this PC (build 26300) with "source files not found" where DISM installed the same component; describing the Settings menus (they differ per language and Windows version).

## D050 — Log levels for tools and outside sites (2026-12-14)

DEBUG (file only): each request to an outside site (web.py: FxEmbed, X's video server: URL, answer code, size, time); each whisper-cli batch (the command, files, length of sound, the GPU ggml reports, time, speed against real time); each OCR read (picture, letters found, language, time); vulkaninfo's device list. INFO: what Whisper is about to do in a chat (how many, on which GPU, model, batch, workers, priority), and the existing progress lines. WARNING: whisper-cli stopping with an error (with the end of its stderr), a failed Whisper batch, a site refusing for load. TDLib requests were already at DEBUG with their times (tdjson.py). No message text or transcript goes to the log, only ids, URLs and timings.
*Why:* the user asked "do you log running whisper, ocr, requests to x or fxembed or other tools?", then "yes add all, with recommended level". Rejected: INFO per request or per batch (hundreds of lines a run in the terminal); TRACE (off by default, so the lines would be missing when a problem has already happened).

## D049 — `verify`: stored files checked against Telegram's declared sizes (2026-12-14)

`python -m tg_sync verify [--deep] [--repair]` (verify.py): size different from the declared one, type contradicting the role, a file missing from output/media, and with --deep contents no longer matching their SHA-256; --repair queues them for a fresh download (the id renewed, checked by permanent id on the first answer). On the real archive (deep, 27 s): 3,927 of 3,928 sizes exact, the one exception an Instant View photo (declared 23.5 KB, stored 92.1 KB, stored before the first-answer check); no type, missing or corrupt file.
*Why:* the user: "what if we had the same problem before? can we validate?" after a reused file id downloaded 237 MB for a 6 MB preview video. Rejected: repairing size mismatches in every sync (a legitimate mismatch would be downloaded again forever); asking Telegram per file (3,928 requests for what the archive already knows).

## D048 — Red only for what can still be fixed (2026-12-14)

Danger red stays for failed downloads and link errors the next sync retries; the summary reads "↻ N to retry" and counts each link by its newest attempt (an error since fixed or settled is not one: the archive showed 10 link errors, 3 open). What is gone for good is neutral: a message deleted in Telegram, a deleted forwarded original, an Instant View no longer available. Download progress takes the file's real size from each answer (a preview video declared at 6 MB was 180 MB: "3013%", a negative time left).
*Why:* the user: "errors are too menacing; red only if recoverable; if files or links are gone we can do nothing, no need for red danger at all"; "something is wrong with the percentage". Rejected: one colour for every problem (alarm fatigue: nothing to do about most of them).

## D047 — The settings page: every setting, kept in the archive over an optional file (2026-12-14)

`/settings` (settings_page.py): every setting is declared once (label, help, control, range or choices, when it
applies), a test checking every dataclass field has its declaration. Layers: defaults < `settings.toml` (optional,
only read) < page changes in `overlay_settings` (migration 25, append-only, the newest row per name wins, NULL puts
the lower layers back: Reset). A change is validated by its declaration and by parsing every value together
(settings.parse) before it is kept; X-Token and Host check like block changes. Cards per section, throttle and
logging folded under Advanced; switches, segmented choices, units, drag-ordered transcript sources, list editors
for mirrors (with a link tester) and translations, the GPU picked from vulkaninfo's list; a health panel. The
derived-results cache counts a page change like a file change. Numbers everywhere through units.py: "15.5 GB",
"1,743 pending".
*Why:* Q45 "settings.toml should be optional, 2 and 3 yes" after "I'm not sure rewriting the file on the server is a
good idea"; Q46 "every setting we have, yes, draw a beautiful UI"; "for size I want a human-readable format, 1.2 GB;
for numbers 3,123 messages". Rejected: rewriting settings.toml (Docker mounts, hand comments, two writers).

## D046 — Video transcripts: sources in order, X's own captions first (2026-12-14)

`[transcripts] sources = ["x", "whisper"]`, tried in order. "x" (xcaptions.py): for an x.com post with a video (by
Telegram's preview of it, so most posts cost nothing), the HLS master playlist from FxEmbed's answer (reused from the
thread question, or asked for older posts) and its subtitle tracks and WebVTT segments from video.twimg.com, once per
post (kind `captions`; none settled, failures retried next run), paced per host, a busy answer ends the run's
requests. The text (X's word-timing tags stripped) shows under the post folded and joins the message's search.
"whisper" (speech.py, Q43 approved): each stored video with sound (not GIFs) of a message without captions, once
per model (`media_speech`, migration 24): its sound to a temporary 16 kHz mono WAV through Media Foundation
(native/win_audio, our code: the decoder's PCM mixed down and resampled linearly), `whisper-cli` v1.9.6 with
ggml-large-v3-turbo-q5_0 on the CPU (cores minus two), the WAV deleted; videos over `max_minutes` (30) skipped.
Measured on the real archive: 15 s of video in 28.7 s (the model load dominates), 81 s in 64.4 s (1.25x real time);
1,932 videos, 27.1 hours: about 22 hours for a first pass, resumable. `whisper_workers` (videos at once, the threads
split between them: helps short clips, where the model load dominates) and `whisper_priority` ("below_normal" by
default, "idle", "normal": the process class of whisper-cli) are settings (the user: "does it parallel? should be
configurable, or a lower-priority task, also configurable").
Batches (`whisper_batch`, 16 files and at most two hours of sound per run): whisper-cli takes many `-f` and loads the
model once per run instead of per video (10-15 s each). Voice messages: `voice_sources = ["telegram", "whisper"]`, Whisper
hearing those Telegram refused (no Premium), an Opus file Windows cannot decode left for later. Backend `whisper_backend`
("vulkan", the GPU through its driver, Q44; "cpu"), a missing Vulkan build falling back to the CPU one; `whisper_gpu_device`
picks the Vulkan device (the user: "the model reloads for every video: why? fix it"; "fall back to Whisper if no Premium,
configurable"). Measured with the Vulkan build on the RTX 3050 Ti (2026-12-14, the real archive): 15 s of video in 6.2 s (CPU 28.7 s),
81 s in 18.6 s (CPU 64.4 s), a batch of 16 videos (432 s) in 32.6 s: 13.3x real time, about 2 hours for the
archive's 27 hours instead of about 22. ggml's default Vulkan device is 0, the integrated Intel UHD on this laptop:
`whisper_gpu_device = -1` now means the first discrete GPU by `vulkaninfo --summary` (the drivers' own tool).
"fxembed" replaces "x" once FxEmbed#2858 is
live.
*Why:* Q42 "implement for now direct getting of the transcript; if not available run Whisper; later take the third
option to get the transcript from FxEmbed when merged"; "it should be configurable". Rejected: asking every x.com
post for captions (most have no video); Whisper first (a dependency, slower than reading existing captions).

## D045 — Chats with an auto-delete timer: marked, never synced (2026-12-14)

The list of chats marks a chat whose `message_auto_delete_time` is set ("⏱ messages disappear after 7 days · not
archived") instead of offering `sync --chat`; `sync_chat` asks `getChat` first and raises `TimedChat` for one, which
the `sync` command reports as skipped. Messages under a timer elsewhere stay placeholders (Q23).
*Why:* the user: "if a chat is time bound you should respect it"; "there could be chats deleted after some time; I
don't think we need to download it, mark it in the list of chats". Telegram's API terms 1.4 forbid keeping such
messages from disappearing. Rejected: syncing them as placeholders only (a chat of empty shells).

## D044 — Text in pictures: engines behind a setting, Windows' own OCR first (2026-12-14)

ocr.py: `[ocr] engine` ("windows" or "none") and `languages` (each reads the picture, the one finding the most
letters wins). The Windows engine is `build/bin/win_ocr.dll` (native/win_ocr, C++/WinRT, Windows.Media.Ocr): pictures
go in as bytes, so no temporary copies of photos are written. Each stored picture (photos and preview pictures, not
stickers or thumbnails) is read once per engine and version (`media_text`, migration 23), after a sync's downloads
or by `ocr`; the text joins the message's full-text search and shows under it folded ("📝 Text in the picture").
On this PC Windows has no OCR language yet: the engine says so and stays off until the features are installed.
*Why:* Q41 "make it configurable, start with Windows"; "later it will run inside Docker". Rejected: OCR in the
viewer at page time (slow, repeated); a model first (a dependency and GPU load before the simple engine is tried).
Docker needs a second engine (a local model server or OpenRouter) behind the same `read(bytes)`.

## D043 — X threads through FxEmbed's API, once per post, paced (2026-12-14)

threads.py: for each x.com (or mirror) post, `GET api.fxtwitter.com/2/thread/{id}` once, ever (kind `thread`: a
thread, a single post or a 404 are settled; errors retried next run); the author's own posts kept, oldest first.
Each other post's media comes through Telegram (its FixupX preview, kind `thread_post`), never from X. Pacing:
`throttle.before_web` (`web_min_delay_seconds`, 3 s; no cap per run: "I think throttling is enough"), a 429 with
a short Retry-After waited once, else 429 or 5xx end the calls for the run; a generic User-Agent. Tests block every
outside call.
*Why:* Q40 "it's OK, do it, but respect API load and throttle". Rejected: `/2/conversation` (others' replies, paged:
more calls for what is not the author's); downloading media from X's servers (a second outside site; Telegram
already fetches it through FixupX).

## D042 — Facts of each message kept at archive time (2026-12-14)

`message_facts` (migration 22, facts.py): content type, own preview, linked sites, forward origin, hashtags, reply
target, own text and duplicate keys of each message's newest version, written by `versions.record` with the version
and backfilled at viewer and sync start (`fill_missing`; `DERIVED` recomputes rows after a change in what is
derived). Tags, the sidebar counts, the duplicate scan, reply links and `from:` search read these columns.
Measured on the real archive (3,073 messages): tag counts 386 to 28 ms, the duplicate scan 234 to 16 ms, reply
links 31 to 1 ms; backfill of 4,373 messages 0.7 s; counts, every tag's members and the duplicate groups identical
to before.
*Why:* "(indexing them at sync time) ... do it". Rejected: SQLite expression indexes on `json_extract` (the site
and hashtag tests are Python functions, which an index cannot use); a cache only (still slow cold and after every
change).

## D041 — The Timeline: every chat by date, read-only (2026-12-14)

`/all` pages every archived message by (date, chat, message) through the same scroll sentinels. Consecutive messages
of one chat render with that chat's own groups and cache (blocks, copies, replies: Q26, nothing joins across chats),
with every card naming its chat in its header (a chip linking to the message there; a label only where the
chat changed scrolled away: "I want some kind of note from what chat the message comes from"). No handles, ✂ or block handles there; the page keeps every loaded
card (one chat's ids do not order across chats) and does not write the reading position into the address. First
version without the tag sidebar and the rail. A lone forward of a post archived in another chat starts collapsed
there (the original is on the timeline too), with *↪ original in …*; not inside a group or album (the user: "hide the
message if it was clearly forwarded from another chat in the super journal; render it collapsed so you can still expand;
don't do this if there's a group"). Then: "but if the group is equal or a subgroup of the original, you can hide
it": a group made only of such forwards whose originals are one post, one album, one sent-together batch or one
block in their chat collapses too; one assembled from separate posts stays open.
*Why:* Q38 "(a) agree": "a virtual chat that merges all messages historically; I don't think you need to join cross
chat". Rejected: plain messages without groups (copies and replies would come apart again); editing from the
timeline (a drop target in another chat would need cross-chat blocks).

## D040 — Translation tabs, stories, transcripts, hidden previews: each asked once (2026-12-14)

- FxEmbed translations: for each `[[links.translations]]` (default `ru`, label "🇷🇺 Russian"), the post's FxEmbed
  URL with `/<language>` is asked as kind `translation`: one more preview tab, never opened first on a tie, and its
  absence never marks a post deleted.
- Stories: `getStory` once per shared story (kind `story`, media `story.*`); "Story not found" is "unavailable":
  🚫 *story gone*, not asked again.
- Transcripts: `recognizeSpeech` once per voice or round-video message without one, the message re-read for up to
  30 s and archived as a version ("transcript"); refused (no Premium) is not retried; searchable.
- A translation is asked only when needed: X's language for the post (FxEmbed's `lang`, kept by the thread
  question) differs from the target and is a language (not `zxx`, `und`); without it, Russian is skipped for
  text that is mostly Cyrillic without Ukrainian or Belarusian letters. The viewer hides a translation tab whose
  text is the original's (the user: "can you detect if the post requires translation at all?").
- Hidden previews (Q39): links in captions and turned-off previews are asked once; the answer shows under a media
  message, as "Built later" on a text one. All four are switches in `[links]`.
*Why:* the user: "add translation to Russian as a separate tab with the flag, configurable"; "I have Premium, get
transcripts if available"; "load stories, and mark as gone"; Q39 "if it's one-off you can go, I don't want to
re-request the same broken on each call; a toggle to skip". Rejected: translations as mirrors (a missing
translation would have marked the post deleted); waiting for the transcript update stream (a re-read is simpler
and survives a missed update).

## D039 — A reply joins the message it answers (2026-12-14)

A reply or quote to a message of the same chat is grouped with it, like copies (D028): the group stands at the
message answered, the reply leaves a placeholder at its own place ("a reply, shown with the message it answers
at"), but replies stay open (only later copies collapse). Its bar says "replies: #M answers #N". ✂ breaks it and
rejoin brings it back (the same `unduplicated` overlay). Every reply's header reads *↩ reply to #N*; a quote shows
above its text; a reply to another chat's message reads *↩ reply to <chat>* and joins nothing.
*Why:* the user: "I can't edit forwarded messages, but I can reply to the message with a comment or quote; those
messages could be joined". Rejected: showing the answered message again at the reply's place (two copies of one
message on the page); collapsing replies like copies (a reply is new content).

## D038 — Derived results persist; sync noise held 30 s; a file decides a copy (2026-12-14)

Duplicate groups, similar pictures and tag counts are kept in `output/viewer-cache.sqlite` (JSON, keyed by the
chat's stamp and the code's own stamp), so a restart is not cold. The stamp splits into firm (messages, deletions,
fingerprints, blocks, settings: recalculated at once) and sync noise (downloads, link captures: at most every 30 s).
Fingerprint pairs are found through slice buckets. Over 100 ms, requests and recalculations are logged at INFO.
A message with a file of its own is a copy only by that file (its id, bytes or picture), never by its caption.
*Why:* "rendering is visibly slow" (a cold page 1.4 s, cold again after every download), "persist the cache but don't
recalculate it too often", "add timings to logs if it takes visible time, >100 ms"; "despite the text is the same,
the videos are probably different" (a download bot's caption joined 43 different videos). Supersedes D032's
"nothing derived is written": still never into the archive. Rejected: pickle (loading it runs code); recalculating
on every download (each page and scroll paid 0.5-1.4 s while a sync ran).

## D037 — Docker auth: a passkey, locked after restart; only secrets sealed (2026-12-14, planned)

In the web UI and Docker, a passkey with WebAuthn PRF gives the secret Windows Hello gives today; the key lives only
in memory, and the server stays locked after every restart until unlocked in the page. Sealed: TDLib's database key,
the API keys, proxy and API passwords (vault file: stdlib encrypt-then-MAC). Not sealed: the archive, messages and
media. Models may be local servers or OpenRouter, chosen per task; proxies for TDLib and for our HTTP calls.
*Why:* Q36 "yes, sounds good, but keep the messages unencrypted"; "allow any types: local and OpenRouter API"; "allow
proxy configuration". Rejected: a key in a Docker secret (at rest on the host); encrypting the archive (D007 stands);
the `cryptography` package (the project stays on the standard library).

## D036 — Deleted is not failed (2026-12-14)

A post that a previewer showing any existing post (a mirror, FixupX/FxTwitter) had nothing for is deleted: 🚫 *post
deleted* in the header instead of a "no mirror preview" note, none of its links are asked about again, and a message
that is only such links (no text of its own, no preview of its own, nothing captured) starts collapsed. A file the
message no longer holds is `gone` (migration 21), not `failed`: never retried, not counted in *N failed*, not red.
Telegram's own preview is asked for the clean link and for the link as shared; both are kept, an identical one shown
once.
*Why:* the user: "failed has a different meaning from deleted", "it's unrecoverable", "render it collapsed", "if
there's something like a historical preview keep it uncollapsed", "don't retry if it was deleted", "for the Telegram
preview try both". Rejected: keeping gone files as `failed` (retried forever, the count never reaches 0); marking
from x.com's own 404 (X refuses previews of live posts too); dropping the shared link (its old cached preview may be
the only trace of a deleted post).

## D035 — Links are asked about clean; linked Telegram posts are loaded as posts (2026-12-14)

Share trackers (`?s=…&t=…` on x.com hosts: the whole query; `igsh`, `si`, `utm_…`, `fbclid`… anywhere) are dropped before Telegram is asked. A `t.me/<channel>/<id>` link is captured with `getMessageLinkInfo` whatever the preview settings, shown inside the card, its media queued as `linked_message.*`. `links` captures archived messages' links without reading history.
*Why:* the user: "try to load this", "remove the referrer parts". The tracked URL got a stale picture or 404 where the clean one got the video; previews of t.me posts 404. Rejected: asking with the URL as written (keeps Telegram's stale cache); re-syncing whole histories to re-capture links (pages every message again).

## D034 — A stale file is renewed from its message first (2026-12-14)

On a 400, `getMessage` gives the file's id with the message as its source, so TDLib can refresh an expired file reference; `getRemoteFile` stays the fallback. A file the message no longer holds fails saying so.
*Why:* the 4 failed preview videos: "File source is not found" in tdlib.log. Rejected: more retries (the same sourceless id fails every time; each file already gets 3 tries on each id, and failed files are retried every run).

## D033 — Sent-together groups ignore the forward source (supersedes D031's source rule) (2026-12-14)

Automatic groups are consecutive messages of the same second and sender again, whatever the forward source; D031's reasons stay ("sent together at 11:20:51 · same sender").
*Why:* Q35: "source doesn't matter: messages from chat 1 could be in chat 2 with some other discussion, and later all moved to chat 3; technically it's the same group". Rejected: splitting by source (it splits one discussion gathered from several chats).

## D032 — Derived groupings are cached per chat, recalculated on the chat's own changes (2026-12-14)

Duplicate groups, copies inside blocks, similar pictures and the sidebar's tag counts are kept in the viewer's memory, keyed by a per-chat stamp: the chat's newest message version, its download states, link captures, deletion events, fingerprints, its newest block change, and the settings file. One duplicate scan feeds both groupings. Nothing derived is written to the archive.
*Why:* "recalculated every time, but is it fast?" (534 ms a page, 347 ms a fragment on 1,300 messages), "we should cache, but recalculate on some signal". Measured after: 42 ms a page, 13 ms a fragment, 0.5 ms for the signal. Rejected: a whole-archive stamp (a sync in another chat would recalculate everything); storing groupings in the archive (stale after a rule or setting change).

## D031 — Automatic groups need the same forward source; every join says why (2026-12-14)

Automatic groups: consecutive messages with the same second, sender and forward source (a mixed batch of forwards splits per source). Every group's bar names its reason ("joined by you", "sent together at 11:20:51 · same sender, the same source", "copies: same link, same file"); later copies read "copy of #N: same file"; each part's tab tooltip says why it is there. Manual joins are in the block log with time and request.
*Why:* the user: "why the group is automatic? what's the rule" (a batch mixed a channel's paintings with an unrelated video), "you should always record a reason why it was joined", "a tooltip with the reason when I hover over the handle". Rejected: same second and sender alone (too coarse for mixed forwards).

## D030 — Pictures that look alike, from Telegram's tiny previews (2026-12-14)

Each photo or video carries a ~40x40 baseline-JPEG preview; `picture.py` decodes it with the standard library (Docker: no Windows or browser decoder) into a 64-bit difference hash (`picture_fingerprints`, derived, filled in sync and at viewer start). `[duplicates]` settings: join at `picture_join_distance` (2) with the same aspect ratio (5%) and the same own text; "similar to #N?" up to `picture_similar_distance` (6), never joined. Bare http(s) addresses without an entity count as links (clickable, and for the link rules).
*Why:* Q34 "make it configurable and let's try"; on the archive the re-saved comic pair is at 0, random pairs ~32, a phone-screenshot series at 2-6 (hence the low default). Rejected: comparing file bytes (re-saves differ); decoding full images (slow in pure Python, and previews suffice for copies).

## D029 — Viewer colours meet WCAG 2.2 AA (2026-12-14)

Every text colour reaches 4.5:1 on each background it sits on (cards, amber and red tinted cards, their header bands, the page), in light and dark mode; lines, ticks and borders are graphics (3:1). Tokens: `--muted`, `--accent`, `--danger`, `--warn`, `--ok` (text), `--on-accent` (text on the accent: dark in dark mode), `--band-tint` (the header bands' grey, independent of the text). No text is faded with opacity.
*Why:* the user: "too low contrast, use the official UX recommendation"; grey header text measured 3.1-4.2:1 and red labels 3.2-3.4:1. Each colour moved to the nearest shade of its hue that passes everywhere.

## D028 — Duplicates join automatically at their oldest copy; collapse, hide and rejoin are undoable (2026-12-14)

Copies: the same forwarded original; the same own text of 16+ characters (links and hashtags removed); the same link or post across mirrors (twitter:<id>, youtube:<id>, tracking parameters dropped) or the same media file, each with no other own text or the same short text. A group stands at its oldest copy; later copies leave jumpable placeholders and show collapsed in the group. Manual blocks win; a copy split off by the user (`overlay_unduplicated`) carries a flag "separated by you" with rejoin (this message) and rejoin group (all split with it). Collapse (any message, `▾`/`▸`), hide (inside a group, "N hidden" brings them back) and every split are part of the block state: logged and undoable.
*Why:* Q29 "yes", Q30 "the oldest, consistent with automatic grouping", Q31 "make it undoable"; the user's flag-and-undo idea for splits. Rejected: joining on a link or picture alone (different comments are different thoughts); the newest copy as the open one (inconsistent with automatic groups).

## D027 — Each sync run records the span of history it read; gaps are shown (2026-12-14)

`sync_coverage`: per run, the oldest and newest message id it went through, whether it reached the chat's first message and whether it started at the newest; saved with every page, so a cancelled run keeps its part. Overlapping spans join; two archived messages in different spans have a gap between them, marked in the timeline with the command that fills it; the chat head says complete, how many gaps, how far back, and how many messages predate tracking (unknown, not gaps).
*Why:* the user: "mark that everything is loaded, i.e. it started to load messages then was cancelled and there's a gap in the history". Rejected: inferring gaps from message dates or ids (deleted messages leave id holes; quiet weeks look like gaps); treating messages archived before tracking as complete (earlier runs were cancelled).

## D026 — Apache License 2.0 (2026-12-14)

`LICENSE` holds the Apache-2.0 text (from apache.org, SHA-256 cfc7749b…); README and pyproject name it.
*Why:* Q21 "ok": an explicit patent grant, no trademark rights (fits the API terms on the Telegram name), the same license as OpenSSL. Rejected: MIT (no patent grant), GPL-3.0 (forks must stay open: not wanted). Binaries must carry the TDLib, OpenSSL and zlib license texts (TODO: build action).

## D025 — Smart search: words and filters in one query, across every chat (2026-12-14)

`cats has:video site:twitter -is:deleted from:"News" in:"Saved Messages" after:2026-01-01`: words go to FTS5 (the last one a prefix), filters are the sidebar's tags (`has:`, `site:`, `is:`), forward origins by name or id (`from:`), chats (`in:`) and days (`after:`, `before:`); `-` excludes; everything must match. Unknown `key:value` is a word (URLs keep working). Without words, results are the newest 200. The chat sidebar stays one tag at a time and shows its term in the search box.
*Why:* the user: "make smart filters part of search, then we could make it more complicated, let the left sidebar clear the filter and work as radio" (Q28 "ok"). Tag queries became templates usable for one chat or all. Rejected: several sidebar tags at once (the list re-counted and jumped).

## D024 — A file already in the archive is reused by its unique_id, not downloaded again (2026-12-14)

Before a download, a stored file with the same `remote.unique_id` (Telegram's permanent id of a file, the same in every chat) is looked up; found, the pending file points at its sha256 and is counted as reused.
*Why:* media was stored once (content-addressed) but fetched again for every message carrying it, and TDLib's copy is freed after storing. Rejected: keeping TDLib's copies as a cache (doubles the disk use).

## D023 — Manual blocks are ordered member lists, made by dragging in the viewer (2026-12-14)

Supersedes D010 for manual decisions; D010's per-boundary rules still propose automatic groups.
- **Manual block** (overlay): an ordered list of messages of one chat, anywhere in it, shown at its **anchor**,
  the message it was dropped on; every other member leaves a jumpable placeholder at its own place. A message is in
  one manual block at most; a block of one dissolves; if the anchor leaves, the first member becomes the anchor.
- **Automatic group** (derived): consecutive messages with the same `date` (second) and sender, such as a forward of
  several messages or a send of several files. Shown joined with a dashed handle and a ✂ to break it. Breaking or
  detaching records **separations** (pairs of neighbours) in the overlay; a manual block always wins.
- **Changes** come from the viewer: `POST /api/blocks` (join, detach, break, undo) with a per-run token and a Host
  check. Every change is logged append-only with the chat's state before and after; undo restores "before" and is
  itself logged. Current state lives in `overlay_blocks`, `overlay_block_members`, `overlay_separations`.
*Why:* the user's drag design (handles, tabs, reorder, drag out, drag a whole block, multiselect) needs order and
non-neighbours (Q24 "sure", Q25 "ok"); the log keeps D010's "when and how" and gives undo (Q27). Rejected:
boundaries only (cannot reorder or join distant messages); member lists without a log (no undo, no provenance).
Q26 (blocks across chats) is open: one chat for now; members carry their chat id so it can be added.

## D022 — The project is named tg-sync; stored identifiers keep the old name (2026-12-14)

Package `tg_sync` (`python -m tg_sync`), log `logs/tg-sync.log`, title "tg-sync"; the README says it is unofficial and
uses the Telegram API (terms 2.2). The Hello key `telegram-sync.vault.v1`, the signed context
`telegram-sync/vault/v1/`, the vault record `telegram-sync/vault/v1` and the TDLib patch's comment keep the old
spelling. The repository's folder (`telegram-sync`) is the user's to rename.
*Why:* Telegram's API terms 2.3 forbid "Telegram" in an app's title unless preceded by "Unofficial"; the user chose
"rename to tg-sync" over "Unofficial Telegram Sync". Stored names are key-derivation inputs: renaming them means a
new key, an unreadable vault and a new login, for no gain.

## D021 — Self-destructing messages are kept as placeholders only (2026-12-14)

`self_destruct_type` set, or `auto_delete_in` > 0: the archive keeps a stand-in (`tgsyncSelfDestructing`) with id,
date, sender, the original content type and the timer; no content, files, links or forward origin.
*Why:* Telegram's API terms 1.4 forbid keeping self-destructing content; the user chose "keep a placeholder" over
skipping, so the timeline shows that a message existed. Rejected: archiving them anyway (breaks the terms), skipping
without trace (a silent gap).

## D020 — A local TDLib patch: "photo" previews keep their video (2026-12-14)

`patches/tdlib-photo-preview-keeps-video.patch`, applied by `scripts/build-tdlib.cmd` (once; skipped when already
applied). In `WebPagesManager::get_link_preview_type`, a preview of type `"photo"` that carries a video (or an
animation) becomes `linkPreviewTypeVideo` with the photo as its cover (or `linkPreviewTypeAnimation`) instead of
`linkPreviewTypePhoto` with the video dropped.
*Why:* x.com posts with video arrive as `"photo"` previews carrying the video; Telegram Desktop plays it, TDLib
logged "Receive wrong document for https://x.com/…" (19 times in `logs/tdlib.log`) and returned only the photo, so
the archive never saw the video. The user chose the patch first ("let's try 1 first, then I consider pushing an
issue" upstream). Cost: re-check the patch at each TDLib update; drop it if upstream fixes this.
Reported upstream: https://github.com/tdlib/td/issues/3835 (2026-12-14). Verified locally after the rebuild:
the x.com message gained a version with `linkPreviewTypeVideo`, the video downloaded, no more log lines.
After the rebuild, the next sync records such messages as a new version (the preview "filled in" with the video).

## D019 — Deletions noticed by sync; forwarded originals checked; archive and Telegram links (2026-12-14)

- **Deletion detection:** after a complete read of a date range (no `--skip`/`--limit`), archived messages in it
  that Telegram no longer returns get a `deleted` event once; the copy stays. A partial read concludes nothing.
- **Originals of forwards** (`origins.py`): a channel origin or a Saved Messages source names a message; sync asks
  `getMessage` (exists / deleted on 404 / inaccessible on 400) and `getMessageLink`, again after 7 days.
- **Viewer:** the forward line's name opens the original in the archive when archived, else in Telegram; a separate
  "↗ Telegram" link when both exist; "🗑 deleted in <source chat>" (renamed from "original deleted", which read as if the linked page were gone). Messages of channels and supergroups get
  "↗ Telegram" from ids alone (`t.me/c/<id>/<server id>`). A deleted message carries a spelled-out note:
  "📦 Removed from Telegram by archive cleanup on …" (our `clean`) or "🗑 Deleted in Telegram, not by this archive.
  Noticed on … while syncing" (anything else), each with "The archived copy is kept."
*Why:* the user: "should be clickable if the message exists in the original chat"; "an icon marking that the
message does not exist in Telegram anymore"; "two links: one inside our preview and another to Telegram"; "if
deleted by the archive the mark should be different from deletion outside the sync, and more verbatim".

## D018 — Link captures through Telegram; mirrors as configurable rules (2026-12-14)

During sync, per message and only through Telegram (`links.py`): the Instant View of a preview that has one,
a preview for a link that had none, and for every `[[links.mirrors]]` rule matching a link (FixupX for x.com by
default) the mirror's preview and its Instant View; `refresh_original = true` also captures Telegram's current
preview of the original link. Each attempt is a `link_captures` row (ok / unavailable / error; errors retried, the
rest not asked again); found files join the run's downloads. The viewer shows the mirror card labelled with the
rule's name, "Telegram's preview now" only when it brings media the message's preview lacks, an archived Instant
View as a readable page (`/iv/<id>`), and "unavailable when checked on …" marks.
*Why:* the user: "if a preview is available but not loaded, load it too"; "sometimes it's downloadable from X
right away, nevertheless try fixup rendering too; have a config file where we store url and preview generator for
it". A message's stored preview can be stale (Telegram showed a video where TDLib's copy had a photo). Rules in
settings rather than code, so other fix-up services can be added without a release.

## D017 — The viewer: standard-library HTTP server on 127.0.0.1, server-rendered pages, FTS5 search (2026-12-14)

`python -m tg_sync view` serves `http://127.0.0.1:8765/`: archived chats, chat timelines (newest first,
`skip`/`limit` paging like OFFSET/LIMIT, optional `from`/`to` dates), search (FTS5 over the newest version's text,
captions and preview titles and descriptions; every word required, the last one as a prefix; optional dates),
per-message version history with "edited by the sender" vs "filled in by Telegram", deleted marks, and media from
the archive with HTTP ranges so videos seek. Read-only connections per request (WAL lets a sync run meanwhile).
Nothing is loaded from the internet; every string is escaped; only http(s), tg, mailto and tel links are links.
No login yet (the user: "don't do it now"; TODO: fingerprint login).
*Why:* the user: "start with web with search" (Q8). Standard library only (D003). Rejected: a JavaScript front end
(a build step and dependencies for no gain at this size), Datasette (a generic table browser, a dependency).

## D016 — Throttling: our rate, Telegram's flood waits with a ceiling, per-site web delays (2026-12-14)

`[throttle]` in settings: 1 request/s of our own to Telegram (the user's choice), history pages of 50 with 1 s
between them, 3 s between requests to the same outside site. **Downloads** (added 2026-12-14, "can we throttle file
download too?"): an average speed cap of 1 MB/s held by fetching files in 1 MB parts (`downloadFile` with
offset/limit) and pausing between parts, 1 s between files, an optional byte budget per run (the rest stays
pending), and `parallel_downloads` = 1 (more not implemented yet). Telegram's `429 Too Many Requests: retry after
N` is honoured with a little jitter and retried, **unless N exceeds `max_flood_wait_seconds` (600)**: then the run
stops cleanly with a message instead of hanging for hours. Every wait is logged.
*Why:* the user asked for a throttling setting before the first real sync; Telegram limits and may flag accounts that
read history too fast (CLAUDE.md §Account safety). Defaults are conservative guesses, to be tuned from the log.

## D015 — Message versions: a version per distinct content; state and deletions kept apart (2026-12-14)

Tables (migration 4): `messages` (identity: chat, id, sent date, sender, album), `message_versions` (append-only:
version number, capture time, `edit_date`, content type, content hash, search text, source, full TDLib JSON),
`message_states` (pinned and `interaction_info`, i.e. reactions, tags, views: a snapshot only when it changes),
`message_events` (`deleted`, `deleted_by_cleanup`).
- **Content hash** (`versions.canonical`): the message without state fields and local noise (`sending_state`,
  unread flags, countdowns, `edit_date`, ...). A TDLib `file` counts only by size and permanent `remote.unique_id`:
  its numeric id is local and `local` holds paths and download progress.
- A new version whenever the hash differs from the newest one, including a change back to an earlier text. A new
  version with an unchanged `edit_date` means Telegram filled something in (a link preview), not a user edit.
- The 👀 review tag is state: `clean` reads it from the newest `message_states` row and from Telegram itself.

*Why:* the user: "you have to figure out how to store message versions" (2026-12-14); Telegram keeps no history.
Hashing a denylist rather than a whitelist keeps any new TDLib content field in the record; the cost, a spurious
version if TDLib adds a noisy field, shows up in the log and is fixed by extending `NOISE_FIELDS`. Rejected:
diffs between versions (full JSON per version is simpler and a few KB each); versions keyed on `edit_date` (misses
previews filled in later and changes Telegram makes without an edit).

## D014 — A detailed log file with secrets masked (2026-12-14)

`logs/tg-sync.log` (rotating 20 MB × 5, git-ignored): every command, TDLib request and answer with timing,
update types, authorization states, rejected answers, and full tracebacks of failures (the terminal gets one line
and the log's path). `log.redact` masks API id and hash, database key, phone number, codes, passwords and email at
any depth. `[logging] payloads = true` adds full payloads, message content included. TDLib's own log goes to
`logs/tdlib.log` at verbosity 2 by default.
*Why:* the user: "have a detailed log in the file for analysis". Masking in one place keeps secrets out whatever
gets logged later.
*Regression (2026-12-14, fixed the same day):* a NullHandler added to keep tests quiet made `log.setup` think it
had already run, so commands printed nothing and wrote no log; the user saw a sync that looked frozen. `setup` now
ignores NullHandlers, and `test_log.SetupTest` guards it.

## D013 — Media: small items inside SQLite, large or video files on disk by hash; manual moves win (2026-12-14)

A file is inline only if it is at most `inline_max_bytes` (256 KB) **and** not an always-external type (video
extensions and `video/*`). External files: `output/media/aa/bb/<sha256><ext>`, written once via a temporary name,
deduplicated by hash. `media move-out|move-in` moves items by hand and logs it in `overlay_media_placement`;
`media rebalance` applies changed settings to everything else and never undoes a manual placement.
*Why:* the user: "let it be not only a setting but file extension too, so videos go external right away"; "hybrid
with ability to move out or move in at my will" (Q17). SQLite's own guidance: small blobs read faster inside the
database, large ones as files; one value is capped at 1 GB while Telegram files reach 2 to 4 GB. Rejected: all in
SQLite (size cap, whole-file backups, no direct playback), all files (many tiny files, no transaction).

## D012 — Production by default; `--test` for Telegram's test servers (2026-12-14)

The real account is the default; `--test` sets `use_test_dc` and uses its own folders (`tdlib-data-test/`,
`output-test/`). Test accounts use numbers `99966XYYYY` (code: X repeated) and are created on first login
(`registerUser`).
*Why:* the user: "make it login to prod by default" (2026-12-14), after the first login went to production and
worked. my.telegram.org suggests test servers while developing: they stay the place to exercise anything that
changes Telegram first (the 👀 tags, and especially `clean`), with no risk to the real account. Test numbers
are shared by everyone, so test data is made up. The server addresses and RSA keys shown on the app page are public
and already built into TDLib: both keys appear verbatim in `td/telegram/net/PublicRsaKeySharedMain.cpp`, the test
address `149.154.167.40` in `ConnectionCreator.cpp` (checked 2026-12-14). Nothing to configure.

## D011 — API keys entered in a window, sealed under the Hello key in Credential Manager; no `.env` (2026-12-14)

`setup_ui.py` (tkinter) asks for `api_id` and `api_hash`. One Credential Manager record, `telegram-sync/vault/v1`,
holds the salt, the check value and the API keys sealed with a key derived from the same Hello signature as TDLib's
database key (`secretbox.py`: HKDF keystream plus HMAC-SHA256, fresh nonce per seal). One fingerprint per start
unlocks both.
*Why:* the user asked for the keys "stored in the Windows wallet securely under fingerprint". Credential Manager
alone (DPAPI) would let any program of the user read them silently; sealing under the Hello key keeps the
fingerprint in the loop. The standard library has no AES, hence the HKDF/HMAC construction. Rejected: `.env`
(plain text on disk), the salt in a file beside TDLib's database (two places to lose).

## D010 — Blocks are decided per boundary; rules propose, manual decisions win forever (2026-12-14)

A block is a run of consecutive messages in one chat. Between every two neighbouring messages there is a
**boundary**, either *joined* (same block) or *separate*.
- **Rules propose:** each rule run writes, per boundary, its verdict with the rule name and version, the signals
  that fired (same album, same `date`, same source, reply, gap in seconds) and a confidence. Rule verdicts are
  derived data, applied automatically but marked as proposals in the viewer so they can be reviewed.
- **Manual decisions are recorded in the overlay, append-only:** boundary `(chat_id, message_before, message_after)`,
  the decision (join or separate), **when** (UTC time), **how** (viewer, command line, accepting a proposal) and
  the verdict it overrode. The newest manual decision on a boundary is in force.
- **Precedence:** a boundary with a manual decision is never changed by a rule, whatever rules or versions come
  later. A manual *separate* is a permanent "cannot join": the user's "if unmerged manually, don't touch it".
- **Effective blocks** = the rules' verdicts, with every manual decision applied on top.

*Why:* the user: "propose merging, but if unmerged manually don't touch it, so you have to record decisions, when and
how; manual will take precedence" (2026-12-14). Rejected: storing block membership lists (a new message or a rule
change would have to rewrite them, and a manual split could be silently undone).
*Limit:* a block cannot skip over a message in between. The user expects interlinked messages ("I will definitely
have them, but for now let's see", 2026-12-14): add a manual "link" decision when real cases show the shape.

## D009 — Three layers: raw exports never change; corrections are a metadata layer over them (2026-12-14)

| Layer | Holds | Rule | File |
| --- | --- | --- | --- |
| **Raw** | every captured version of every message (full TDLib JSON), media, previews, Instant View, page snapshots | **Append-only.** A change in Telegram adds a version; nothing is updated or deleted, deletions included (recorded as an event) | `output/archive.sqlite` + media folders |
| **Derived** | rule-made blocks, extracted text, FTS index, later summaries and embeddings | Rebuildable from raw at any time; may be dropped and recomputed | `output/archive.sqlite` (own tables) |
| **Overlay** | the user's corrections: block merges and splits, chat policies, manual media placements, later notes and labels | Refers to raw data by key; never written by sync; wins over derived | `overlay_*` tables in `output/archive.sqlite` |

*Why:* the user: "it should not change original exported messages; it will be a metadata layer over" (2026-12-14),
and "1 db, overlay is integral part" (Q16). Overlay tables are prefixed `overlay_` and only user commands write them.
Rejected: corrections as flags on message rows (a re-sync or rebuild could overwrite them); a separate overlay file
(proposed first, for independent backups; the user prefers one database).

## D008 — Windows Hello through a C++/WinRT DLL; the TDLib key is derived from its signature (2026-12-14)

`hello_key.dll` (C++/WinRT, Windows SDK) signs a salted challenge with a Hello key credential; HKDF-SHA256 over the
signature gives TDLib's database key. Only the salt and a check value are stored.
*Why:* the user has the Windows SDK and Visual Studio (Q7), whose C++/WinRT projection makes the documented
`KeyCredentialManager` API short and safe; raw COM from `ctypes` would be fragile, and the `winsdk` Python package a
new dependency. Deriving rather than wrapping needs no cipher, and the standard library has no AES.

## D007 — Windows Hello protects only TDLib's database key; the archive stays unencrypted (2026-12-14)

The TDLib `database_encryption_key` is wrapped by a Windows Hello (TPM) key: fingerprint at every start, no
recovery code; losing the Hello key means a fresh Telegram login. The archive in `output/` is plain SQLite and files.
*Why:* the auth key is what gives access to the account; the archive is not sensitive enough to the user (Q6), and
encrypting it would make it unreadable after a lost Hello key unless a recovery code were kept. Rejected: a master key
for both, with a recovery code; EFS or app-level AES for the archive.

## D006 — Fetch `vcpkg.exe` with curl and check its signature before running it (2026-12-14)

`vcpkg-tool` release `2026-11-30`, SHA-256 `7c4019759e715731e068fe689b91e3c95c0dd2d3e64da80300c0e90cc3ca565b`,
Authenticode valid (Microsoft Corporation, Microsoft Code Signing PCA 2024). Telemetry off (`vcpkg.disable-metrics`).
*Why:* `bootstrap-vcpkg.bat` runs the exe right after downloading it, and vcpkg pins no Windows hash. Visual Studio's
bundled `vcpkg.exe` was rejected: it has no classic mode ("This vcpkg distribution does not have a classic mode
instance").

## D005 — Archive in SQLite plus media files, with our own message versions (2026-12-14)

One SQLite database (standard library `sqlite3`) holds chats, messages and every version of a message (its
`edit_date`, a content hash, the full TDLib JSON, and the extracted link preview); media files sit beside it, named by
TDLib's remote file id.
*Why:* an ongoing sync needs updates in place and version rows (Q2, Q3); JSON or Markdown
files would need rewriting on every edit. Markdown or HTML views can be generated from the database later.

## D004 — Build TDLib from source with Visual Studio's toolchain and a pinned vcpkg (2026-12-14)

MSVC 14.44, CMake 3.31.6 and Ninja from the installed Visual Studio 2022; OpenSSL, zlib and gperf from a vcpkg clone
pinned to commit `d7174ea7` (OpenSSL 3.5 LTS, zlib 1.4).
*Why:* TDLib publishes no Windows binaries; a prebuilt `tdjson.dll` from a third party is unauditable code with the
account's keys in reach. vcpkg's newest tag `2026.10.16` was rejected: it pins EOL OpenSSL 3.6.5 and zlib 1.3.2 with
CVE-2026-85091.

## D003 — Call TDLib's JSON interface through `ctypes`, no wrapper package (2026-12-14)

*Why:* four C functions are the whole interface, and TDLib ships a Python example of it. The community wrappers
(Pytdbot, aiotdlib, python-telegram) are small projects that would add a trust risk larger than TDLib's own.

## D002 — TDLib rather than Telethon (2026-12-14)

*Why:* TDLib is Telegram's own library, under the `tdlib` organization. Telethon (MIT, 12k stars, active) has a single
maintainer, moved from GitHub to Codeberg in 2026, and calls v1 "for the most part in maintenance mode". The cost is
a one-time C++ build. Pyrogram was out: archived in 2024.

## D001 — Read as a user account over MTProto (2026-12-14)

*Why:* the alternatives lose the preview. The Bot API's `Message` carries only `link_preview_options`, not the
preview's content, and a bot cannot read history. Telegram Desktop's export drops previews in its source
(`export_data_types.cpp`: `MTPDmessageMediaWebPage` → `// Ignore web pages.`). Scraping `t.me/s/<channel>` works
without login but only for public channels, and its HTML can change; it stays a possible fallback.
