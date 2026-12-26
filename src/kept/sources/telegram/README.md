# Telegram

The Telegram module is kept's main source. It logs in to your Telegram account through TDLib (Telegram's own client
library), lists your chats, and archives the ones you choose: their messages with every edit, their files, and what
their links showed. Everything it asks for goes to Telegram and nowhere else.

[Back to the main README](../../../../README.md)

## Logging in

You need your own Telegram API keys first: the [main README](../../../../README.md#telegram-api-keys) says how to get
them.

- **In the viewer:** the setup guide's *Connect Telegram* step, or the 🔐 Secrets page. Enter the API keys, then
  **Log in**, and type your phone number, the code Telegram sends, and your two-step password if you have one.
- **In a terminal:** `kept telegram login`. A small window asks for the API keys, and the terminal asks for each login
  step.

The secret store must exist and be open first ([secret store](../../keys/README.md)). The login lives in the data
folder's `backup\telegram\`, encrypted with a key kept in the secret store. In Telegram it shows under Settings >
Devices with your app's title.

`kept telegram logout` forgets the login on this PC: it deletes TDLib's database and its key in the secret store,
and keeps the API keys and the archive. `kept telegram login --reset` does the same, then logs in again.

`--test` on any command uses Telegram's test servers instead of your account, with a separate archive in the data
folder's `test\`.

## Choosing and syncing chats

`kept telegram chats` lists the chats of your account (id, kind, lists and folders, title) from a local copy.
`--refresh` asks Telegram again. In the viewer, *All your chats* (`/chats`) shows the same list, with what is archived
already.

A **sync** archives chats one after another:

```
kept telegram sync --chat saved                    # Saved Messages
kept telegram sync --chat @someone --chat 1111111  # by @username, by id, or by part of a title
kept telegram sync --loaded                        # every chat already in "all chats"
```

- **Incremental by default:** the new messages, then the last 7 days again for edits and deletions
  (Settings > *Sync* > *Read again*), and any stretch of history an earlier run did not reach. `--full` reads every
  message again.
- `--from YYYY-MM-DD` and `--to YYYY-MM-DD` limit it to local days, both included. `--skip N` and `--limit N` count
  messages newest first within those days.
- `--no-media` skips the downloads, and `--no-links` skips the link captures.
- After the messages, the sync runs the offline steps on what it downloaded: text in pictures, transcripts, the search
  index ([steps](../../steps/README.md)).
- **Safe to interrupt** (Ctrl+C, or Stop on the Jobs page) and run again. It continues where it stopped and saves
  nothing twice.

The 🏃 Jobs page starts the same sync with a form, and can repeat it on a schedule. While kept runs, it also mends the
archive in the background: it syncs chats with files or history still missing, and checks each chat every few hours
([jobs and background](../../runs/README.md)).

### Each chat's own settings

Each archived chat has its own settings: ⚙ in the chat's header, Settings > *Chats*, or `kept chats settings` and
`kept chats set CHAT NAME VALUE`.

| Setting | Values |
| --- | --- |
| In "all chats" (`in_all`) | on, off: whether `--loaded`, the background run and the Doctor include it |
| Sync mode (`sync_mode`) | incremental, full |
| Files (`files`, `files_max_mb`) | all, up to a size, none |
| Text in pictures (`ocr`) | on, off |
| Transcripts (`transcripts`) | on, off |

## What a sync keeps

- **Messages and their versions.** Each change Telegram reports adds a version. A preview Telegram fills in later is
  a version too. When Telegram rebuilds a link preview with a new copy of its file, the new copy is downloaded and
  both versions stay.
- **Files:** photos (the largest size), videos, GIFs, voice and round-video messages, documents, stickers, chat and
  people avatars. A file is stored once, by its SHA-256, however many messages hold it. A failed download is retried
  on the next sync. A file Telegram no longer has is marked *gone*.
- **Views, forwards, replies, reactions and pins**, as seen at each sync. For a forward, the original's numbers too.
- **Names** of the people and channels messages were forwarded from (never contacts' phone numbers).
- **Deletions:** a message Telegram no longer has stays in the archive, marked "Deleted in Telegram, not by this
  archive", with the date it was noticed. Forwarded originals are checked too.
- **Stories** shared into a chat, with their picture or video. A story Telegram no longer has is marked *story gone*.
- **Voice transcripts** from Telegram itself (Telegram Premium, or its few free tries a week), once per message.
  Whisper on your PC hears the ones Telegram refuses ([transcripts](../../steps/README.md#transcripts)).

What is **not** kept:

- Chats with an **auto-delete timer**: their messages are meant to disappear, and Telegram's API terms forbid keeping
  them, so such a chat is marked ⏱ and never synced.
- Messages Telegram marks as **protected** (content protection) are skipped and counted. A **self-destructing**
  message leaves only a placeholder.

## Links

For each link in a message, Telegram is asked (once per link) for more than the message showed. The sites themselves
are not contacted by your PC: Telegram's servers fetch them.

- **Instant View:** when a preview has an Instant View, the article is saved whole (text, pictures, videos) and opens
  offline at `/iv/<number>`. Links to article sites (Settings > *Links* > *Articles kept whole*, telegra.ph by default)
  get it even in a caption or with the preview turned off. `kept telegram article-again --capture N` asks for an
  archived article again: an edited article is kept as a new version beside the old one.
- **A preview that was never loaded:** a link without a preview gets one built later. With *Previews Telegram does
  not show* (on by default), links in photo and video captions, and links whose preview the sender turned off, are
  asked about too.
- **Mirrors:** for a link that matches a mirror rule, Telegram is also asked for the preview of the mirror's address,
  and it becomes a tab on the card. The default rules:

  | Mirror | For | What it gives |
  | --- | --- | --- |
  | FixupX | x.com and other X front-ends | the post's video or pictures and its text; Telegram's current preview of the original is asked too |
  | InstaFix | Instagram posts and reels | the reel's video, or the full picture, with the title and caption |
  | Thread Reader to X | Thread Reader pages | the thread's first post on FixupX |
  | Thread Reader Instant View | Thread Reader pages | the whole page as an Instant View, kept after the author deletes the posts |

  Settings > *Links* > *Mirrors* lists more known mirrors (some checked and known not to work), and lets you add your
  own rule: a pattern and the mirror address to fill in. **Test** beside a mirror asks Telegram for its preview of
  three of your links. `kept links mirrors` and `kept links test MIRROR [--url URL]` do the same.
- **Linked Telegram posts** (`t.me/<channel>/<id>`): the post itself, with its media, shown inside the card. A post
  your account cannot see is marked unavailable.
- **Share trackers removed:** links are asked about without tracking parameters (`utm_…`, `?s=…&t=…` on x.com,
  `igsh`…), which often get a fresh preview where the tracked link gets an old or empty one. Telegram's preview of the
  link as it was shared is asked for too, since an old cached preview may be all that is left of a deleted post.
- A post a mirror has nothing for (deleted, or its account went private) is marked *post deleted* and never asked
  about again. Links Telegram has nothing for are marked unavailable.

For x.com posts, the [X module](../x/README.md) adds the author's thread, the video's captions and translation tabs.

`kept telegram capture-links --chat ...` (or `--loaded`) captures the links of messages already archived, without
reading the history again. `kept links list CHAT MESSAGE` shows what was asked and found for one message's links, and
`kept links expand URL` shows what a link becomes (clean, and each mirror's address) without asking anything.

## Checking stored files

`kept telegram verify-files` checks each stored file against the size Telegram declared and the role it plays in its
message. `--deep` hashes every file again, and `--repair` queues the suspicious ones for a fresh, checked download.

## Relinking your messages

The one thing kept writes to Telegram, and only on your word (D229). *Relink your messages* (the Jobs page, or
`kept telegram relink`) cleans the links in your own messages that Telegram lets you edit (`is:editable` in search):
share trackers removed (`utm_…`, YouTube's `si=`, the whole query of a link to an X post or Instagram, whose share
tags keep changing names), and links to
X posts moved to fixupx.com, whose preview shows the post. The rest of a link, and the message's formatting, stay.

1. **Plan** (no choice: a dry run): from the archive alone, how many messages per chat would change, and a few links
   before and after. Nothing is sent to Telegram.
2. **Apply the plan:** each planned message is fetched from Telegram first and edited only if it still reads as
   planned and you may still edit it; one edit every 3 seconds at most, Telegram's waits honoured. Each edit is logged
   with the old text (`backup/relink/applied.jsonl`) and tagged `relinked`: `tag:relinked` finds them. The run's log
   (the Jobs page's *log*) shows each message's text before and after with its page in kept, and each one skipped
   with why. Stopped, it
   goes on where it left. Everyone in the chat sees "edited" on each one, and its preview becomes fixupx's.
3. **Undo:** every relinked message put back, if it still reads as relinked.

*At most* (`--limit N`) edits, or puts back, only the first N not done yet: try it on 5, look at them, then run it
again without a limit for the rest.

## Account safety

Telegram limits, and may flag, accounts that read history too fast. kept is paced on purpose: 1 request a second by
default, history in pages of 50 messages with a pause after each, downloads capped at 1 MB/s. When Telegram asks it
to wait, it waits (up to 10 minutes by default, otherwise the run stops and says so). Raise these limits with care
(Settings > *Pace and limits*).

## Settings

On the settings page (`/settings`), or with `kept settings list`, `get`, `set` and `reset`:

| Section | Settings |
| --- | --- |
| 🔗 Links | Previews Telegram does not show, Articles kept whole, Stories, Telegram's voice transcripts, Mirrors (also X threads and Translation tabs: see the [X module](../x/README.md)) |
| 🔄 Sync | Read again (days an incremental sync reads again) |
| 🛡 Proxy | Telegram through (none, SOCKS5, HTTP, MTProto proxy), Proxy host, Proxy port, Proxy user; Other sites through (Windows' setting, none, an HTTP proxy) |
| 🐢 Pace and limits | Telegram requests per second, History page, Pause after a page, Longest wait Telegram may ask, Download speed cap, Download part, Pause between files, Download budget per run, Between requests to one outside site |
| 📜 Logging | Full TDLib payloads (logs message content too; secrets still masked; for debugging only), TDLib's own log |

A proxy's password or MTProto secret goes to the secret store with `kept telegram proxy-secret`, never into the
settings. Set the proxy before logging in. The settings page's *This PC* panel checks that Telegram answers through
it.

## Commands

| Command | What it does |
| --- | --- |
| `kept telegram login [--reset]` | log in (API keys, phone, code, two-step password) |
| `kept telegram logout` | forget the login on this PC |
| `kept telegram keys` | replace the stored API keys |
| `kept telegram whoami` | print the account's name |
| `kept telegram proxy-secret` | store the proxy's password or MTProto secret (empty removes it) |
| `kept telegram chats [TEXT] [--refresh]` | your chats in Telegram, filtered by title or folder |
| `kept telegram sync --chat ... \| --loaded [options]` | archive chats (options above) |
| `kept telegram capture-links --chat ... \| --loaded [--no-media]` | capture the links of archived messages |
| `kept telegram article-again --capture N` | ask for an archived Instant View again |
| `kept telegram verify-files [--deep] [--repair]` | check stored files |
| `kept telegram relink [--apply \| --undo] [--limit N]` | clean the links in your editable messages: a dry run, then on your word; `--limit 5` tries it on 5 |
| `kept links list CHAT MESSAGE` | a message's links: clean, their mirrors, what was captured |
| `kept links expand URL` | what a link becomes; nothing is asked |
| `kept links mirrors` | the known mirrors and your own |
| `kept links test MIRROR [--url URL]` | a mirror's Test, through your session |

## What it sends outside this PC

Only requests to **Telegram**, through TDLib, directly or through the proxy you set. Previews, mirrors and Instant
View pages are fetched by Telegram's servers, so a mirror site sees Telegram ask for a post, not your PC. The requests
the X module makes for x.com links are listed on [its page](../x/README.md#what-it-sends-outside-this-pc).
