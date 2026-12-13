# Questions

Newest on top. Numbers are unique across the whole project's conversations.

| # | Date | Question | Answer | Led to |
| --- | --- | --- | --- | --- |
| — | 2026-12-14 | Blocks: "if a message isn't grouped, don't show the handle fully, just a tiny nub, and extend on hover" | A single message shows a thin nub at its right edge that grows into the full handle on hover; grouped messages show their tab handles in full | PLAN phase 4 |
| — | 2026-12-14 | Blocks: "multiselect both on the messages and on dragging out multiple messages", "or dragging out multiple messages to another group", "shift+click", "a notification that 4 messages selected" | Proposed: Shift+click on handles selects a range, Ctrl+click toggles one; a small notice "4 messages selected" ("add small message somewhere": a compact toast, not a bar) with join, detach and clear; dragging any selected handle carries all of them | PLAN phase 4 |
| Q27 | 2026-12-14 | Rule-made blocks (same album, forwarded in one action): shown already joined with a dashed handle meaning "proposed" (D010), or only as suggestions to accept? | open | D010 |
| Q26 | 2026-12-14 | Blocks across chats, or within one chat only for now? | open | — |
| Q25 | 2026-12-14 | Non-neighbours (Monday's message dropped onto Friday's): where does the block stand, at its earliest message or where it was dropped; and what stays at the other places: nothing, or a thin "moved into the block of Fri 12:03" line? | open | supersedes D010's limit |
| Q24 | 2026-12-14 | The drag model is an ordered member list, which D010 rejected for boundaries: replace D010 for manual blocks (rules keep proposing per boundary, a manual block wins over them)? | open | D010 |
| — | 2026-12-14 | "Chain messages: a handle on the right to drag onto another message; joined ones render as one big message with the parts' handles like tabs on the right; reorder, detach by dragging out, drag to another message; the top handle drags the whole block" | Design proposed; Q24-Q27 | PLAN phase 4 |
| Q23 | 2026-12-14 | Self-destructing messages (view-once media, timers): skip them, as Telegram's API terms §1.4 require, or store them anyway for private use? | "Keep a placeholder" | D021 |
| Q22 | 2026-12-14 | "Is it allowed to name it telegram sync?" API terms §2.3: no "Telegram" in an app's title unless preceded by "Unofficial". Rename (a new name), or "Unofficial Telegram Sync"? | "Rename to tg-sync" | D022 |
| Q21 | 2026-12-14 | "Propose a license": Apache-2.0 (recommended: patent grant, no trademark rights, same as OpenSSL), MIT, or GPL-3.0? | open | — |
| — | 2026-12-14 | "Has link, twitter (x, fixup, twitter, fxtwitter), youtube with different urls"; "have a broken link too" | Links section: has link, preview, Instant View, Twitter/X with mirrors, YouTube on any host, broken link | tags.py |
| — | 2026-12-14 | "Generated tags with quick filter: video, photo, source channel incl. written directly, deleted, error, pending; later my own tags" | Left sidebar with counts; ?tags= narrows timeline and rail, all must match | tags.py |
| — | 2026-12-14 | "When you render a date range both options should be optional; also a count range like SQL skip/limit" | Both dates optional in sync and viewer; `--skip/--limit` and `?skip=&limit=` count newest first | D017 |
| — | 2026-12-14 | "Fixup or any link could point to a deleted URL: preserve as much as possible and mark that the link was deleted" | Capture outcomes recorded per attempt; "link deleted" mark; nothing dropped | REQUIREMENTS §Links that are already gone |
| — | 2026-12-14 | "Re-use the fingerprint for login to the local site", "for later", "don't do it now" | TODO | 30-TODO |
| Q20 | 2026-12-14 | Password-protect the archive: which threat (other users, stolen laptop, copies)? EFS, BitLocker or SQLCipher? | open | 30-TODO |
| — | 2026-12-14 | "I don't see marks for deletion: is it a separate step?" | Yes: `mark`, phase 3b, not built yet; channels: viewer marks by default | PLAN 3b |
| — | 2026-12-14 | "Load the user info and cache"; "should have a user icon too" | Names cached (`users`); avatars for forward origins next | people.py |
| — | 2026-12-14 | "Instant View available, what does it mean?"; "if preview is available but not loaded, load it too"; "config file with url and preview generator" | Captures during sync; configurable mirrors | D018 |
| — | 2026-12-14 | "Have it one column with autoscroll"; "side line quick scroll by date like Time Machine; latest down, read top-down"; "the filter form is not needed with the side bar" | One column, both-way scrolling, date rail; form removed from chat pages | D017 |
| Q19 | 2026-12-14 | "Upsync": (a) an incremental update from each chat's last synced point up to now, or (b) uploading archived messages back to Telegram? | open | PLAN phase 7 |
| — | 2026-12-14 | "In the future I want to sync all chats and have a mode to upsync" | Planned in phase 7 | PLAN |
| — | 2026-12-14 | "Can we throttle file download too?"; "keep parallel downloads, 1 by default" | Speed cap via parts, pause between files, run budget; parallel_downloads = 1 | D016 |
| — | 2026-12-14 | "Save the phone in the vault next to the app key?"; "are they different entities?"; "are app id and hash public?" | Different entities (app vs account); app keys give no account access; postponed: "don't store phone for now, revert, write a TODO" | 30-TODO |
| Q18 | 2026-12-14 | x.com links: keep the original message unchanged and store the fixupx preview beside it, or also edit the message in Telegram to the fixupx link? | "Yes, keep it": the original stays; the mirror preview is stored beside it | REQUIREMENTS §Social links first |
| — | 2026-12-14 | "x.com links could be downloaded, so save right away; during sync replace with fixupx.com to generate a preview; preserve as much as possible" | Social links archived first: mirror preview via Telegram, tweet JSON and media via FxTwitter | REQUIREMENTS §Social links first |
| — | 2026-12-14 | "Don't forget to have a detailed log in the file for analysis" | logs/telegram-sync.log, secrets masked; payloads optional | D014 |
| — | 2026-12-14 | Login failed: "TDLib error 400: Unexpected setTdlibParameters" | Bug: state handled twice; fixed (updates only) | session.py |
| — | 2026-12-14 | Q16 "1 db, overlay is integral part"; Q17 "hybrid with ability to move out or move in at my will"; cut-off by size and by file type, videos external right away | One database; manual moves logged, never undone | D009, D013 |
| Q17 | 2026-12-14 | Media: hybrid, all in SQLite, or all files? | Hybrid, by size or type; manual moves | D013 |
| Q16 | 2026-12-14 | One database or two? | One; overlay tables inside | D009 |
| Q15 | 2026-12-14 | Standing chat selection: policies set by command in the overlay, a Telegram folder (e.g. "Archive") as the selection, or both? | open | REQUIREMENTS §Choosing chats |
| — | 2026-12-14 | "How to choose which channel to sync?"; "for chats have a cache locally so I won't need to recheck again" | `chats` command with a local cache; `--chat` per run | REQUIREMENTS §Choosing chats |
| — | 2026-12-14 | "Make it login to prod by default" | Production default, `--test` for test servers | D012 |
| — | 2026-12-14 | Answers: Q12 "I will only archive my chats, so only my messages"; Q13 "postpone, my chats are unprotected"; blocks "I will definitely have interlinked messages, but for now let's see"; Q14 "eyes are good, but before deletion double check"; "it must be possible to put the same mark manually"; did not follow the "public reaction" point | `clean` deletes only the user's own messages; 👀 tag; re-check against Telegram right before deleting; a manual 👀 counts like ours | REQUIREMENTS §Per-chat policy, §Review by date range |
| Q14 | 2026-12-14 | Review tag: which emoji ("❓" is not a Telegram reaction; 🤔 or 👀 are), and in chats other than Saved Messages, where reactions are public, mark only in the viewer? | 👀; the second half re-explained (a reaction in a chat with others is seen by them and may notify them) | REQUIREMENTS §Review by date range |
| — | 2026-12-14 | "Date range for sync; mark synced messages with an icon like in favourites; export the first month, highlight with ?, I review and compare, then you remove" | Range → tag → review (untag = keep) → clean tagged and verified | REQUIREMENTS §Review by date range |
| — | 2026-12-14 | "Is it possible to show me a UI so I put keys which will be stored in the Windows wallet securely under fingerprint?" | tkinter window; API keys sealed under the Hello key in Credential Manager; no `.env` | D011 |
| — | 2026-12-14 | (Labelled Q10, about blocks, Q11) "Yes, propose merging, but if unmerged manually don't touch it, so you have to record decisions, when and how; manual will take precedence" | Boundary decisions with provenance | D010 |
| — | 2026-12-14 | "Corrections are stored in the archive itself, yes, and it should not change original exported messages; it will be a metadata layer over" | Raw append-only, derived rebuildable, overlay in its own file | D009 |
| Q13 | 2026-12-14 | Chats where the other side turned on content protection (`has_protected_content`, "can't be saved locally"): skip their media and keep text only, or skip them entirely? | Postponed: the user's chats are unprotected. Until decided, protected messages are skipped and reported | — |
| Q12 | 2026-12-14 | In `clean` chats: delete only for yourself, or for everyone where Telegram allows (in a private chat that removes them from the other person's Telegram too)? | "Only my messages": `clean` touches only messages the user sent; for-me-only vs for-everyone still default for-me-only | REQUIREMENTS §Per-chat policy |
| — | 2026-12-14 | Q8 again: "let's start with web with search"; Q9: "export everything possible and then remove from Telegram; for some chats clean up, for others preserve the original and just have an archive"; Q10: "everything possible" | Viewer with search first; per-chat policy `archive`/`clean`; every page layer | REQUIREMENTS §Per-chat policy, §Store everything; PLAN |
| — | 2026-12-14 | "Later we will summarize and search using vector" | Per-block text documents prepared; model and store undecided | REQUIREMENTS §Later, PLAN phase 9 |
| — | 2026-12-14 | Answer to Q10 (and Q9 b): "pages vanish over time, that's exactly the reason"; "I want to store everything possible locally" | Archive every layer: IV, raw HTML, headless-Edge snapshot, text | REQUIREMENTS §Store everything |
| — | 2026-12-14 | "Note that there are two previews: a short one and detailed" | Read as the preview card plus Instant View; both archived | REQUIREMENTS §Two previews |
| — | 2026-12-14 | Answer to Q8 and Q11: "yes, looks good with A and B, we can start with A" | Read as: blocks as proposed with manual merge/split (Q11); viewer and static export, viewer first (Q8). Gap for blocks not given: default 5 minutes, configurable | REQUIREMENTS §Blocks, ARCHITECTURE |
| Q11 | 2026-12-14 | How are blocks usually made: several messages forwarded at once, a forward followed by your comment, or several messages typed in a row? What gap still counts as one block? Manual merge/split in the viewer wanted? | "Yes" (see the row above) | REQUIREMENTS §Blocks |
| — | 2026-12-14 | "Sometimes I put several messages which are effectively a single block of discussion; they should be exported together" | Requirement added | REQUIREMENTS §Blocks |
| Q10 | 2026-12-14 | Also save the linked pages (Instant View or the page itself)? Fetching tells those sites what is archived | "Everything possible" | REQUIREMENTS §Store everything |
| Q9 | 2026-12-14 | "What to do with exported messages": clean up Telegram after archiving, or uses of the archive? | Both: per-chat policy (see the row above) | REQUIREMENTS §Per-chat policy |
| Q8 | 2026-12-14 | Reading the archive: local web viewer, static HTML, Obsidian/Markdown, or a mix? Proposed: one HTML renderer, viewer plus static export | Viewer and static export; viewer first | ARCHITECTURE |
| Q7 | 2026-12-14 | Earlier "we have winsdk locally": the Windows SDK (installed: 10.0.22621, 10.0.26100), or the Python `winsdk` package (not installed)? | "Windows SDK and Visual Studio, Python should be available too" | D008 |
| Q6 | 2026-12-14 | Archive encryption: app-level AES-GCM through Windows CNG, EFS on the folders, or BitLocker only? | "Key should be protected, archive do not. It's not that secure" | D007 |
| Q5 | 2026-12-14 | Master key wrapped by Windows Hello (fingerprint at every start) plus a one-time recovery code; spike route A (ncrypt via ctypes) first? | Hello for TDLib's key only; no recovery code (follows from Q6) | D007 |
| — | 2026-12-14 | "Without it, a new PC, a Hello reset or a cleared TPM loses the archive for good. Explain" | The Hello key never leaves the TPM; only the recovery code could unwrap the master key elsewhere | led to Q6's answer |
| — | 2026-12-14 | "Let's think how to store the key securely, ideally a fingerprint from the Windows wallet" | Proposal written | [KEY-STORAGE](../20-technical/20-KEY-STORAGE.md) |
| Q4 | 2026-12-14 | Approve the dependency set now or wait until 2026-12-16? | "Approve all": approved now, before the two-week rule allowed | ALLOWLIST, D004 |
| Q3 | 2026-12-14 | Output format? Download preview media? | "Everything and especially rich preview" | D005 |
| Q2 | 2026-12-14 | One-off export or ongoing sync? | Ongoing | REQUIREMENTS, D005 |
| Q1 | 2026-12-14 | Sources? | All; primary is Saved Messages ("favourites"), used as an archive | REQUIREMENTS |
| — | 2026-12-14 | "Does Telegram have a concept of message version?" | No; see research §Edits and versions | ARCHITECTURE §Flow step 6 |
| — | 2026-12-14 | "Initialize the repo" and "initialize Claude setup" | `git init`, `.gitignore`, this `.claude/` | — |
| — | 2026-12-14 | Python or another language? | Python + TDLib | D002, D003 |
