# Slow places

Anything that takes more than 100 ms to load is investigated: made faster, or confirmed as hard to improve and
listed here with the reason (the user, 2026-12-24: "if something took more than 200ms to load you should investigate
and either confirm that we cant improve it and specify in the list of slow places or improve it. monitor app log
for slow queries"; lowered on 2026-12-25: "let's lower optimization threshold to 100ms"). The log marks the same
100 ms (`viewer.SLOW_MS`).

**Where to look:** `kept.log` marks each viewer request of 100 ms or more with "(slow)" (`viewer.SLOW_MS`). Group
them by route, without the query string, which can hold search words or folder names. Each page's bottom line shows
what it loads and how long it took (`activity.js`). Measure on the real archive before changing anything
([bug pattern 10](85-BUG-PATTERNS.md)), and say when a time was taken under load (OCR, the search index or a folder
comparison running).

## From the log, 2026-12-23 to 2026-12-24

Requests of 100 ms or more in `kept.log` and `kept.log.1`, mostly with OCR, the search index and folder comparisons
running at the same time.

| Route | Slow requests | Median | Worst | Over 200 ms | State |
| --- | --- | --- | --- | --- | --- |
| GET /status.json (each page's poll, every 2 s) | 5,696 | 216 ms | 4.4 s | 3,267 | faster: 331 ms to 62 ms warm. The files' change check counted the whole table twice a poll (87 ms each): now a row id, the failed count by its index and the chats' change counters. A chat's first and last message read together walked all its messages (60 ms for 41 chats): now apart, 1 ms. The first poll after a start still counts everything once (about 3 s) |
| GET /api/search | 7 | 18.5 s | 121 s | 7 | faster: 3.9 to 5 s, now 0.47 s once the query has its vector (D204). The search by meaning read all 410,989 vectors (3.2 s): now the nearest 16 of 1,026 buckets (0.1 s), every bucket after in the background (3 s, held 10 minutes). The messages holding each matched file were asked one file at a time, each walking every stored file (no index by hash, 4.5 s): now one query (0.1 s). Left, confirmed: a new query's vector, 1 s from the 4B model on the CPU while Whisper or OCR holds the card (a repeated query reuses it); a cold first search after a start loads the model and the vectors (about 10 s) |
| GET / (the main page) | 62 | 1.6 s | 33.5 s | 58 | faster: 40 ms warm, it draws the status bar, as the status poll. The first page after a start counts everything once (about 2 s) |
| GET /api/compare/result | 12 | 138 ms | 36 s | 2 | fixed: 0e74a2a, results a row a file, the page sent what it shows |
| POST /api/vault/unlock | 17 | 3.1 s | 7.7 s | 17 | to investigate (the key derivation may be the point) |
| GET /api/glance | 107 | 231 ms | 5.4 s | 58 | measured 5 ms: it waited behind the other requests of the same process (the status poll's 330 ms from each open page); watch the log |
| GET /api/home | 59 | 275 ms | 1.5 s | 45 | faster: 50 ms warm, through the status's fixes. 113 ms while syncs write (2026-12-25): each chat's read stretches (`coverage.spans`) take 3 ms instead of 0.05 then; watch; 42 to 47 ms warm on 2026-12-26, 0.5 s on the first request after the data changed, 2.2 s once while a mend wrote |
| GET /api/list/chat/N (a chat's list, 2027-01-01) | 7 in an hour | 0.9 s | 2.1 s | 7 | faster: 820 ms to 76 ms, 1.3 s to 36 ms (on a copy of the user's data). The texts read in the page's pictures went through every file's projection first (903 ms): the projections' file (costly/, since archive 62) had no SQLite statistics, as `archive.optimize` read the archive's and the media's alone; it reads costly/'s now, at each serve start and mend |
| GET /api/data | 2 | 8.7 s | 11.7 s | 2 | faster: 9 s to about 1.7 s. The parts' sizes walked the data folder with a stat per file (5 s for the backup's 18,000 files, under load): now scandir, whose entries carry the size (1.3 s). Left: that walk, the media figures (0.2 s) and the caches (0.1 s); a size counted in the background would hide it, not yet worth it for a page opened rarely. 2027-01-01: 3.3 to 4.8 s again, media/ grown to 27,164 stored files (its walk 2.8 s): media/'s size is now media.sqlite's and the stored files' on this PC by the media's own record, through an index of them (`media_here`, archive 67: the table read past an inline file's bytes took 290 ms), within 0.07% of the walk |
| GET /api/statistics | 4 | 14 s | 26.8 s | 4 | fixed (2027-01-01, the first look on the real archive): the list of database files walked every level's subfolders for `*.sqlite`, media's files/ among them (27,000 stored files, 13.6 s): now each level's own files and, for costly and rebuildable, one level down (6 ms). Left: the status numbers' first count after a start (6.5 s, the status poll's row above) |
| POST /api/compare/recycle | 2 | 3.7 s | 6.4 s | 2 | to investigate (Windows' Recycle Bin call per file) |
| GET /api/chats/all | 6 | 732 ms | 1.6 s | 6 | 199 ms warm (2026-12-26): its queries 115 ms; each chat's source looked up anew (25 ms) is cached again per set of modules; watch |
| GET /api/compare/run | 21 | 191 ms | 602 ms | 9 | 3 ms warm (2026-12-26): slow only while a comparison wrote; watch |
| GET /chat/N | 2 | 1.5 s | 2.4 s | 2 | to investigate |
| GET /api/settings/health | 2 | 1.1 s | 1.3 s | 2 | faster: the checks run at once, so the page waits for the slowest, not their sum (about 0.35 s instead of 0.7 s warm). Confirmed slow, the rest: the Telegram check's TCP connection (0.3 s, the network), the vectors' count per model (0.25 to 0.35 s: 411,000 index entries); the first call after a start also lists the cards (vulkaninfo, 0.5 s, once per process) |
| GET /api/uninstall | 2 | 892 ms | 1.2 s | 2 | 5 ms warm (2026-12-26); watch |
| GET /all | 1 | 1.7 s | 1.7 s | 1 | 460 ms warm (2026-12-26), to improve: the day rail groups every message by local day (255 ms), files per day (127 ms), chats by their newest message (98 ms). Proposed: keep those counts until the archive changes (the status's change counters say when) |
| GET /api/settings | 2 | 844 ms | 980 ms | 2 | 48 ms warm (2026-12-26); watch |
| GET /api/list/all, /api/list/chat/N | 3 | 272 ms | 366 ms | 2 | 153 ms warm (2026-12-26), under load; watch |
| GET /api/modules/test | 5 | 161 ms | 271 ms | 2 | 3 ms warm (2026-12-26); watch |
| GET /api/serve/stop | 1 | 611 ms | 611 ms | 1 | to investigate |
| GET /compare | 1 | 442 ms | 442 ms | 1 | 19 ms warm (2026-12-26); watch |

## Background steps' own queries (2026-12-30)

Not requests, but they run between a step's batches, so their time adds to the step's.

| Query | Time | State |
| --- | --- | --- |
| Text in pictures: the pictures left to read (`OcrStep.pending`, every batch of 4) | 1.3 to 1.6 s from `media_text`, 1.7 to 3.1 s from the projections (D249), under a test run's load: a DISTINCT over 52,000 stored files, each with a lookup by its index | to improve: keep the list between batches and look again every few minutes, as the translation does (`REFRESH_SECONDS`), dropping what was kept meanwhile |

## Confirmed slow

What cannot be made faster, and why. None yet.
