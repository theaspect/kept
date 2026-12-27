# Viewer

The viewer shows the archive in your browser: every chat as a timeline, all chats by date, search by words and by
meaning, and the pages that set kept up and run it. It runs on your PC and is reachable from this PC only. Changes you
make in it (tags, blocks, collapsing, hiding) are kept beside the messages and never change them, and Telegram is never
touched.

[Back to the main README](../../../README.md)

## Starting it

- **`kept.exe`**, or `kept serve`: the viewer, plus the scheduler, the background run and the icon in the
  notification area. Click the icon to open the viewer; right-click it to open the app folder or the backup folder,
  turn the background run on or off, lock or unlock the secret store, or stop kept. Options: `--port N`,
  `--no-browser`, `--no-tray`.
- **While the secret store is locked** (after every start of kept, or 24 hours unused: a setting), Telegram's syncs and
  downloads wait. The tray icon carries a padlock, and every page shows **🔒 Unlock** beside the menu: a click
  unlocks it with Windows Hello (or opens the Secrets page when the store has no Windows Hello unlock). Right-click
  the icon > *Unlock the secret store…* does the same from the tray, and the ☰ menu has *Unlock the secret store*
  or, while it is open, *Lock the secret store*.
- `kept view`: only the viewer, with nothing running behind it (`--port N`, `--no-browser`).

It opens at `http://localhost:8765/` by default (Settings > *Viewer*).

## Pages

| Page | What it shows |
| --- | --- |
| **Home** (`/`) | every archived chat with its photo, counts, date span and state (syncing, pending, failed, *✓ all messages*), refreshed live, with a progress bar for what is running. The ★ chats come first, in your order (drag a row by the handle on its right edge, as messages in a chat); a chat without ★ is folded under *Hidden chats*, in your order too. Drag a chat into *Hidden chats* to hide it (onto the folded button: at its top), or out of it to star it again, where you drop it. ☆/★ in *All your chats* moves it: off to the top of *Hidden chats*, on to the bottom of the ★ list (the main page itself shows no stars: it is the ★ chats). A chat you archive is ★ until you unstar it. The background run works through the chats in this order; *N failed* opens that chat's failed messages |
| **All your chats** (`/chats`) | every chat the archive knows: your chat list and the chats messages were forwarded from, archived or not. Filter by name, by kind, by folder, archived or not; sort by name or date. **Archive** starts a sync of a chat that is not archived yet. A chat with an auto-delete timer is marked ⏱ and never synced |
| **Chat** (`/chat/<id>`) | the chat's timeline, below |
| **Timeline** (`/all`) | every archived message from every chat by date, each card naming its chat. A forward of a post archived in another chat starts collapsed, with *↪ original in …*. Read-only: join and cut in the chat itself |
| **Search** (`/search?q=…`) | results from all chats, sorted by best match, newest or oldest ([search](#search)) |
| **Message versions** | every captured version of one message: click a card's date |
| **Instant View** (`/iv/<number>`) | an article saved from Telegram's Instant View, readable offline |
| **⚙ Settings** (`/settings`) | every setting by section, each with its default, when it takes effect, and where its value comes from. Changes save as you make them; Reset puts the file's value or the default back. *Chats*: each chat's own settings. *Data and models*: the data folder, its parts' sizes, the models. *This PC*: what is installed (Whisper, the graphics card, the models, Windows' OCR languages), and for anything missing, the commands that fix it |
| **🔐 Secrets** (`/secrets`) | the [secret store](../keys/README.md) and the Telegram login |
| **🏃 Jobs** (`/jobs`) | start, follow, stop and schedule jobs ([jobs](../runs/README.md)) |
| **🩺 Doctor** (`/doctor`) | what is missing in the archive, and what fixes it ([Doctor](../runs/README.md#doctor)) |
| **📥 Import** (`/import`) | import an X data export ([X](../sources/x/README.md)) |
| **🔍 Compare** (`/compare`) | compare a folder on this PC with the archive ([Compare a folder](../extensions/compare/README.md)) |
| **Status** (`/status`) | totals and per-chat numbers: messages, files, pending and failed downloads, links |
| **Errors** (`/errors`) | failed downloads and link captures with their error, and the log's recent warnings; *show all* also lists those that recovered |
| **Setup guide** (`/setup`) | the first start's seven steps; the home page offers it until it is finished |

## Reading a chat

- **Newest at the bottom.** The chat opens at the newest message, and scrolling near either end loads more. The
  address bar follows the message you are reading, so reloading or sharing the link opens the same place.
- **Each message's header** (date, number, ↗ Telegram, edits, source) stays pinned while the message scrolls by.
- **Videos** pause by themselves once scrolled out of view.
- **Pictures** open enlarged on the page. Esc, the ✕ or a click outside closes them, and Ctrl+click opens the file in
  a new tab. Under each picture or video: format, size and length. The text read in a picture shows under it (📝),
  and a transcript under its video or voice message (💬, 🗣).
- **Tabs on a card** switch between the preview as sent, Telegram's preview now, each mirror (FixupX…), translations,
  and the message's versions. The best one is selected first (a playable video beats a picture).
- **Linked Telegram posts** appear inside the card under a blue bar; an X thread shows under its post (🧵).
- **Colours:** amber, a file is still waiting to download; red, a download failed (hover for which). *⚠ N failed*
  under the chat title lists only those messages.
- **Marks:** 🗑 deleted in Telegram, ⏱ a self-destructing message (only a placeholder is kept), *edited*, *N versions*,
  🚫 *post deleted* (the linked post is gone), 🚫 *gone* (a file Telegram no longer has), *↩ reply to #N* with the
  quoted part. A message that is only links, with nothing captured, starts collapsed.
- **History coverage** under the chat title: *✓ Complete history*, or how many gaps there are and how far back it is
  loaded. A dashed amber box marks a gap in the timeline, with the `kept telegram sync` command that fills it.
- **Links:** ↗ Telegram opens a post in Telegram; *Forwarded from …* opens the original in the archive if it is
  there; 📖 opens an archived Instant View; a `#hashtag` filters the chat by it. Spoilers reveal on click.
- **Tags:** each card's last line shows its tags: your own (🏷), its hashtags, and the sidebar filters it matches.
  Click one to filter by it. **+ tag** adds one of your own (it suggests the tags already used); × removes it.

### The date rail

The right edge is the chat's whole history, oldest at the top and *Now* at the bottom, in place of the scrollbar.
Ticks are days, or weeks or months when there are many; amber ones have pending downloads, red ones failures. Hover
to magnify and see a period's counts; click a tick to open that day, or drag along the rail to scroll through time.
The band over the ticks marks the days on screen.

### Filters

A wide window shows a sidebar of filters with counts for the chat: **Content** (video, photo, voice message,
documents…), **Links** (has link, link preview, Instant View, X, YouTube, broken link), **State** (edited, deleted,
download failed or pending, file gone), **Source** (written directly, and each chat or person messages were forwarded
from), **Hashtags** and **My tags**. Click one to show only its messages, and again to show all; the search box then
shows the same filter as a search, ready to refine. *«* folds the sidebar to icons. The box above it narrows the
filters by name.

### Blocks and groups

Messages that belong together show as one card, with a numbered tab per part.

| Frame | Kind | Made by |
| --- | --- | --- |
| solid blue | **your block** | you, by dragging |
| dashed blue | **copies** of one thing | automatically: the same original post, text, link (also across mirrors such as x.com and fixupx.com), file, or a picture that looks the same |
| dashed grey | **sent together** | automatically: neighbouring messages sent at once, such as a batch of forwards |

Each group says in its bar why it exists. Copies stand at the oldest one; later copies show collapsed, with a line
that jumps to the group. A picture that only looks similar reads "similar to #N?" and is not joined: drag one onto the
other if they are the same.

- **Join:** drag the thin handle on a message's right onto another message. It lands before or after it, by the half
  you drop on.
- **Reorder:** drag a tab within its block. **Take one out:** drag its tab off the card, or click ✂ under it.
- **Move a whole block:** drag its ⠿ pill. **Break a group:** ✂ in its bar.
- **Select several:** Shift+click handles for a range, Ctrl+click to add or remove one; then *Join*, *Detach* or
  *Clear*.
- **Collapse:** ▾ in a header folds the message to one line; ▸ opens it. **Hide inside a group:** 🙈; the bar then
  shows how many are hidden.
- **Undo:** after each change a notice offers *Undo* for 8 seconds, and Ctrl+Z undoes the last change at any time. A
  message you split off a group offers *rejoin* and *rejoin group*.

Settings (🧩 *Copies and similar pictures*): Same picture within, Similar picture within, Shape tolerance, Forwards one
by one within.

| Key | Does |
| --- | --- |
| Esc | closes an enlarged picture; clears the selection |
| Ctrl+Z | undoes the last block change |
| Tab, Enter | move between links and rail ticks, and open them |

## Search

Type words, filters, or both, in the box at the top. Everything must match. With words, the search also asks the
search index by meaning, if it is built, and each hit says whether it matched by its words, its meaning, or both
([search by meaning](../steps/README.md#search-by-meaning)).

| Type | Finds |
| --- | --- |
| `cats dog` | messages with both words in their text, caption or link preview, the text in their pictures, or their transcripts; the last word may be a prefix |
| `has:video` `has:photo` `has:voice` `has:audio` `has:document` `has:file` `has:link` `has:preview` `has:iv` | what a message holds (`iv`: an archived Instant View) |
| `type:pdf` | a file's type or extension |
| `site:twitter` `site:youtube` | links to the site, on any of its addresses and mirrors |
| `is:edited` `is:deleted` `is:failed` `is:gone` `is:pending` `is:broken` `is:direct` `is:forwarded` | state |
| `is:mine` `is:editable` | sent by you; sent by you and still editable in Telegram as far as the archive knows (not a forward, not deleted, a kind with text or a caption; Saved Messages, your channels and supergroups where members may pin any time, elsewhere within 2 days) |
| `seen:text` `seen:ocr` `seen:transcript` `seen:captions` | where the words were found: the message itself, text in its pictures, what is said in it, a linked post's captions |
| `from:"someone"` `from:1111111` | forwarded from a chat or person, by name or id |
| `in:"Saved Messages"` | only this chat |
| `source:telegram` `source:x` | only Telegram's chats, or only the X archives' (by the chat's source) |
| `#hashtag` / `tag:name` | Telegram's hashtags / your own tags |
| `after:2026-01-01` `before:2026-02-01` | sent on or after, before a day |
| `after:1M` `after:7d/d` `after:1M/M before:1M/M` `before:1w/w` | relative, as in Grafana (`now-1M`; `now` and the minus may be left out): the last month, the last 7 days from midnight, last month, before this week (s m h d w M y; `m` minutes, `M` months; `/unit` rounds to its start, or for `before:` its end); kept as typed in the address, so a saved link always means the last month |
| `-is:deleted` `-cats` | a minus excludes a filter or a word |

On a chat's page the box starts with `in:"<that chat>"`: words typed after it search that chat; delete it to search
everywhere. Quotes keep spaces in a value (`in:"Saved Messages"`). An unknown `key:value` is searched as words, so a
pasted address such as `https://example.com/page` still works. `kept messages search` runs the same search on the
command line.

## Settings

| Section | Settings |
| --- | --- |
| 🖥 Viewer (advanced) | Listens on (a loopback address only: 127.0.0.1 by default), Port (8765), Opened as (`localhost`: passkeys need a name, not a number). Each applies after a restart |
| 🧩 Copies and similar pictures | above |

The other sections belong to the modules that use them; each module's page lists its own.

## Commands

Everything the pages do has a command. The reading commands answer as text, JSON or a table (`--output`) and page
long answers (`--max-items`, `--starting-token`).

| Command | What it does |
| --- | --- |
| `kept serve [--port N] [--no-browser] [--no-tray]` | the viewer with the scheduler and the tray icon |
| `kept view [--port N] [--no-browser]` | only the viewer |
| `kept status` | the archive's numbers, all and by chat (the Status page) |
| `kept errors list [--all]` | what failed and is retried, the log's recent warnings (the Errors page) |
| `kept chats list` | the archived chats: messages, dates, size |
| `kept chats settings [--chat ID]` / `kept chats set CHAT NAME VALUE` | a chat's own settings |
| `kept messages search QUERY [--chat ID] [--sort ...]` | search every archived chat, as the Search page |
| `kept messages get CHAT MESSAGE [--around N]` | one message in full: text, link preview, text in its pictures, transcripts, tags, versions, files |
| `kept messages list CHAT [--from DATE] [--to DATE]` | a chat's messages, newest first |
| `kept messages timeline [--from DATE] [--to DATE]` | every chat by date, as the Timeline |
| `kept messages join` / `detach` / `break` / `rejoin [--group]` / `collapse` / `expand` / `hide` / `unhide` / `undo` | what a chat page's drag, scissors and buttons do |
| `kept files list CHAT MESSAGE` / `kept files get CHAT MESSAGE SAVE [--index N]` | a message's files; save one |
| `kept tags list CHAT` / `add CHAT MESSAGE TAG` / `remove CHAT MESSAGE TAG` | your own tags |
| `kept settings list [--section S]` / `get NAME` / `set NAME VALUE` / `reset NAME` | the settings, checked as the page checks them |
| `kept setup show` / `level light\|recommended\|best` / `offer people [--off]` / `done` | the setup guide's state, its level for photos and videos, finding people (off until asked), finishing it |

## What it sends outside this PC

Nothing. The viewer listens on this PC only (a loopback address; it has no login, so it refuses any other address)
and loads nothing from the internet: its scripts (Lit, Web Awesome) are part of kept, and pictures and videos come
from the archive.
