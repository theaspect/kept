# kept

*Formerly tg-keep, and before that tg-sync.*

> **An unofficial tool.** kept is not affiliated with, endorsed by or connected to Telegram or X. It talks to
> Telegram through the [Telegram API](https://core.telegram.org/api), with [TDLib](https://core.telegram.org/tdlib),
> Telegram's own client library, logged in as you.

kept is a private archive of your Telegram chats on your own Windows PC, along with other sources
([X data exports](https://help.x.com/en/managing-your-account/how-to-download-your-x-archive) so far). It keeps every message with every edit, the files, and the link previews as Telegram showed them, and it marks
what was deleted later. A web viewer on your own PC lets you read and search it all, by words or by meaning. That
includes the text in pictures and what is said in videos. All of that work runs on your PC.

## What it keeps, at a glance

- **Messages and every version of them.** An edit adds a version and nothing is overwritten. A message deleted in
  Telegram stays in the archive, marked with the date the deletion was noticed.
- **Files:** photos, videos, GIFs, voice messages, documents, stickers and avatars. Each one is stored once, by its
  content.
- **Links:** the preview card as it was sent, the Instant View version of an article, previews from "mirrors" (for
  example, [FixupX](https://github.com/FxEmbed/FxEmbed) for x.com posts), linked Telegram posts with their media, and the author's thread under an X post.
- **Text read from pictures** ([Windows OCR](https://learn.microsoft.com/uwp/api/windows.media.ocr) or a vision model
  such as [Qwen3.5](https://huggingface.co/Qwen/Qwen3.5-4B) through [llama.cpp](https://github.com/ggml-org/llama.cpp)
  on your PC) and **speech transcribed** from videos and voice messages
  ([whisper.cpp](https://github.com/ggml-org/whisper.cpp) on your PC, or the captions X and Telegram already have).
- **Your own layer:** tags, blocks of messages that belong together, collapsed or hidden messages. These are kept
  beside the messages and never change them. Telegram is never written to.

## Requirements

- Windows 11 (64-bit).
- Windows Hello (fingerprint, face or PIN) to unlock the secret store. A passphrase or a passkey works too.
- Optional: a graphics card with [Vulkan](https://www.vulkan.org/) drivers makes speech, picture reading and search by meaning much faster. All
  of them also run on the processor.
- Your own Telegram API keys (see [below](#telegram-api-keys)).

To build kept from source instead, see [BUILD.md](BUILD.md).

## Install

1. Download the latest `kept-<version>-<commit>-win64.zip` from this repository's
   [Releases page](https://github.com/theaspect/kept/releases). Each release lists what changed and the zip's
   SHA-256.
2. Unzip it anywhere and run **`kept.exe`**. The viewer opens in your browser at `http://localhost:8765/`, and an
   icon appears in the notification area. Click the icon to open the viewer again. Right-click it to open the app folder or
   the backup folder, lock the secret store or stop kept.
3. The first start opens the **setup guide** (`/setup`). It walks you through where the archive lives, a lock for
   your Telegram login, connecting Telegram, what to do with photos and videos (which models to download), a check
   of this PC, and your first chat.

`kept.com`, next to `kept.exe`, is the command line: `kept help` lists every command.

To upgrade, press *Check for updates* on the Status page (or run `kept version check`): it says whether a newer
release is out, what changed and which zip to download. Then stop kept from its tray icon and replace the program folder with the new release's. Your data is not in
the program folder. On its first start, the new version backs up the archive and brings it to its format
(`kept upgrade --check` says beforehand what it would do). An older version refuses to open an archive a newer one
has upgraded, and leaves it untouched.

## Telegram API keys

Every program that uses Telegram as a user account identifies itself with two values: **`api_id`** (a number, such
as `1234567`) and **`api_hash`** (32 hexadecimal characters). They name the *application*, not you. kept does not
ship with a pair, so you need your own:

1. Open https://my.telegram.org and sign in with your phone number. The code arrives in your Telegram app, not by
   SMS.
2. Choose **API development tools**.
3. Fill in the form once: an app title (say "My archive"), a short name (5-32 letters or digits), platform
   **Desktop**, and one sentence of description. Submit.
4. The page shows **App api_id** and **App api_hash**. Enter them on the Secrets page (or in the setup guide), then
   log in with your phone number, the code Telegram sends, and your two-step password if you have one.

| | API keys | Your login (the session) |
| --- | --- | --- |
| What it is | the application's name tag | proof that *you* are signed in |
| What someone can do with it alone | nothing with your account | **everything**: read and send messages as you |
| Where kept keeps it | the secret store, sealed | `backup\telegram\`, encrypted with a key kept in the secret store |
| To revoke it | delete the app on my.telegram.org | Telegram > Settings > Devices: end kept's session |

**Keep the keys private anyway.** Never publish them in a repository, an issue, a screenshot or a chat. [Telegram's
API terms](https://core.telegram.org/api/terms) make you responsible for what is done with them, and a leaked pair can get banned. kept never writes them to a
file or a log. If they leak, create a new app on my.telegram.org and replace them with `kept telegram keys`.

## Modules

kept is a small core with modules around it. Each module brings its own commands, settings, pages and work.

| Module | What it does for you | Commands |
| --- | --- | --- |
| [Telegram](src/kept/sources/telegram/README.md) | logs in, lists your chats, syncs messages, files and links | `kept telegram`, `kept links` |
| [X (Twitter)](src/kept/sources/x/README.md) | imports X data exports; threads, captions and translations of linked x.com posts | `kept x` |
| [Files from folders](src/kept/sources/pictures/README.md) | moves a folder's pictures, videos, GIFs and PDFs (or any files) into kept, with their dates and folders as tags | `kept pictures` |
| [Text in pictures](src/kept/steps/README.md#text-in-pictures) | reads the text in pictures and video frames, describes pictures | `kept ocr` |
| [Transcripts](src/kept/steps/README.md#transcripts) | what is said in videos and voice messages | `kept whisper` |
| [Search by meaning](src/kept/steps/README.md#search-by-meaning) | a search index by meaning, merged with search by words | `kept steps run` |
| [Models](src/kept/steps/README.md#models) | the speech, vision and embedding models, downloaded on request | `kept models` |
| [Viewer](src/kept/viewer/README.md) | the archive in your browser: chats, timeline, search, settings, setup guide | `kept serve`, `kept view`, `kept chats`, `kept messages`, `kept files`, `kept tags`, `kept settings`, `kept setup`, `kept status`, `kept errors` |
| [Jobs, background and Doctor](src/kept/runs/README.md) | runs jobs, queues and schedules them, mends the archive in the background, finds what is missing | `kept jobs`, `kept doctor` |
| [Secret store](src/kept/keys/README.md) | keeps API keys, the Telegram database key and passwords, sealed; Windows Hello, passkeys, passphrase | `kept secrets` |
| [Compare a folder](src/kept/extensions/compare/README.md) | which files in a folder on this PC kept already keeps | `kept compare` |
| [People](src/kept/extensions/people/README.md) | faces in the pictures grouped into people you name, merge and split; off until turned on | `kept people` |
| [Translation](src/kept/extensions/translate/README.md) | the texts not in your languages translated on this PC by a Qwen model, as tabs beside them and in the search; X's own (Grok) beside | |
| [Tube videos](src/kept/extensions/tube/README.md) | the videos your chats link to on YouTube, Rutube and the other sites you list, downloaded with yt-dlp when Telegram gave no file; off until turned on | |

The core has a few commands of its own: `kept data show`, `kept data move TO` (the data folder), `kept media stats`
and `kept media rebalance` (files inside the database or beside it), `kept health` (this PC's checks), `kept version` (`kept version check`: is a newer kept published?)
and `kept upgrade [--check]`.

Every command answers `kept GROUP help` and `kept GROUP ACTION help`. Exit codes: 0 done, 1 failed or refused, 2 a
wrong command line, 4 a source is not logged in, 5 what it needs stayed busy (it says who holds it). The reading commands (`chats`, `messages`, `files`, `tags`,
`settings`, `links`, `health`) answer as text, JSON or a table (`--output text|json|table|off`, or `KEPT_OUTPUT=json`),
page long answers with `--max-items` and `--starting-token`, and take their options as JSON with `--cli-input-json`.
That lets scripts and AI assistants that run commands read the archive. They can change only your own tags and
blocks.

## Where your data lives

Everything is in one data folder, apart from the program: `%LOCALAPPDATA%\kept` (from the source tree, `dev-data\`).
`kept data show` gives each part's size. Settings > *Data and models* (or `kept data move`) moves it to another
folder, the next time kept starts.

| Folder | What | To get it back |
| --- | --- | --- |
| `backup\` | `archive.sqlite` (messages, versions, captures, your tags and changes, settings made on the page), `media.sqlite` and `media\` (the files), `telegram\` (your Telegram login, encrypted), `secrets\vault.json` (the secret store), an optional `settings.toml` | **copy this folder to back up**: it cannot be made again |
| `rebuildable\` | `derived.sqlite` (the search indexes, text read in pictures, transcripts), caches, logs (`logs\kept.log`), copies of the archive made before upgrades (the last three) | kept makes it again on its own: safe to delete while kept is not running |
| `downloadable\models\` | the models | downloaded again when needed |

A `README.txt` in the data folder says the same. Small files are kept inside `media.sqlite`, and big ones and every
video as files in `media\` (Settings > *Media storage*; `kept media` moves them by hand).

Settings come in layers: the defaults, then `settings.toml` next to the program, then `backup\settings.toml`, then the
changes made on the settings page (kept in the archive). The files are optional, and kept never writes them.
[settings.example.toml](settings.example.toml) shows the format.

## Security model

- **Your Telegram session is the real secret.** TDLib's database (`backup\telegram\`) is encrypted with a random key,
  which is sealed in the secret store along with your API keys and any other passwords. The store opens with Windows
  Hello, a passkey or a passphrase (and the recovery key you save when you create it). Its master key is never
  written to disk, and no secret goes into a file in plain text, a log or a page. See the
  [secret store](src/kept/keys/README.md).
- **A backup of `backup\` contains your account.** With a copy of the login folder and of the secret store, plus any
  way into the store, someone could be signed in as you without a login code. Keep backups as private as the PC. If
  one is ever lost, end kept's session in Telegram > Settings > Devices. Losing the folder itself costs nothing
  archived: log in again.
- **The archive itself is not encrypted**, by design. Keep the data folder where only you can read it (BitLocker or
  Windows' folder encryption work).
- **The viewer is reachable from this PC only** (it listens on 127.0.0.1) and loads nothing from the internet.
- **What leaves the PC:** requests to Telegram (through TDLib); [FxEmbed](https://github.com/FxEmbed/FxEmbed)'s API (`api.fxtwitter.com`) and X's video
  server, once per linked x.com post, for its thread and captions (both can be turned off); and [Hugging Face](https://huggingface.co/), when you
  download a model. Mirrors and Instant View pages are fetched by Telegram's servers, not by your PC. Each module's
  page lists what it sends. GitHub, for the newest release, only when you press *Check for updates* (Status page)
  or run `kept version check`.

## Development

```
python -m unittest discover -s tests     # from the repository root; no Telegram needed
```

- How it is put together (processes, modules, the data they pass, the resources they share, with diagrams):
  [DEVELOPMENT.md](DEVELOPMENT.md).
- Running from the source tree: `PYTHONPATH=src python -m kept help`, with the native parts built
  ([BUILD.md](BUILD.md)). It uses `dev-data\` as its data folder, never the app's.
- Code: [src/kept/](src/kept/). Each module declares what it brings (its commands, settings, pages, jobs, the data
  it works on and the services it offers) in a manifest registered with the core's registry
  ([core/registry.py](src/kept/core/registry.py)). The modules in this build are listed in
  [installed.py](src/kept/installed.py). Native code for Windows Hello, OCR and audio is in [native/](native/).
- Specs, design notes, decisions and plans: [.claude/specs/](.claude/specs/CONTENTS.md). Ideas and postponed work:
  [30-TODO](.claude/specs/10-product/30-TODO.md).
- Dependencies: the Python side uses the standard library only. Every third-party piece (TDLib, OpenSSL, zlib,
  whisper.cpp, llama.cpp, Lit, Web Awesome, the models...) is pinned and has a trust analysis in
  depbook ([.depbook/](.depbook/)). Nothing new is added without one.

## Built with

| Project | What kept uses it for |
| --- | --- |
| [TDLib](https://github.com/tdlib/td) | Telegram's client library: the login, the chats, messages and files |
| [OpenSSL](https://github.com/openssl/openssl), [zlib](https://zlib.net/), [gperf](https://www.gnu.org/software/gperf/) | TDLib's encryption, compression and build |
| [vcpkg](https://github.com/microsoft/vcpkg) | builds OpenSSL and zlib for TDLib, at pinned versions |
| [Python](https://www.python.org/) (standard library only) | the program itself; the app carries the [embeddable Python](https://www.python.org/downloads/windows/) |
| [SQLite](https://sqlite.org/) and its [vec1](https://sqlite.org/vec1.html) extension | the archive, the word index and the index by meaning |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp) and its [models](https://huggingface.co/ggerganov/whisper.cpp) | speech in videos and voice messages |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | runs the vision and embedding models |
| [Qwen3.5](https://huggingface.co/Qwen/Qwen3.5-4B), [Qwen3-Embedding](https://huggingface.co/Qwen/Qwen3-Embedding-4B-GGUF) | reading pictures; search by meaning (downloaded on request) |
| [Windows OCR](https://learn.microsoft.com/uwp/api/windows.media.ocr) | text in pictures, offline, with no download |
| [Lit](https://lit.dev/) and [Web Awesome](https://github.com/shoelace-style/webawesome) | the viewer's pages, served as they are (no build step) |
| [FxEmbed](https://github.com/FxEmbed/FxEmbed) | threads, captions and translations of linked x.com posts (can be turned off) |

Every one is pinned to an exact version or commit, with its trust analysis in depbook ([.depbook/](.depbook/)).

## License

kept is licensed under the [Apache License 2.0](LICENSE). The app carries TDLib
([Boost Software License 1.0](https://www.boost.org/LICENSE_1_0.txt)), OpenSSL
([Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0)), zlib ([zlib License](https://zlib.net/zlib_license.html)),
whisper.cpp and llama.cpp ([MIT](https://opensource.org/license/mit)), and Python
([PSF License](https://docs.python.org/3/license.html)). Their license
texts ship in the app's `LICENSES\` folder.
