# The command line

**Rule (D093, the user 2026-12-16): everything the UI does, the command line does too**, for people in a terminal and
for agents; and the other way (D153, the user 2026-12-20: "every single command should be available both in UI and
CLI"): a command comes with its page, button or job. A new page or button comes with its command; this table says
where each stands, and the end of it what has one side only, and why.

Shape (D092): `kept GROUP ACTION [options]`, help at every level (`kept` alone: the help, exit 2), `kept --version` as
`kept version`; exit 0 done / 1 refused / 2 a wrong command line, and for the reasons a script acts on: 3 the secret
store is locked, 4 not logged in, 5 busy (what it needs stayed taken); `kept jobs wait`: 1 timed out, 3 the run failed.
The commands that answer (answers.py) take `--output text|json|table|off` (or KEPT_OUTPUT), `--cli-input-json` and
`--generate-cli-skeleton`; lists page with `--max-items` and `--starting-token`.

## The UI and its commands

| Page or control | What it does | Command | State |
| --- | --- | --- | --- |
| Home: archived chats | the chats with their numbers and sizes | `kept chats list` | done (the page: a component over /api/home; the same numbers, `archive.archived_chats`, D095) |
| Home: the ★ list and Hidden chats, dragging; ★ in All chats | the two lists in your order; a chat moved, into the other list, ★ on and off | `kept chats home|move CHAT [--to N] [--hidden|--starred]|star|unstar` | done (D153) |
| The tray: Stop serve; Settings: Stop kept | stop kept, saying which runs stop with it | `kept stop [--yes]` | done (D160) |
| The menu and the tray: Background work | Off, Low power, Full power | `kept background show|off|low|full` | done (D153) |
| The menu: kept on GitHub | the repository, in a new tab | - | the page only: a link |
| Home and /status | what is pending, failed, syncing; per-chat numbers | `kept status` | done (the page: a component drawing the same JSON, D095) |
| /errors | downloads and links to retry, the log's warnings | `kept errors list [--all]` | done (the page: a component, D095) |
| Errors: Skipped after 3 tries → Try again, Try all again | skipped downloads waiting again, their tries from zero; the page starts a sync of their chats | `kept errors retry [--chat ID]` | done |
| All chats (/chats) | every chat in Telegram, filterable | `kept telegram chats [TEXT] [--refresh]` | done |
| Chat page | the messages, newest first, by dates | `kept messages list CHAT [--from] [--to]` | done |
| Timeline (/all) | every chat by date | `kept messages timeline [--from] [--to]` | done |
| A message | the post in full, its versions, its files | `kept messages get CHAT ID`, `kept files list|get` | done |
| A message: Download, Download all | its files not here (left out by the chat's Files, waiting, failed), now, queued first | `kept telegram download --file CHAT:MESSAGE:FILE [--file ...]` | done (D264) |
| A message's links | each link, its mirrors, what was captured | `kept links list CHAT ID` | done |
| Search | words and meaning, with filters | `kept messages search TEXT` | done |
| Search: Sort | the best match first, or newest / oldest first | `kept messages search TEXT --sort newest` | done |
| Tags | the user's own tags | `kept tags list|add|remove` | done |
| Chat header: shared with AI | removed with MCP (D114) | - | removed |
| Chat header: ⚙ Chat settings, Settings → Chats | a chat's own settings (in all chats, sync mode, files, OCR, transcripts) | `kept chats settings [--chat ID]`, `kept chats set CHAT NAME VALUE` | done |
| Chat header: Sync, Full sync | a chat's sync | `kept telegram sync --chat ID [--full]` | done |
| Blocks: join, detach, undo; the scissors on a group or a set of copies, the way back; fold, hide in a group | how messages group on the page | `kept messages join|detach|undo|break|rejoin [--group]|collapse|expand|hide|unhide` | done |
| Jobs: runs | list, stop, log | `kept jobs list|stop|log` | done |
| Jobs: start a job, the queue | start or queue any job, cancel a queued one | `kept jobs start NAME [options]`, `kept jobs cancel N` | done |
| Jobs: schedules | every N minutes; on, off, remove | `kept jobs schedules|schedule|unschedule|enable|disable` | done |
| Doctor | check, fix | `kept doctor check|fix [--telegram]` | done |
| Jobs: Check the pictures | the pictures of chats and people downloaded again, the wrong ones replaced (Q171) | `kept telegram pictures` | done |
| Settings: every setting | value, default, where it comes from; change, reset | `kept settings list|get|set|reset` | done |
| Settings: This PC | the health checks | `kept health` | done |
| Settings: a module's Test | an engine read three of your pictures, a site answers | `kept models test NAME` | done |
| Settings: Data and models | the models; download | `kept models list|download|check` | done |
| Settings: Data folder → Move | move the data to another folder | `kept data show|move PATH|cancel-move` | done |
| All chats: Remove from kept, Keep | hide a chat everywhere and stop its jobs; bring it back | `kept chats remove|keep --chat ID` | done |
| Chat settings: Delete its data (D266) | a removed chat's messages, tags, search rows and its own files deleted, the archive copied first | `kept chats delete --chat ID [--plan]` | done |
| Settings: Data folder → Caches → Empty | empty a cache kept made to save time (search queries' vectors, folder comparisons) | `kept data empty CACHE` | done |
| Settings: Links → Mirrors | the known mirrors, a link's mirrors, a mirror's Test | `kept links mirrors|expand|test` | done |
| Secrets: the secret store | create, unlock, lock, recovery key, passphrase, Windows Hello | `kept secrets status|unlock|lock|create [--hello]|add-unlock --passphrase|--hello|remove-unlock ID` | done (passphrases and the recovery key typed hidden, twice, never shown; passkeys only on the page: they live in the browser) |
| Secrets: Telegram | API keys, log in, Log out on this PC, the proxy's secret | `kept telegram keys|login [--reset]|logout|proxy-secret` | done (Log out on the page: D153; neither while Telegram's session is open) |
| Secrets: a secret saved, removed | any secret by name and kind | `kept secrets put NAME [--kind] [--account]|remove NAME` | done (D153: the value typed hidden) |
| Setup guide | what to do with photos and videos (Light, Recommended, Best), finding people, the program folder, Windows Hello, finish | `kept setup show|level NAME|offer people [--off]|install FOLDER [--start-menu] [--desktop] [--startup]|hello CHOICE|done` | done (install and hello: D153; offer: D169) |
| Settings: Start with Windows | kept started when you sign in, in the tray, no browser tab | `kept setup startup [--on|--off]` | done (D209) |
| Settings: Remove kept | the program folder and its shortcuts; the data stays | `kept uninstall [--yes]` | done (D153: not while serve runs) |
| People | the people, one person's faces; name, merge, hide, a face moved or taken out | `kept people list|faces KEY|name|merge|hide|show|move SHA N --to KEY|--out` | done (faces, move: D153) |
| Compare | a folder compared; its result; the ticked files to the Recycle Bin | `kept compare folder|result FOLDER [--state]|recycle FOLDER FILE...|--state S` | done (result, recycle: D153) |
| Import: the exports in Downloads | the X exports found | `kept x exports` | done (D153) |
| Import: Pictures from a folder | a look into a folder (every file left out); its import | `kept pictures import FOLDER [--dry-run]` | done (D231) |
| Import: a Telegram Desktop export | the messages its chat lacks, marked imported and deleted; a dry run first | `kept telegram import EXPORT [--chat ID] [--dry-run]` | the command (D233); not on the page yet |
| Settings: Data and models: Files; Check the files | where the files are (inside the database, beside it); the models hashed again | `kept media stats`, `kept models check` (the job Check the models) | done (the page: D153) |
| Jobs: Move files out of / into the database | a kind of file moved by hand | `kept media move-out|move-in --ext .pdf [--min-mb N]` | done (the jobs: D153) |
| AI assistants | removed (D114): an assistant runs the reading commands | - | removed |

**One side only, by nature (D153):** Windows' folder picker in the setup guide (a command takes the path), a passkey
(it lives in the browser), Open the data folder and Terminal here (a terminal is there already), a login step's
Cancel (Ctrl+C), the tray's Open the viewer (`kept serve`, `kept view`), the menu's link to GitHub.
