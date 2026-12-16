# tg-sync

*An unofficial tool, not affiliated with Telegram: it uses the Telegram API through TDLib.*

Archive your Telegram chats on your own Windows PC, **link previews included**: the preview card as Telegram showed
it, its photo or video, the Instant View version of the page, and preview "mirrors" such as FixupX for x.com. Every
edit is kept as a version, deletions are noticed and marked, and a local web viewer lets you search and read it all.

It reads your account through **TDLib**, Telegram's own client library, from Python with the standard library only.
Your Telegram session is locked under **Windows Hello**: each run asks for your fingerprint.

## What it keeps

- **Messages and every version of them.** An edit adds a version; nothing is overwritten. A preview Telegram fills
  in later is a version too ("filled in by Telegram").
- **Media:** photos (largest size), videos, GIFs, voice, documents, stickers, chat and people avatars. Small files
  go inside the SQLite archive, large ones and all videos into `output/media/`, named by their SHA-256 (stored once).
- **Links, through Telegram** (the sites see nothing, except FxEmbed below): the Instant View page, a preview built later for links
  that had none, Telegram's current preview when it changed (a photo that became a video), and mirror previews
  defined in settings (FixupX for x.com by default). A link to a Telegram post (`t.me/<channel>/<id>`) loads the
  post itself, with its media. Links are asked about without share trackers (`?s=…&t=…`, `?igsh=…`, `utm_…`);
  Telegram's own preview is asked for the link as shared too, since its old cached preview may be all that is left
  of a deleted post. Links Telegram has nothing for are marked unavailable. x.com posts also get a 🇷🇺 Russian
  tab, translated by FxEmbed (settings `[[links.translations]]`). Links in photo and video captions, and links
  whose preview the sender turned off, are asked about once too (`hidden_previews`).
- **X threads:** for each x.com post, FxEmbed's API (api.fxtwitter.com) is asked once whether the author continued
  it in replies; the thread shows under the post (🧵), each part with its media through Telegram. The one direct
  request to an outside site: FxEmbed learns which posts are archived. Paced by `web_min_delay_seconds`, and a
  busy answer ends the calls for the run; off with `x_threads = false`.
- **What is said in videos** (`[transcripts] sources`, tried in order): `"x"` reads X's own captions of a
  linked post's video from X's video server, once per post and only for posts with a video (X learns which
  videos are archived); `"whisper"` hears every other stored video on this PC (whisper.cpp's command-line
  tool and a 574 MB model; on the GPU through Vulkan, about 13x real time in batches, else on the CPU at about
  1.25x). Voice messages Telegram will not transcribe (no Premium) go to Whisper too. Shown under the message
  (💬, 🗣), searchable.
- **Text in pictures:** each stored picture is read once by the engine in `[ocr]` (Windows' own OCR to start:
  offline). Windows needs its OCR component for each language; the settings page (This PC) shows the commands
  that install a missing one, the same in every Windows display language. For Russian and English, in a terminal
  opened as administrator: `dism /Online /Add-Capability /CapabilityName:Language.OCR~~~ru-RU~0.0.1.0` and the
  same with `en-US` (DISM: `Add-WindowsCapability` failed here with "source files not found"). The text is searchable and shows under the picture, folded (📝).
- **Stories** shared into a chat are loaded with their picture or video; one Telegram no longer has is marked
  🚫 *story gone*. **Voice and round-video messages** get Telegram's transcript (Telegram Premium), shown under the
  player and searchable. Both are asked once per message (`stories`, `transcripts` in `[links]`). A post FixupX has nothing for is
  deleted (or its account went private): it is marked, and never asked about again.
- **Views, forwards, replies, reactions and pins**, as snapshots at each sync; for forwards, the original's numbers.
- **Names** of the people and channels messages are forwarded from (without contacts' phone numbers).
- **Deletions:** a message Telegram no longer has stays in the archive, marked "Deleted in Telegram, not by this
  archive", with the date it was noticed. Forwarded originals are checked too.

## Requirements

- Windows 11 with **Windows Hello** set up (fingerprint, face or PIN) and a TPM.
- **Python 3.12** (python.org build) for the scripts and the tests; the app carries its own Python.
- **Visual Studio 2022** with the C++ workload (MSVC, CMake, Ninja) and a **Windows SDK** (10.0.22621 or later).
- Telegram API keys (`api_id`, `api_hash`): see [Telegram API keys](#telegram-api-keys) below.

No Python packages are needed. Third-party code (TDLib, OpenSSL, zlib, gperf and the build tools vcpkg fetches) is
pinned and analysed in [.claude/ALLOWLIST.md](.claude/ALLOWLIST.md).

## Build

```
scripts\build.cmd --install   # from a fresh clone: fetches, builds what is not built, the app, installs it
```

[BUILD.md](BUILD.md) has the rest: the native C and C++ dependencies and their pinned versions, how to fetch the
sources once, what a rebuild caches and what it downloads (nothing it already has), the parts one by one, and
versions and releases.

## Telegram API keys

Every program that talks to Telegram as a user account (not a bot) identifies itself with two values:

- **`api_id`**: a number, such as `1234567`;
- **`api_hash`**: 32 hexadecimal characters.

They name the *application*, not you. Telegram issues them once per developer account, and tg-sync needs your own
pair: it is not shipped with one.

### How to get them

1. Open https://my.telegram.org and sign in with your phone number (Telegram sends the code to your Telegram app,
   not by SMS).
2. Choose **API development tools**.
3. Fill in the form once: an app title (say "My archive"), a short name (5-32 letters or digits), any URL or none,
   platform **Desktop**, a sentence of description. Submit.
4. The page shows **App api_id** and **App api_hash**. Copy them into the window `kept telegram login` opens.

The form can be filled once per account; afterwards the same page shows the same pair again.

### How they differ from logging in

| | API keys (`api_id`, `api_hash`) | Your login (the session) |
| --- | --- | --- |
| What it is | the application's name tag | proof that *you* are signed in |
| Where it comes from | my.telegram.org, once | phone number, login code, two-step password |
| What it lets someone do alone | nothing with your account: they still need your phone and code | **everything**: read and send messages as you, without any code |
| Where Kept keeps it | the secret store (`backup\secrets\vault.json`), sealed | `backup\telegram\`, TDLib's database, encrypted with a key kept in the secret store |
| To revoke it | delete the app on my.telegram.org | Telegram > Settings > Devices > end this program's session (listed under your app's title) |

So the session is the real secret; the API keys are not a password.

### Keep them private anyway

**Never publish your API keys**: not in a repository, an issue, a screenshot, a log or a chat. They are not a login,
but they are yours: Telegram's terms make you responsible for what is done with them, someone misusing a leaked pair
(floods, spam) can get it banned, and every program you use it in then stops working. tg-sync never writes them to a
file or a log; they live only in the secret store ([Security model](#security-model)). If they leak, create a new
app on my.telegram.org and run `kept telegram keys` to replace them.

## First run

1. Start **Kept** (the Start menu, or `Kept.exe`): the viewer opens in your browser.
2. **🔐 Secrets:** create the secret store (Windows Hello with a recovery key, or a passphrase; save the key shown).
3. **Telegram**, on the same page: your API keys ([how to get them](#telegram-api-keys)), then **Log in**: your phone
   number, the code Telegram sends, your two-step password if you have one, each typed on the page.
4. **⚙ Settings → Data and models:** download the models the settings mark as needed.
5. **▶ Jobs:** sync your chats, or schedule it.

In a terminal, `kept telegram login` does step 3 the same way (it asks for the API keys and each login step there).

## Commands

`kept GROUP ACTION [options]`, shaped like the AWS CLI: `kept help`, `kept GROUP help` and `kept GROUP ACTION help`
say what each takes. Exit codes: 0 done, 1 failed or refused, 2 a wrong command line. Add `--test` to any command to
use Telegram's test servers instead of your account.

| Command | What it does |
| --- | --- |
| `telegram login [--reset]` | Log in (a window asks for the API keys, then the phone, the code, the two-step password). `--reset` forgets the login and the stored keys first (after a lost Hello key); the archive stays |
| `telegram logout` | Forget the login on this PC; the API keys and the archive stay |
| `telegram keys` / `whoami` / `proxy-secret` | Replace the stored API keys / print the account's name / store the proxy's password or MTProto secret |
| `telegram chats [TEXT] [--refresh]` | Your chats in Telegram with id, kind and folders. Cached locally; `--refresh` asks Telegram again |
| `telegram sync --chat <chat> [--chat ...]` / `--loaded` | Archive chats, one after another. `<chat>` is `saved`, an id, `@username` or part of a title; `--loaded`: every chat already in the archive |
| `telegram capture-links --chat <chat> [...]` / `--loaded` | Capture the links of messages already archived (previews, Instant View, mirrors, linked posts) without reading the history again; `--no-media` skips the downloads |
| `telegram verify-files [--deep] [--repair]` | Check stored files against the sizes Telegram declared and their roles (`--deep` re-hashes every file); `--repair` queues the suspicious ones for a fresh, checked download |
| `chats list` | The archived chats: messages, dates, size, whether shared with AI |
| `chats settings [--chat ID]` / `set CHAT NAME VALUE` / `share CHAT` / `unshare CHAT` | A chat's own settings (in all chats, sync mode, files, text in pictures, transcripts); sharing it with AI assistants |
| `messages search TEXT [--chat ID]` | Search every archived chat by words and by meaning, with the viewer's filters (`#tag`, `has:video`, `after:2026-01-01`...) |
| `messages get CHAT ID [--around N]` | One message in full: text, link preview, text in its pictures, transcripts, tags, versions, files; `--around` adds the messages near it |
| `messages list CHAT [--from DATE] [--to DATE]` | A chat's messages, newest first |
| `messages timeline [--from DATE] [--to DATE]` | Every archived chat by date, as the Timeline page |
| `messages join` / `detach` / `undo` / `break` / `rejoin [--group]` / `collapse` / `expand` / `hide` / `unhide` | How messages group on a chat's page: what its drag, scissors and buttons do (`CHAT IDS`, ids split by commas) |
| `files list CHAT ID` / `files get CHAT ID [--index N] --save PATH` | A message's files; save one (any picture, video or document) |
| `tags list CHAT` / `tags add CHAT ID TAG` / `tags remove CHAT ID TAG` | Your own tags |
| `steps run` / `ocr` / `transcribe` `[--chat ID ...]` | The offline steps (text in pictures, transcripts, the search index); a sync runs them on what it downloads |
| `jobs list` / `stop RUN...` / `log RUN [LINES]` | What runs, what is queued, which steps hold or wait for a graphics card; stop runs (within seconds; what they kept stays); the end of a run's log |
| `doctor check` / `doctor fix [--telegram]` | Count what is missing, by kind and by chat; `fix` makes the quick things and queues the offline steps, `--telegram` also syncs and link captures of the chats concerned |
| `models list` / `download NAME` / `check` / `test NAME` | The models (Whisper, embeddings, vision); `test`: an engine's Test, as on the settings page (a vision model reads three of your pictures) |
| `settings list [--section S]` / `get NAME` / `set NAME VALUE` / `reset NAME` | The settings, as the settings page keeps them (checked the same way) |
| `health` | This PC's checks: the GPU, Whisper, Windows OCR, the models, Telegram's connection |
| `jobs start NAME [options]` / `cancel N` / `schedules` / `schedule` / `unschedule` / `enable` / `disable` | Start or queue a job, take one out of the queue; jobs every N minutes |
| `status` / `errors list [--all]` | What is pending, failed, syncing, per chat / what failed and is retried, the log's warnings |
| `data show` / `move PATH` / `cancel-move` | Where the data is and each part's size; move it to another folder at the next start |
| `setup show` / `level NAME` / `done` | The setup guide: its state, what to do with photos and videos (light, recommended, best), finishing it |
| `secrets status` / `unlock` / `lock` / `create [--hello]` / `add-unlock` / `remove-unlock ID` | The secret store: open or locked, its ways in, the secrets' names (never a value); passphrases and the recovery key typed hidden, twice |
| `links list CHAT ID` / `expand URL` / `mirrors` / `test MIRROR [--url URL]` | A message's links (clean, their mirrors, what was captured), what a link becomes, the known mirrors, a mirror's Test through Telegram |
| `media stats` / `rebalance` / `move-out` / `move-in` | Where media is kept: inside SQLite or as files |
| `serve` / `view` | The viewer with the scheduler and tray icon / the viewer alone, at http://127.0.0.1:8765/ |
| `mcp` | The MCP server for AI assistants (only the chats shared with AI) |
| `version` / `upgrade [--check]` | This build / bring the data to its formats |

Everything the pages do has a command (`.claude/specs/20-technical/80-COMMAND-LINE.md`). The commands that answer
(`chats`, `messages`, `files`, `tags`, `settings`, `links`, `health`) read every archived chat, for you and for agents: answers
on stdout, refusals on stderr; `--output text|json|table|off` (or `KEPT_OUTPUT=json` once), `--max-items N` with
`--starting-token` from the answer's `next_token`, every option as one JSON object with `--cli-input-json` (or
`file://PATH`; `--generate-cli-skeleton` prints one to fill in).

`telegram sync` options:
- `--from YYYY-MM-DD`, `--to YYYY-MM-DD`: local days, both ends included, each optional.
- `--skip N`, `--limit N`: count messages newest first within the dates, like SQL `OFFSET`/`LIMIT`.
- `--no-media`, `--no-links`: skip downloads, or link captures.
- `--full`: read every message again. Without it a sync is incremental: the new messages, the last 7 days again (for
  edits and deletions; `[sync] reread_days`), and any part of the history an earlier run did not reach.

Each chat also has its own settings (⚙ in its header, or Settings, Chats): in "all chats" (`--loaded`) or not,
incremental or full, which files (all, up to a size, none), text in pictures, transcripts, shared with AI assistants.

A sync is safe to interrupt (Ctrl+C) and re-run: it continues where it stopped and saves nothing twice.

## The viewer

`kept view [--port 8765] [--no-browser]` opens the archive in your browser. It needs no fingerprint and
no network, and only this PC can reach it. Changes you make in it (blocks, collapsing, hiding) are stored in the
archive's overlay tables: Telegram is never touched.

### Pages

| Page | What it shows |
| --- | --- |
| **Home** (`/`) | every archived chat with its photo, counts, date span and state (syncing, pending, failed, *✓ all messages*: the history has no gaps, files may still be downloading; hover any part for what it means), refreshed live; click *N failed* to open that chat's failed messages; the archive's status line on top |
| **All chats** (`/chats`) | every chat the archive knows (your chat list and forward sources), archived or not, filterable by name, type, list or folder; not archived ones show the `kept telegram sync` command to start them |
| **Chat** (`/chat/<id>`) | the timeline, described below |
| **Search** (`/search?q=…`) | results across all chats; see [Search](#search) |
| **Message** (`/message/<chat>/<id>`) | every captured version of one message (click a card's date) |
| **Instant View** (`/iv/<id>`) | an article saved from Telegram's Instant View, readable offline |
| **Timeline** (`/all`) | every archived message from every chat by date, each card naming its chat (a link to the message there); each chat keeps its own groups (blocks, copies, replies), never mixed across chats; a message forwarded from a post archived in another chat starts collapsed, with *↪ original in …*; so does a group (album, batch, block) made only of such forwards when their originals are one group there too, not one put together from separate posts; read-only (join and cut in the chat itself) |
| **All your chats** (`/chats`) | every chat of the account; one Telegram deletes messages in after a while (an auto-delete timer) is marked ⏱ and never synced (Telegram's API terms) |
| **Settings** (`/settings`, ⚙ in the header) | every setting, by section, each with its default, when it takes effect, and where its value comes from; changes save as you make them and are kept in the archive (`settings.toml` is optional and never written); Reset puts the file's value or the default back; a panel shows what is installed (Whisper builds, the GPU, the model, Windows' OCR languages) and, for anything missing, the commands that fix it, with a Copy button |
| **Status** (`/status`) | totals and per-chat numbers: messages, media, pending and failed downloads, links |
| **Errors** (`/errors`) | failed downloads and link captures, with the error; *show all* also lists those that recovered |

While a sync runs, the status line, the status page, the rail's colours and the cards' tints refresh by themselves. The
chat's row on the home page and its page show a progress bar of what is running: reading messages, checking links,
downloading files (by size, with the file being downloaded), reading text in pictures, transcribing; `kept steps ocr` and
`kept steps transcribe` over all chats show theirs under the status line. Each run writes its state to
`output/live/<process id>.json` every 2 seconds and removes it when done; one left by a process that
stopped is ignored.

### Reading a chat

- **Top-down, newest at the bottom.** The chat opens at the newest message; scrolling near either end loads more.
  The address bar follows the message you are reading, so reloading or sharing the link opens the same place.
- **The header of each message** (date, `#number`, ↗ Telegram, edits, source) stays pinned under the chat title while
  the message scrolls by. Click the header band to go back to the message's top.
- **Videos** pause by themselves once scrolled out of view (not in fullscreen).
- **Card colours:** amber, a file is still waiting to download; red, a download failed (hover for which). The
  chat's status line under its title shows *⚠ N failed*: click it to list only those messages. A failed file is
  retried on every sync; a file Telegram no longer has in its message is *gone* (🚫, for good), not failed.
  When Telegram rebuilt the link preview with a new copy of the file, the sync keeps the message's new version
  (the version tabs show both; "link preview rebuilt by Telegram") and downloads the new copy.
- **Secrets:** the 🔐 Secrets page keeps the passwords, keys and cookies of the accounts tg-sync uses (a proxy, Google
  cookies for yt-dlp, mailboxes, API keys), sealed in `secrets/vault.json` under a key that unlocks with Windows Hello
  or a passphrase and is never stored. Values are never shown again once saved; the store locks itself after 15 idle
  minutes. While `serve` runs, a small key agent (its child; it stops with it) holds the open store, so one unlock
  serves the viewer, scheduled jobs and commands in other terminals; when it is locked, a command unlocks on its own.
- **Scheduling:** `kept serve` is the viewer plus a scheduler: give a job an interval on the Jobs page and
  press Schedule, and it runs by itself while `serve` runs (a run missed while the PC was off runs at the next start).
  On Windows, `serve` shows an icon in the notification area: click it to open the viewer; right-click it to lock the
  secret store or stop `serve` (`--no-tray` leaves it out).
- **Jobs:** the ▶ Jobs page starts any job the command line has (sync, capture links, offline steps, OCR,
  transcribe, verify, rebalance media, refresh the chat list) with a form, shows its live progress, and stops it like
  Ctrl+C. Every run, from the page or the command line, is listed with how it ended and its log.
- **Setup guide:** the first start opens `/setup`: seven steps in plain words (what Kept is, where the archive
  lives, a lock for the Telegram login, connecting Telegram, what to do with photos and videos, the checks, a first
  chat). The home page offers it until it is finished; the settings page links to it.
- **Doctor:** the 🩺 Doctor page shows what is missing in the archive, by kind and by chat, and what fixes it:
  Check (changes nothing), Fix (makes the quick things, queues the Offline steps) and Fix with Telegram (also queues a
  sync of the chats missing files or history, and a link capture).
- **Search by meaning:** a search with words also asks the search index for matches by meaning (made after each sync,
  with or without downloads, and by `kept steps run`: messages, text in pictures and videos, transcripts), and merges the two lists; each hit says whether
  it matched by its words, by meaning, or both. Filters (`in:`, `after:`, `#tag`...) apply to both. Without the index
  or the model, the search says so and uses words alone. MCP's search merges the same way.
- **Upgrades:** a new version backs up the archive to `output/backups/` (the last three copies) before changing its
  schema, and an older version refuses an archive a newer one upgraded, without touching it.
- **Files:** `output/archive.sqlite` holds what cannot be made again (messages as sent, your changes, settings) and is
  the one to back up; `output/media.sqlite` and `output/media/` hold the downloaded files; `output/derived.sqlite`
  holds what is computed (search indexes, text read in pictures, transcripts, vectors) and can be made again.
- **AI assistants (MCP):** `kept mcp` is an MCP server for Claude Code and Claude Desktop (the settings
  page, "This PC", shows the line to add it to each). It is **off until you turn it on** (settings page, *AI
  assistants*), and sees only the chats you share with the 🤖 switch in a chat's header: what the assistant reads
  goes to its provider. It searches and reads (text in pictures and transcripts included), and, if allowed, adds your
  own tags and joins or splits blocks; pictures only with their own switch. Every call is logged.
- **Proxy:** the settings page's *Proxy* section sends Telegram through a SOCKS5, HTTP or MTProto proxy (set
  before login), and other sites through Windows' proxy setting (default), none, or a given HTTP proxy. A proxy
  password or MTProto secret goes to the secret store: `kept telegram proxy-secret`. "This PC" checks that Telegram
  answers through it.
- **Reading pictures with a vision model:** Settings → *Text in pictures* → *Engines, in order*: Qwen3.5-4B
  (better, about 5 s a picture on a 4 GB GPU), Qwen3.5-0.8B (about 1 s) or Windows OCR (instant, weaker). The first one
  switched on that can run reads the pictures; a vision model also writes a one-sentence description, which search by
  meaning finds. **Test** beside an engine reads three of your pictures with it, right there. The two questions a
  vision model is asked (for the text, for the description) are shown in full in that section, editable, with Reset;
  a new wording reads the pictures again.
- **Text in videos:** the OCR step also reads videos: by default their first frame, or one every N seconds up to X
  frames (settings page, *Text in pictures*); only texts that differ are kept, shown under the video and searchable.
- **Tags:** each card's last line shows its tags on the right: your own (🏷), its #hashtags and the sidebar
  filters it matches; click one to filter the chat by it. **+ tag** adds a tag of your own (the field suggests the
  tags already used, or type a new one); × removes it. Your tags have their own section, *My tags*, in the sidebar,
  and search finds them with `tag:<name>`.
- **Marks:** 🗑 deleted in Telegram, 📦 removed by the archive's cleanup, ⏱ a self-destructing message (only a
  placeholder is kept), "edited", "N versions" (opens the versions page), 🚫 *post deleted*: the linked post is
  gone (hover for which and when it was checked), *↩ reply to #N* (with the quoted part above the text). A message that is only such links, with no preview of its own
  and nothing captured, starts collapsed; ▸ opens it.
- **Pictures** open enlarged on the page: Esc, the ✕ (visible on hover) or a click outside closes them;
  Ctrl+click or middle-click opens the file in a new tab. Under each picture or video: format, size and length.
- **Tabs on a card** switch between the preview as sent, Telegram's preview now, each mirror (FixupX…), and the
  message's versions v1…vN. The best one is selected first (a playable video beats a picture).
- **Linked Telegram posts** appear inside the card under a blue bar: the channel, the date and the post's content.
- **Links:** "↗ Telegram" opens a channel post in Telegram; "Forwarded from …" opens the original in the archive if it
  is there, or in Telegram; 📖 opens an archived Instant View; `#hashtags` filter the chat by that hashtag.
- **Spoilers** reveal on click.
- **History coverage** under the chat title: "✓ Complete history", or how many gaps, how far back it is loaded, and
  messages from before tracking. A dashed amber box marks a gap in the timeline, with the `kept telegram sync` command that fills it
  (click the command to select it).

### The date rail

The right edge is the chat's whole history, oldest at the top, "Now" at the bottom. It replaces the browser's
scrollbar on chat pages.

- **Ticks** are days, or weeks or months when there are many; amber ticks have pending downloads, red ones failures.
- **Hover** magnifies the ticks near the pointer; a tooltip shows the period and its failed, pending and message
  counts.
- **Click** a tick to open that day; **drag** along the rail to scroll through time, the page following live (days not
  loaded yet appear at once as a short page).
- **The band** over the ticks marks the days on screen; the highlighted tick is the one you are reading.

### Filters (left sidebar)

Wide windows show a sidebar of tags with counts for the chat: **Content** (video, photo, voice message), **Links** (has link, link
preview, Instant View, Twitter/X, YouTube, broken link), **State** (edited, deleted, download failed or pending, file gone),
**Source** (written directly, and every chat or person messages were forwarded from) and **Hashtags**. *«*
at its top collapses it to icons (names and counts in their tooltips); *»* opens it again; the browser remembers. The
filter box beside it narrows the tags to those whose name holds the typed text (Enter opens the first, Esc clears).

- Click a tag to show only its messages (the rail and scrolling follow); click it again, or *clear*, to show all.
  One tag at a time.
- The search box then shows the same filter as a search, ready to refine.

### Search

Type words, filters, or both, in the box at the top. Everything must match.

| Type | Finds |
| --- | --- |
| `cats dog` | messages with both words in text, caption or link preview; the last word may be a prefix |
| `has:video` `has:photo` `has:voice` `has:link` `has:preview` `has:iv` | what a message holds (`iv`: an archived Instant View) |
| `site:twitter` `site:youtube` | links to the site, on any of its hosts and mirrors |
| `is:edited` `is:deleted` `is:failed` `is:gone` `is:pending` `is:broken` `is:direct` `is:forwarded` | state |
| `from:"News"` `from:-1001234` | forwarded from a chat or person, by name or id |
| `in:"Saved Messages"` | only this chat |
| `#hashtag` | messages Telegram marked with it |
| `after:2026-01-01` `before:2026-02-01` | sent on or after, before a day |
| `-is:deleted` `-cats` | a minus excludes a filter or a word |

Without words, the newest 200 matches are listed.

### Blocks and groups

Messages that belong together show as one card with a numbered tab per part on its right.

| Frame | Kind | Made by |
| --- | --- | --- |
| solid blue | **your block** | you, by dragging |
| dashed blue | **duplicates**: copies of one thing | automatically: the same original post, text, link (also across mirrors such as x.com and fixupx.com), file, or a picture that looks the same |
| dashed grey | **sent together** | automatically: consecutive messages of the same second and sender, such as a batch forwarded at once (from any sources) |

Every group says why it exists in its bar ("joined by you", "copies: same link", "sent together at 11:20:51"), and
hovering a part's tab says why that part is there. A duplicate group stands at its oldest copy; later copies show
collapsed, and where they used to be a line "↪ … a copy, shown with the first one" jumps to the group. A message
moved into one of your blocks leaves a similar line at its old place. Inside any group, a repeat reads "copy of #N:
why"; a picture that only looks similar reads "similar to #N?" (not joined: drag one onto the other if they are).

What you can do:

- **Join:** every message has a thin handle on its right (it grows on hover). Drag it onto another message: it lands
  before or after it, by the half you drop on. Dragging near the top or bottom edge scrolls.
- **Reorder:** drag a tab within its block.
- **Take one out:** drag its tab off the card, or click the ✂ under its tab.
- **Move a whole block:** drag its ⠿ pill onto another message or block. Click the pill to go to the block's top.
- **Break a group:** the ✂ in the bar splits it into single messages.
- **Select several:** Shift+click handles for a range, Ctrl+click to add or remove one; a notice "N messages
  selected" offers *Join*, *Detach* and *Clear*, and dragging any selected handle carries them all. Esc clears.
- **Collapse:** ▾ in a message's header folds it to one line, ▸ opens it; remembered. Clicking a folded line opens it
  just for a look.
- **Hide inside a group:** 🙈 in the header hides the part; the bar then shows "N hidden" to show them again
  (👁 unhides).
- **Undo a split:** a message you took out of a group shows "⛓️‍💥 separated by you" with *rejoin* (this message) and
  *rejoin group* (everything split off with it).
- **Undo anything:** after each change a notice offers *Undo* for 8 seconds; Ctrl+Z undoes the last change any time,
  and repeats further back. Every change is kept in a log.

A block's bar also shows the hashtags of all its parts; filtering by one of them shows the whole block.

### Keyboard

| Key | Does |
| --- | --- |
| Esc | closes an enlarged picture; clears the selection |
| Ctrl+Z | undoes the last block change |
| Tab, Enter | move between links and rail ticks, and open them |
| Wheel, arrows, Page Up/Down, Home/End | scroll |

## Settings

Copy [settings.example.toml](settings.example.toml) to `settings.toml` (git-ignored). It covers:
- **throttling:** 1 request per second to Telegram by default, a 1 MB/s download cap, waits Telegram asks for (with a
  ceiling), a per-site delay for web requests;
- **media:** the size and file types kept inside SQLite (videos always go to files);
- **mirrors:** `[[links.mirrors]]` rules, a URL pattern and the mirror to ask Telegram about;
- **logging:** levels for the log file and the terminal.

## Where things are

| Path | What | Git |
| --- | --- | --- |
All in the data folder (`%LOCALAPPDATA%\Kept` for the app, `dev-data\` in the repo; `[data] folder` in the
program's settings.toml names another), never in the repository:

| Path | What |
| --- | --- |
| `backup\archive.sqlite`, `backup\media.sqlite`, `backup\media\` | The archive: messages, versions, captures, people, your corrections; media by SHA-256 |
| `backup\telegram\` | TDLib's database, encrypted: your Telegram session |
| `backup\secrets\vault.json` | The secret store: API keys, TDLib's database key, proxy and other secrets, sealed |
| `rebuildable\` | Search index, caches, logs (`logs\kept.log`, `logs\tdlib.log`): made again on their own |
| `downloadable\models\` | The models |

Add `--test` and the archive and session go to `test\backup\` instead.

## Security model

- **The Telegram session is the secret.** TDLib encrypts its database with a random key sealed in the secret
  store, with the API keys. The store opens with Windows Hello, a passkey or a passphrase (and its recovery key);
  its master key is never written down. No secret is in a file in plain text or in a log.

> **Warning: the login folder is your Telegram account.** `backup\telegram\` in the data folder (TDLib's database)
> holds the key that keeps Kept signed in. With a copy of it and of the secret store, plus any way into the store,
> anyone is signed in as you, with no login code. Kept never copies it. A backup of `backup\` therefore contains
> your account: keep backups as private as the PC, and if one is ever lost, end Kept's session in Telegram >
> Settings > Devices. Losing the folder itself costs nothing archived: log in again with `kept telegram login`.
- **Losing every way into the store** means logging in again with `kept telegram login --reset`; the archive is untouched.
- **The archive is not encrypted** by design: keep the data folder where only you can read it (Windows' folder
  encryption or BitLocker work, see the TODO list).
- **Nothing leaves the machine** except requests to Telegram. The viewer listens on 127.0.0.1 only and loads nothing
  from the internet.

## Development

```
python -m unittest discover -s tests     # from the repository root; no Telegram needed
```

- Code: [src/kept/](src/kept/), with [native/hello_key/](native/hello_key/) for Windows Hello.
- Specs, decisions and plan: [.claude/specs/](.claude/specs/CONTENTS.md).
- Postponed decisions: [.claude/specs/10-product/30-TODO.md](.claude/specs/10-product/30-TODO.md).

**Not yet built:** marking messages with 👀 for review and the `archive` mode's cleanup, grouping duplicates,
syncing all chats on a schedule, site icons and page snapshots, summaries and vector search, and a build
action that publishes ready-made binaries.

## License

tg-sync is licensed under the [Apache License 2.0](LICENSE). It builds on TDLib (Boost Software License 1.0),
OpenSSL (Apache License 2.0) and zlib (zlib License); binaries that include them must ship their license texts.
