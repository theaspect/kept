# kept - Development Guide

## What This Is

kept archives a user's Telegram chats (with full link previews), X exports and more on their own PC, and makes them
searchable; every source, step and page is a module. The folder keeps the project's first name, telegram-sync.

**Stack**: Python 3.12 (standard library only) talking to **TDLib** through `ctypes`; TDLib, whisper.cpp and
llama.cpp built from source with Visual Studio 2022's MSVC, CMake and Ninja, their libraries from a pinned vcpkg clone
([architecture](specs/20-technical/10-ARCHITECTURE.md)). **Platform**: Windows; use the syntax of the shell you're in.

## Secrets

- **The TDLib database directory holds the account's auth keys.** Anyone with a copy is logged in as the user. It
  lives in the data folder's `crucial/telegram/` (outside the repo: `%LOCALAPPDATA%\kept`; `dev-data/` from the source
  tree, git-ignored), encrypted with a key kept in the secret store ([key storage](specs/20-technical/20-KEY-STORAGE.md)).
  Never commit, upload, print or copy it elsewhere, and never log or persist the unsealed key.
- **`api_id` and `api_hash`** live only in the secret store (`crucial/secrets/vault.json`, sealed; D063). Never write
  them to a file, a log or the console.
- **Extracted messages are the user's private conversations.** Test fixtures and code examples use made-up content:
  never real messages, links, accounts, channel names or ids (not even ones seen in a screenshot); `example.com`,
  `someone`, `1111…` instead. Never send any of the above to an outside service.
- **Account safety:** Telegram may flag accounts that read history too fast. Honour `FLOOD_WAIT_N`, page history in
  modest batches, and sync incrementally from a saved position per chat.

## Layout

`src/kept/`: `core/` (registry, settings, the runner's dataflow), `store/`, `runs/`, `cli/`, `viewer/`, and the
modules in `sources/`, `steps/`, `extensions/`; `transitional/` the upgrades of old data. `lib/plugpoints/`: the
platform, its own repo (a git subtree). `tests/`; `scripts/` the build; `third_party/` four submodules; `.depbook/`
the dependencies; `.claude/specs/` requirements, architecture, decisions ([CONTENTS](specs/CONTENTS.md)).

## Commands

- **Tests:** `.venv/Scripts/python -m unittest discover -s tests` and `-s lib/plugpoints/tests`.
- **Lint, as CI does, with the pinned tools** (never the PATH's `ruff`: another version formats differently, and CI was
  red for 18 commits, 2026-12-25): `.venv/Scripts/ruff check`, `.venv/Scripts/ruff format --check`,
  `.venv/Scripts/ty check src scripts lib/plugpoints/src`. `scripts\build.cmd` runs them before its tests.
- **Build and install:** `scripts\build.cmd --install` ([BUILD.md](../BUILD.md)); stop the installed kept's runs first.
- **Wait for a run of the installed kept:** `"$LOCALAPPDATA/Programs/kept/kept.com" jobs wait RUN [--timeout MINUTES]`
  in the background; never poll `jobs list`. Exit 0 done, 3 failed, 1 timed out.
- **After every push, watch its CI run to the end** (`gh run watch` with theaspect's token, in the background) and
  fix a red one at once (the user: "you should monitor it after each push").

## Rules

- **Specs are the source of truth.** Never guess on an unclear spec: stop, ask with a concrete example, update the spec,
  then implement. Number every question uniquely across conversations (Q1, Q2, …); the user answers by number.
- **Keep the logs current:** a decision to [10-DECISIONS](specs/50-decisions/10-DECISIONS.md) with a *Why* naming the
  rejected alternative; a question and its answer to [20-QUESTIONS](specs/50-decisions/20-QUESTIONS.md); a fact about
  Telegram's API to [10-TELEGRAM-API](specs/60-research/10-TELEGRAM-API.md), checked facts apart from unverified ones.
- **Before a refactor, a new thread or wait, or a new progress bar**, read
  [85-BUG-PATTERNS](specs/20-technical/85-BUG-PATTERNS.md) and run its checks.
- **Try the real thing where tests can't show it:** a change to a page is checked on the installed kept in a debug
  Edge; a data upgrade on a copy of the real archive, never the archive itself.
- **Commit on your own** when a logical unit of work is done (the user, 2026-12-14: "it's a safe repository, you can
  commit at your discretion"). Imperative subject under ~72 chars; say in the reply what was committed. **Push
  when needed** (the user, 2026-12-27: "the repo is ours, you can push whenever needed"); no other state-changing
  git command (`rebase`, `merge`, `commit --amend`, branches) without asking.
- **Commit identity:** `Constantine <theaspect@users.noreply.github.com>`, in this repository's own git config.
- **Before every commit**, check the staged list: no `dev-data/`, `dist/`, `build/`, nothing under `third_party/` but
  the four submodule pointers, no `.env`, logs, or anything holding keys or message content.
- **The privacy hooks** (`scripts/hooks`, D191, D221; once per clone: `git config core.hooksPath scripts/hooks`) check
  each commit's lines, file names, message and noreply address, and at a push every commit the remote lacks, against
  the user's shared list (`~/.config/private-words.toml`: without it they stop) and the archive's names, links and
  messages. A hit is a leak until judged: fix it, or record why not (`python -I scripts/privacy_scan.py decide`, with
  `--where` when it holds for one place). Never `--no-verify`. After a new word: `scan --history`.
- **`lib/plugpoints` is a git subtree** of theaspect/plugpoints (D218): change and commit it here; when kept is pushed,
  `git subtree push --prefix=lib/plugpoints plugpoints master` and watch that repo's CI too. A commit touching it reads
  well on its own: it becomes the plugpoints repo's.
- **Multi-line edits:** a Python script in the scratchpad run with `python -I`, or the Edit tool. Never code with
  backslash escapes through a bash heredoc: they arrive as control characters (`SyntaxError: unterminated string`).

## Dependencies

Every dependency, tool or download needs the user's yes first, with a trust analysis. **depbook** (skill `depbook`,
group `personal`) holds each package's facts and decisions (Q228): `check` a version before proposing it, `approve` on
the user's yes; CI runs `lint` and `audit`, and `stale` and `advisories --used` run weekly (`depbook.yml`). A
*proposed* or *rejected* package is not approved: never fetch or build it. Its copy in `.claude/skills/depbook/` is
made in its own repository (theaspect/depbook): never edit the copy, `update` it on the user's word.

## Releases

The version is in `pyproject.toml` alone (Semantic Versioning); upgrade-only code goes to `src/kept/transitional/`,
one module per transition with its card ([70-RELEASES](specs/20-technical/70-RELEASES.md)). Publish only on the user's
word: `scripts/publish.py --publish` tags and pushes; CI builds and publishes the release.

## Deliberate Differences

- **Exit codes beyond 0, 1, 2:** 3 the secret store is locked, 4 not logged in, 5 busy; `jobs wait` 1 timed out and 3
  failed. Scripts act on them, and they are documented ([80-COMMAND-LINE](specs/20-technical/80-COMMAND-LINE.md)).
- **Tests are not a package:** they import each other's helpers by name, so they run with `discover -s tests`.
- **CI is Windows only:** kept is a Windows app (`ctypes` to Windows' own APIs); it tests on Python 3.12 and on the
  bundled 3.14, in one `build.yml` that also builds and releases the app.
