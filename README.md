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
- **Links, through Telegram only** (the sites see nothing): the Instant View page, a preview built later for links
  that had none, Telegram's current preview when it changed (a photo that became a video), and mirror previews
  defined in settings (FixupX for x.com by default). Links Telegram has nothing for are marked unavailable.
- **Views, forwards, replies, reactions and pins**, as snapshots at each sync; for forwards, the original's numbers.
- **Names** of the people and channels messages are forwarded from (without contacts' phone numbers).
- **Deletions:** a message Telegram no longer has stays in the archive, marked "Deleted in Telegram, not by this
  archive", with the date it was noticed. Forwarded originals are checked too.

## Requirements

- Windows 11 with **Windows Hello** set up (fingerprint, face or PIN) and a TPM.
- **Python 3.12** (python.org build, with tkinter).
- **Visual Studio 2022** with the C++ workload (MSVC, CMake, Ninja) and a **Windows SDK** (10.0.22621 or later).
- Telegram API keys (`api_id`, `api_hash`): see [Telegram API keys](#telegram-api-keys) below.

No Python packages are needed. Third-party code (TDLib, OpenSSL, zlib, gperf and the build tools vcpkg fetches) is
pinned and analysed in [.claude/ALLOWLIST.md](.claude/ALLOWLIST.md).

## Build

From the repository root, in Git Bash or PowerShell:

```
# 1. TDLib at its pinned tag, and vcpkg at its pinned commit (OpenSSL 3.5 LTS, zlib 1.4, gperf 3.3)
git clone --depth 1 --branch v1.8.71 https://github.com/tdlib/td.git third_party/td
git init third_party/vcpkg
git -C third_party/vcpkg fetch --depth 1 https://github.com/microsoft/vcpkg.git d7174ea7ca8398c3aa270ce7d8e48470913fd71b
git -C third_party/vcpkg checkout FETCH_HEAD

# 2. The vcpkg tool: download, then check it before running it
curl -L -o third_party/vcpkg/vcpkg.exe https://github.com/microsoft/vcpkg-tool/releases/download/2026-11-30/vcpkg.exe
#    SHA-256 7c4019759e715731e068fe689b91e3c95c0dd2d3e64da80300c0e90cc3ca565b, signed by Microsoft Corporation:
#    PowerShell: Get-AuthenticodeSignature third_party\vcpkg\vcpkg.exe
touch third_party/vcpkg/vcpkg.disable-metrics

# 3. Build (takes a while the first time: OpenSSL, then TDLib)
scripts\build-tdlib.cmd        # -> build\bin\tdjson.dll and its DLLs (applies patches\tdlib-*.patch first)
scripts\build-hello-key.cmd    # -> build\bin\hello_key.dll (Windows Hello, C++/WinRT)
```

Check Windows Hello works with the build: `cd src` then `python -m tg_sync.hello_key selftest` (two
fingerprint prompts; it must print `deterministic: True`), and `python -m tg_sync.hello_key delete` afterwards.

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
4. The page shows **App api_id** and **App api_hash**. Copy them into the window `python -m tg_sync login` opens.

The form can be filled once per account; afterwards the same page shows the same pair again.

### How they differ from logging in

| | API keys (`api_id`, `api_hash`) | Your login (the session) |
| --- | --- | --- |
| What it is | the application's name tag | proof that *you* are signed in |
| Where it comes from | my.telegram.org, once | phone number, login code, two-step password |
| What it lets someone do alone | nothing with your account: they still need your phone and code | **everything**: read and send messages as you, without any code |
| Where tg-sync keeps it | Windows Credential Manager, sealed under your Windows Hello key | `tdlib-data/`, encrypted with a key only Windows Hello can rebuild |
| To revoke it | delete the app on my.telegram.org | Telegram > Settings > Devices > end this program's session (listed under your app's title) |

So the session is the real secret; the API keys are not a password.

### Keep them private anyway

**Never publish your API keys**: not in a repository, an issue, a screenshot, a log or a chat. They are not a login,
but they are yours: Telegram's terms make you responsible for what is done with them, someone misusing a leaked pair
(floods, spam) can get it banned, and every program you use it in then stops working. tg-sync never writes them to a
file or a log; they live only in the vault ([Security model](#security-model)). If they leak, create a new app on
my.telegram.org and run `python -m tg_sync keys` to replace them.

## First run

All commands run from `src/`:

```
cd src
python -m tg_sync login
```

A window asks for your API keys; Windows Hello asks for your fingerprint (twice the first time: it creates its key,
then uses it); then your phone number, the login code Telegram sends, and your two-step password if you have one.

## Commands

| Command | What it does |
| --- | --- |
| `login` | Log in. `login --reset` forgets the session and the stored keys (after a lost Hello key); the archive stays |
| `keys` | Replace the stored API keys |
| `whoami` | Print the account's name |
| `chats [TEXT]` | List your chats with id, kind and folders. Cached locally; `--refresh` asks Telegram again |
| `sync --chat <chat> [--chat <chat> ...]` | Archive chats, one after another. `<chat>` is `saved`, an id, `@username` or part of a title; repeat `--chat` for several |
| `sync --loaded` | Refresh every chat already in the archive, and only those; combines with `--chat` and the date options |
| `view` | Open the archive in your browser at http://127.0.0.1:8765/ |
| `media stats` / `rebalance` / `move-out` / `move-in` | Where media is kept: inside SQLite or as files |

`sync` options:
- `--from YYYY-MM-DD`, `--to YYYY-MM-DD`: local days, both ends included, each optional.
- `--skip N`, `--limit N`: count messages newest first within the dates, like SQL `OFFSET`/`LIMIT`.
- `--no-media`, `--no-links`: skip downloads, or link captures.

A sync is safe to interrupt (Ctrl+C) and re-run: it continues where it stopped and saves nothing twice. Add
`--test` to any command to use Telegram's test servers instead of your account.

## The viewer

`python -m tg_sync view` (no fingerprint, no network; reachable from this PC only):

- **Search** across text, captions and preview titles and descriptions.
- **Chats** read top-down, newest at the bottom, loading more as you scroll either way; a **date rail** on the right
  jumps to any day.
- **Tabs on the card:** the preview as sent, Telegram's preview now, each mirror; message versions v1..vN.
- **Instant View** pages, readable offline.
- **Links** to the original of a forward (in the archive and in Telegram), "↗ Telegram" on channel posts.
- **Marks:** 🗑 deleted in Telegram, 📦 removed by archive cleanup, ⚠ link unavailable.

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
| `output/archive.sqlite` | The archive: messages, versions, captures, people, your corrections | ignored |
| `output/media/` | Large media and videos, by SHA-256 | ignored |
| `tdlib-data/` | TDLib's database, encrypted: your Telegram session | ignored |
| `logs/tg-sync.log` | Detailed log (secrets masked); `logs/tdlib.log` is TDLib's own | ignored |
| Windows Credential Manager, `telegram-sync/vault/v1` | Salt, check value, sealed API keys | not a file |

Add `--test` and the first three become `output-test/` and `tdlib-data-test/`.

## Security model

- **The Telegram session is the secret.** TDLib encrypts its database with a key derived from a Windows Hello
  signature: the key is never stored, and only your fingerprint (through the TPM) can rebuild it. The API keys are
  sealed with a second key from the same signature, in Windows Credential Manager. No secret is in a file or a log.
- **Losing the Hello key** (new PC, Windows reinstall, cleared TPM) means logging in again with `login --reset`;
  the archive is untouched.
- **The archive is not encrypted** by design: keep `output/` where only you can read it (Windows' folder encryption
  or BitLocker work, see the TODO list).
- **Nothing leaves the machine** except requests to Telegram. The viewer listens on 127.0.0.1 only and loads nothing
  from the internet.

## Development

```
python -m unittest discover -s tests     # from the repository root; no Telegram needed
```

- Code: [src/tg_sync/](src/tg_sync/), with [native/hello_key/](native/hello_key/) for Windows Hello.
- Specs, decisions and plan: [.claude/specs/](.claude/specs/CONTENTS.md).
- Postponed decisions: [.claude/specs/10-product/30-TODO.md](.claude/specs/10-product/30-TODO.md).

**Not yet built:** marking messages with 👀 for review and the `archive` mode's cleanup, grouping duplicates,
syncing all chats on a schedule, site icons and page snapshots, summaries and vector search, and a build
action that publishes ready-made binaries.

## License

tg-sync is licensed under the [Apache License 2.0](LICENSE). It builds on TDLib (Boost Software License 1.0),
OpenSSL (Apache License 2.0) and zlib (zlib License); binaries that include them must ship their license texts.
