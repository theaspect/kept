# tg-sync - Development Guide

## What This Is

tg-sync extracts messages from Telegram, with full **link previews** (site name, title, description, image,
embedded media, Instant View), from the chats a user account can see.

**Stack**: Python 3.12 (standard library only) talking to **TDLib** through its JSON interface (`tdjson.dll`) with
`ctypes`. TDLib is built from source with Visual Studio 2022's MSVC, CMake and Ninja; OpenSSL, zlib and gperf come
from a pinned vcpkg clone ([architecture](specs/20-technical/10-ARCHITECTURE.md)).

**Platform**: Windows. Use the syntax of the shell you're in (Git Bash or PowerShell).

## Specs Are the Source of Truth

`.claude/specs/` holds the requirements, the architecture and the decisions ([CONTENTS](specs/CONTENTS.md)). Never
guess on an unclear or incomplete spec: stop, ask with a concrete example, update the spec, then implement.

**Number every question uniquely across the whole conversation** (Q1, Q2, ... and keep counting). The user answers
by number. Log each question, its answer and the decision it led to in
[50-decisions/20-QUESTIONS](specs/50-decisions/20-QUESTIONS.md), newest on top.

**Keep the logs current as you go**: a decision goes to `10-DECISIONS.md` with a terse *Why* line naming the
rejected alternative; a question and its answer go to `20-QUESTIONS.md`; a fact learned about Telegram's API goes to
[60-research/10-TELEGRAM-API](specs/60-research/10-TELEGRAM-API.md), checked facts apart from unverified ones.

**Before a refactor, a new thread or wait, or a new progress bar**, read
[85-BUG-PATTERNS](specs/20-technical/85-BUG-PATTERNS.md) and run its checks.

## Versions and Transitional Code

Versions follow Semantic Versioning, from `pyproject.toml` alone. Code that only upgrades data, settings or files from
an older version lives in `src/kept/transitional/`, one module per transition with its card (from, to, introduced
in, when to remove), imported by `kept/upgrade.py` alone ([70-RELEASES](specs/20-technical/70-RELEASES.md)).

## Secrets

- **The TDLib database directory holds the account's auth keys.** Anyone with a copy is logged in as the user. It
  lives in the data folder's `backup/telegram/` (outside the repo: `%LOCALAPPDATA%\kept`; `dev-data/` from the source
  tree, git-ignored), encrypted with a key kept in the secret store
  ([key storage](specs/20-technical/20-KEY-STORAGE.md)). Never commit, upload, print or copy it elsewhere, and never
  log or persist the unsealed key.
- **`api_id` and `api_hash`** (from my.telegram.org) live only in the secret store (`backup/secrets/vault.json`,
  sealed; D063). Never write them to a file, a log or the console.
- **Extracted messages are the user's private conversations.** The data folder is outside the repo (`dev-data/` is
  git-ignored). Test fixtures and code
  examples use made-up content: never real messages, nor real links, accounts, channel names or ids (not even ones
  seen in a screenshot); `example.com`, `someone`, `1111…` instead.
- Never send any of the above to an outside service.

## Account Safety

Telegram limits and may flag accounts that read history too fast. Honour `FLOOD_WAIT_N` (wait N seconds), page
history in modest batches, and sync incrementally from a saved position per chat instead of re-reading everything.

## Dependencies

Every dependency, tool or download needs the user's yes first, with a trust analysis (global CLAUDE.md §New
dependencies). **depbook** (skill `depbook`, `.depbook/`, group `personal`) holds each package's facts and this
project's decisions, in place of ALLOWLIST.md (Q228): `check` a version before proposing it (approval, age,
advisories); a new yes is `approve`d there, and only there (its entries left `~/.claude/ALLOWLIST.md`). A *proposed* or *rejected*
package is not approved: do not fetch or build it. The Python side stays on the standard library.

## Version Control

- **Commit on your own** when a logical unit of work is done (the user's standing permission for this repository,
  2026-12-14: "it's a safe repository, you can commit at your discretion"; it overrides the global rule against
  committing). Message: imperative subject under ~72 chars, optionally a blank line and a short body saying *why*.
  Say in the reply what was committed.
- **Commit identity:** `Constantine <theaspect@users.noreply.github.com>`, set in this repository's own git config
  (the user's choice, 2026-12-14; the global identity is a work address). Commits before `d376bb6` carry the
  global one; rewriting them changes history and needs the user's yes.
- **Before every commit**, check the staged list: no `dev-data/`, `dist/`, `build/`, nothing under `third_party/` but the four submodule
  pointers (their commits as depbook approved), no `.env`,
  logs, or anything holding keys or message content.
- **The privacy hooks** (`scripts/hooks`, D191; install once per clone: `sh scripts/hooks/install`) check the
  staged lines and the message against the archive's names, links and messages. A hit is a leak until judged:
  fix it, or record why not (`python -I scripts/privacy_scan.py decide`). Never skip them (`--no-verify`).
- **`lib/plugpoints` is a git subtree** of theaspect/plugpoints (remote `plugpoints`, D218): change and commit it here
  like any file; when kept's commits are pushed, send its own with
  `git subtree push --prefix=lib/plugpoints plugpoints master` (theaspect's token) and watch that repo's CI too.
  Its changes come back with `git subtree pull --prefix=lib/plugpoints plugpoints master`. Keep a commit touching it
  readable on its own: its message becomes the plugpoints repo's.
- No other state-changing git commands (`push`, `rebase`, `merge`, `commit --amend`, branches) without asking.
  Read-only inspection is fine.

## Tooling Notes (Windows, Git Bash)

- **Visual Studio's tools are not on the PATH.** CMake 3.31.6 and Ninja live under
  `C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\`; MSVC
  14.44 needs a developer environment (`VsDevCmd.bat -arch=amd64` or `vcvars64.bat`). Windows SDK 10.0.22621 and
  10.0.26100 are installed.
- **Waiting for a run of the installed kept** (to install after it, say): start
  `"$LOCALAPPDATA/Programs/kept/kept.com" jobs wait RUN [--timeout MINUTES]` in the background and be told when it
  ends; never look again and again with `jobs list`. Exit 0 done, 3 failed, 1 timed out; a run over already says so.
- **Lint with the pinned tools, as CI does:** `.venv/Scripts/ruff check`, `.venv/Scripts/ruff format --check`,
  `.venv/Scripts/ty check src scripts lib/plugpoints/src` over the whole repo, never the PATH's `ruff` (0.16: it formats differently from
  the pinned 0.17.6, and CI was red for 18 commits, 2026-12-25). `build.cmd` runs them before its tests.
- **After every push, watch its CI run to the end** (`gh run watch` with theaspect's token, in the background) and
  fix a red one at once (the user: "you should monitor it after each push").
- **Multi-line edits.** Write a Python script to the scratchpad with the Write tool and run it with `python -I`, or
  use the Edit tool. Never pass code containing backslash escapes (`\n`, `\r`, `\t`) through a bash heredoc: they
  arrive as real control characters and break the file (twice in tests, 2026-12-14). After such an edit, a
  `SyntaxError: unterminated string literal` means exactly this.
