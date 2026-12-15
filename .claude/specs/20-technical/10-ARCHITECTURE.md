# Architecture

**Status: draft.** The archive is moving to a neutral data model with Telegram as one source adapter among
several (WhatsApp, X, Toggl, mail): [30-DATA-MODEL](30-DATA-MODEL.md) (D060). This file covers the Telegram
adapter's build and flow. Dependencies approved 2026-12-14 ([ALLOWLIST](../../ALLOWLIST.md), Q4). The build is
`scripts\build-tdlib.cmd`; its log goes to `build\build-tdlib.log`.

## Layout

```
third_party/vcpkg/   git clone of microsoft/vcpkg at d7174ea7 (git-ignored)
third_party/td/      git clone of tdlib/td at tag v1.8.71 (git-ignored)
build/               TDLib build tree; tdjson.dll and its DLLs installed here (git-ignored)
tdlib-data/          TDLib's database: auth keys, cache (git-ignored, secret)
output/              extracted messages (git-ignored, private)
src/                 the Python extractor
```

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
   `database_directory=tdlib-data/`, then phone number, login code, 2FA password if set). TDLib remembers the
   session afterwards.
2. **Chats:** `loadChats` / `getChats`, filtered by the configured sources.
3. **History:** `getChatHistory(chat_id, from_message_id, offset, limit)` pages backwards; keep the oldest id seen per
   chat. The first call often returns few messages: call again until the page is empty.
4. **Previews:** a `messageText` whose `link_preview` is set. Map `linkPreview` and its `type`
   (`linkPreviewTypeArticle` has a `photo`, `linkPreviewTypeVideo` a `video` and `cover`, 41 types in all).
5. **Media:** `downloadFile(file_id, priority, synchronous=true)` for the preview's photo or video, if wanted (Q3).
6. **Ongoing sync** (if Q2 says so): handle `updateNewMessage`, `updateMessageContent`, `updateMessageEdited` and
   `updateDeleteMessages` while running; on start, re-read the recent window of each chat and compare `edit_date`,
   because edits made while the tool was off arrive only as the message's current state.
