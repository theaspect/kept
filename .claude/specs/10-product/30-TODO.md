# To decide later

Decisions deliberately postponed. Each has what is known so far; pick it up when it starts to matter.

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

## Detailed statistics (2026-12-14)

Views, forwards, replies and reactions are snapshotted at each sync (`message_states`) and shown in the viewer, the
originals' numbers too (`forward_origins.state`). The user: "if there are detailed statistics we could gather them
later": TDLib's `getMessageStatistics` and `getChatStatistics` (graphs of views and shares over time, for channels
and big groups the account administers).

## Hide block placeholders (Q25, 2026-12-14)

The user: "later hide placeholders", "hide placeholders for later, I want to play around". A switch to hide the
"moved into the block" lines, per chat or for all.

## Blocks across chats (Q26)

Open. Blocks are within one chat; members carry their chat id, so a block could later take messages of several
chats (a channel post and the comment on it in Saved Messages).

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

## Import a Telegram Desktop chat export, JSON or HTML (2026-12-14)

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

## One import page: drop a folder or a zip (2026-12-14)

Both imports above, and later ones, start the same way: drop a folder or a `.zip` onto the import page (or pick one;
the command line takes a path). The format is recognised from the contents (`result.json`, `messages*.html`, a
vault of `.md` notes). The page shows a dry run first (N messages, M new, K matching synced ones, files found and
missing) and imports on confirmation, with live progress like a sync job, as one undoable batch (like the block log: every
imported row tagged with the batch). Zip through `zipfile` (stdlib), with a size cap and paths checked against
traversal (`../`, absolute paths); a dropped folder goes up file by file from the browser (`webkitGetAsEntry`).

## Secure auth in the web UI and in Docker (2026-12-14, Q36)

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
  the `cryptography` package (a dependency: needs a trust analysis and a yes). To decide.
- **Trade-off:** scheduled syncs (cron section) can't run while the server is locked after a restart. Keeping the key
  in a Docker secret would allow them but leaves the key at rest on the host: weaker than today. Needs a choice (Q36).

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
native loadable extension (`enable_load_extension`): a new dependency, so a trust analysis and a yes first; keep a
brute-force fallback for a Python built without extension loading.

### Models: describe images, read their text, transcribe videos (researched 2026-12-14)

The user: "the best model to generate a summary for an image and probably the video, extract text from the image,
transcribe the video; all of this will be used for vector search". Everything is turned into **text** stored per
file (caption, OCR text, transcript, with the model and its version), and that text is embedded: one vector space
for messages, pictures and videos, and the text stays searchable with FTS too.
- **Local by default.** Messages are private: an API model (Claude, Gemini) only per provider with the user's yes.
  The models run as separate local servers (llama.cpp / Ollama, whisper.cpp) that our stdlib code calls over HTTP on
  localhost, which also fits Docker (sibling containers). Each server and model is a dependency: trust analysis first.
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

## Indexes for the queries that scan

The user (2026-12-14): "add indices". The archive grows with every sync, and some queries scan whole tables: tags and
smart search over `json_extract(raw, …)` and `link_site(…)`, hashtags, the duplicate keys, `latest_versions`.
Measure first: `EXPLAIN QUERY PLAN` and timings on the real archive for the home page, a chat page, search and
each tag; then add indexes (expression indexes on the json fields used, or columns filled at sync time) in a
migration, and keep the slowest queries in a test so they stay indexed.
