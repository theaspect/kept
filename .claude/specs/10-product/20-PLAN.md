# Plan

In order. Each phase ends with something the user can run.

| # | Phase | Delivers | Status |
| --- | --- | --- | --- |
| 1 | Build | `tdjson.dll` (TDLib 1.8.71) and `hello_key.dll` | done 2026-12-14 (`getOption version` → 1.8.71) |
| 2 | Login | `kept login`: API keys window, then phone, code, 2FA; vault under Windows Hello | done 2026-12-14: first production login (fingerprint, phone, code, 2FA) succeeded |
| 3 | Sync a chat | `sync --chat --from --to --skip --limit`: messages, versions, previews, media | done 2026-12-14; first real run: 7 messages, 7 files, 0 failed |
| 3b | Mark for review | the review tag on verified messages of a range (Saved Messages only, Q14) | — |
| 4 | Blocks | grouping rules, manual merge/split storage | — |
| 5 | Viewer | local web viewer on 127.0.0.1, **search first** (FTS5), then timeline, blocks, link library, versions | first cut done 2026-12-14 (D017): chats, timeline with dates and skip/limit, search, versions, media; blocks and link library to come |
| 6 | Pages | Instant View, raw HTML, headless-Edge snapshots, readable text | — |
| 7 | All chats and live sync | every chat ("in the future I want to sync all chats", 2026-12-14); updates while running; re-read of recent windows for edits; an "upsync" mode (Q19: incremental update from each chat's last synced point, or uploading back to Telegram) | incremental sync with a re-read window and per-chat settings built (D079, D080) |
| 8 | Cleanup | `clean` command for `clean`-policy chats: verify, dry run, delete, record | — |
| 8b | Static export | the viewer's pages written to files | — |
| 9 | Summaries and vectors | per-block summaries, embeddings, semantic search | needs decisions (model, store) |
