# Architecture

**Status: draft.** The archive is moving to a neutral data model with Telegram as one source adapter among
several (WhatsApp, X, Toggl, mail): [30-DATA-MODEL](30-DATA-MODEL.md) (D060). This file covers the Telegram
adapter's build and flow. Dependencies approved 2026-12-14 (depbook: `.depbook/`, Q4, Q228). The build is
`scripts\build-tdlib.cmd`; its log goes to `build\build-tdlib.log`.

## Layout

The repository (the program, and what builds it):

```
third_party/vcpkg/   git clone of microsoft/vcpkg at d7174ea7 (git-ignored)
third_party/td/      git clone of tdlib/td at tag v1.8.71 (git-ignored)
build/               TDLib build tree; tdjson.dll and its DLLs installed here (git-ignored)
src/kept/            the program
dev-data/            the source tree's own data folder (git-ignored, private)
```

The program, by what each part works on (D082, Q89); every import is absolute (`from kept.store import archive`),
and loggers keep short names (`kept.sync`):

```
kept/__main__.py     the command line: logging, the data's upgrade, the run's record, then cli/tree.py
kept/cli/            the commands as a tree (tree.py, D092: kept GROUP ACTION): telegram (login, sync,
                     capture-links...), steps (run, ocr...), data (media, models, doctor), runs (jobs), reading
                     (chats, messages, files, tags: --output, paging, JSON input)
kept/core/           config, build, settings, log, progress, throttle, proxy, web (outside requests), units, dates
kept/store/          the archive (schema), media, versions, coverage, facts, blocks, duplicates, tags, pictures,
                     each chat's settings, the data folder
kept/keys/           the secret store (vault), the key agent, secretbox, Windows Hello ("keys", not "secrets":
                     .gitignore keeps every secrets/ folder out of git)
kept/sources/        one subpackage per source: telegram/ (tdjson, session, sync, chats, links...), x/
kept/steps/          the offline steps' runner and steps: OCR, vision, speech, the search index; models, modules
kept/runs/           jobs, their queue, the scheduler, the doctor (what is missing, D083)
kept/viewer/         the web server and its pages, render, smart search, the tray icon; web/ (the frontend)
kept/upgrade.py      the upgrade plan; kept/transitional/: the code that upgrades older data (70-RELEASES)
```

The data, apart from the program (`%LOCALAPPDATA%\kept` for the app; D074, [50-DEPLOYMENT](50-DEPLOYMENT.md)):
a folder for each level of what losing it costs (Q302, D254): `crucial/` (the archive, settings, the secret store,
**the login folder**), `media/` (the stored files), `costly/` (days of the graphics card: projections, vectors, faces),
`rebuildable/` (the word index, facts, fingerprints), `downloadable/` (models, tools), `scratch/` (temp files, live
state, logs, caches, the copies before upgrades).

## The login folder (TDLib's database)

`crucial/telegram/` (`config.TDLIB_DIR`, TDLib's `database_directory`) is what keeps kept signed in to Telegram:

| File | What |
| --- | --- |
| `td.binlog` | the **authorization key** Telegram gave this program at the login (phone number, code, two-step password): the session listed under Telegram > Settings > Devices |
| `db.sqlite` | TDLib's own cache: chats, users, messages it has seen |
| `profile_photos/`, `thumbnails/`, `stickers/`, `temp/` | small caches |

- **It is the account.** Whoever has a copy of the folder and its key is signed in as the user, with no login code,
  until the session is ended in Telegram's settings. TDLib encrypts it with `database_encryption_key`, a random key
  sealed in the secret store (`telegram/main/database_key`); the folder alone is unreadable, the folder with the
  store and a way into it is the account.
- **It exists once** (Q80, Q85): never copied, uploaded, printed or committed; moved, never copied, when the data
  moves; not copied even before TDLib converts it.
- **It is not the archive.** The messages kept keeps are in `archive.sqlite` and `media/`; losing the login folder
  means logging in again (`kept login`), nothing archived is lost.
- **TDLib converts it one way.** A kept release with a newer TDLib may convert the folder to TDLib's newer format the
  first time it opens it; an older kept cannot read it afterwards. The upgrade plan notes the change (70-RELEASES);
  if the conversion ever fails, or a release is rolled back, the user logs in again (Q85).
- **TDLib's downloads** (`files_directory`) are elsewhere, in `rebuildable/telegram-files/`: a cache, not the login.

## Building TDLib (Windows, MSVC)

1. In a Visual Studio x64 developer environment, with VS's CMake and Ninja on the PATH.
2. vcpkg, classic mode, from the pinned clone: `vcpkg install gperf openssl zlib --triplet x64-windows`. The clone's
   commit fixes the versions (OpenSSL 3.5.10, zlib 1.4, gperf 3.3). `third_party\vcpkg\vcpkg.exe` is release
   `2026-11-30`, fetched with curl and signature-checked before first run (D006); recheck the SHA-256 on a new
   machine.
3. TDLib: `cmake -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=../../build/install
   -DCMAKE_TOOLCHAIN_FILE=../vcpkg/scripts/buildsystems/vcpkg.cmake ..`, then `cmake --build . --target install`.
4. Result: `tdjson.dll` beside `libcrypto-3-x64.dll`, `libssl-3-x64.dll` and `zlib1.dll`.

## The `ctypes` bridge

`tdjson.dll` exports four C functions: `td_create_client_id`, `td_send(client_id, json)`, `td_receive(timeout)` and
`td_execute(json)`. Requests and responses are JSON strings tagged with `@type`; responses carry back the request's
`@extra`. The bridge is a thin class over these four calls; TDLib's own `example/python/tdjson_example.py` shows the
pattern.

## Flow

1. **Authorization:** answer `updateAuthorizationState` (`setTdlibParameters` with `api_id`, `api_hash` and
   `database_directory` = the login folder above, `database_encryption_key` from the secret store, then phone number,
   login code, 2FA password if set). TDLib remembers the session afterwards.
2. **Chats:** `loadChats` / `getChats`, filtered by the configured sources.
3. **History:** `getChatHistory(chat_id, from_message_id, offset, limit)` pages backwards; keep the oldest id seen per
   chat. The first call often returns few messages: call again until the page is empty.
4. **Previews:** a `messageText` whose `link_preview` is set. Map `linkPreview` and its `type`
   (`linkPreviewTypeArticle` has a `photo`, `linkPreviewTypeVideo` a `video` and `cover`, 41 types in all).
5. **Media:** `downloadFile(file_id, priority, synchronous=true)` for the preview's photo or video, if wanted (Q3).
6. **Ongoing sync** (if Q2 says so): handle `updateNewMessage`, `updateMessageContent`, `updateMessageEdited` and
   `updateDeleteMessages` while running; on start, re-read the recent window of each chat and compare `edit_date`,
   because edits made while the tool was off arrive only as the message's current state.
