# Plan

The first plan, in order, each phase ending with something the user can run; brought up to date on 2027-01-01. Later
work was planned where it came up: the projections, the levels and the backup in
[45-TRANSLATION](45-TRANSLATION.md) (steps 0 to 6, all built by 2027-01-01), the rest in [30-TODO](30-TODO.md).

| # | Phase | Delivers | Status |
| --- | --- | --- | --- |
| 1 | Build | `tdjson.dll` (TDLib 1.8.71) and `hello_key.dll` | done 2026-12-14 (`getOption version` → 1.8.71) |
| 2 | Login | `kept login`: API keys window, then phone, code, 2FA; vault under Windows Hello | done 2026-12-14: first production login (fingerprint, phone, code, 2FA) succeeded |
| 3 | Sync a chat | `sync --chat --from --to --skip --limit`: messages, versions, previews, media | done 2026-12-14; first real run: 7 messages, 7 files, 0 failed |
| 3b | Mark for review | the review tag 👀 on verified messages of a range (Saved Messages only, Q14) | not built |
| 4 | Blocks | grouping rules, manual merge/split storage | done: rules per boundary (D010), copies joined (D028), manual blocks made by dragging (D023), groups across chats folded (D235, D253) |
| 5 | Viewer | local web viewer on 127.0.0.1, **search first** (FTS5), then timeline, blocks, link library, versions | done: chats, the Timeline, search by words and by meaning, blocks, versions, tags and filters, Settings, Jobs, the Doctor (D017 on); a link library of its own not built (the `has:link` and `site:` filters stand for it) |
| 6 | Pages | Instant View, raw HTML, headless-Edge snapshots, readable text | partly: Instant View and previews kept as projections (D018, D084, D252), articles' texts read and translated (D242); raw HTML and Edge snapshots not built |
| 7 | All chats and live sync | every chat; updates while running; re-read of recent windows for edits; an "upsync" mode (Q19: incremental, by Q87) | done: every chat in kept synced incrementally with a re-read window and per-chat settings (D079, D080), the background run (D133), three tracks in one session (D195); updates pushed by Telegram while running not built |
| 8 | Cleanup | delete from Telegram what is safely archived: verify, dry run, delete, record | the first kind built: Remove copies (D258), the copies of a primary chat's messages; a `clean` policy per chat not built |
| 8b | Static export | the viewer's pages written to files | not built |
| 9 | Summaries and vectors | per-block summaries, embeddings, semantic search | vectors and search by meaning done (D053, D204; in the costly level since D259); summaries not built |
| 10 | More sources | X exports, Telegram Desktop exports, pictures from folders | done (D115, D233, D231) |
| 11 | Reading what is in the files | text in pictures, descriptions, transcripts, translation, faces, linked videos | done (D090, D249, D250, D237, D144, D202) |
| 12 | Safety of the data | levels by what losing them costs, the other disk, backup | done (D254, D256, D257, D259, D260) |
