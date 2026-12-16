# Requirements

## Goal

Extract messages from Telegram, **especially messages with a rich link preview**, keeping the preview's full data:
URL, site name, title, description, author, preview type, its photo or video, and the layout flags (large media,
media above the description, preview above the text).

## Settled

- Reads as a **user account** (MTProto through TDLib), not a bot: bots get no preview content and no history (D001).
- Python, standard library only, with TDLib through `ctypes` (D002, D003).
- **Sources: all chats** the account can see. **Primary: Saved Messages** ("Favourites"), which the user keeps as an
  archive (Q1). In TDLib it is the private chat with oneself (`getMe` → user id), split into topics
  (`savedMessagesTopic`: my notes, saved from a chat, author hidden) and tagged with reactions (`savedMessagesTag`).
  A saved message's `forward_info` keeps where it came from.
- **Mode: ongoing sync** (Q2), catching new messages, edits and deletions. Telegram keeps no edit history, so the
  archive keeps its own versions ([research](../60-research/10-TELEGRAM-API.md#edits-and-versions)).
- **Content: everything** (Q3): every message, its full TDLib JSON, and all media downloaded, link-preview media
  first. Storage: D005.
- Secrets and extracted data never leave the machine or enter git (CLAUDE.md §Secrets). Windows Hello protects
  TDLib's key; the archive is not encrypted (D007, D008, [key storage](../20-technical/20-KEY-STORAGE.md)).

## Two previews: short and detailed

"There are two previews: a short one and a detailed one" (2026-12-14); clarified: the detailed one is "a full
preview of the page in the Telegram UI", that is Instant View. An Edge snapshot is a separate, extra layer
(§Store everything). Archive both:
- **Short:** the `linkPreview` card: site, title, description, author, photo or video, and its layout (small or large
  media, `show_large_media`; media above the description; card above the text).
- **Detailed:** the Instant View page, when `linkPreview.instant_view_version > 0`, fetched with
  `getWebPageInstantView(url, only_local=false)`. It comes from Telegram's servers, so the site sees nothing. Its
  page blocks (`PageBlock`: paragraphs, headers, photos, videos, embeds, related articles) are stored as JSON and
  rendered by the viewer.

## Store everything possible locally

"I want to store everything possible locally" (2026-12-14): previews hold only a title, a description and an image,
and the pages behind them vanish. For each link, keep every layer we can get:

| Layer | How | Who sees the fetch |
| --- | --- | --- |
| Short preview and its media | the message's `linkPreview`; `downloadFile` | Telegram only |
| Instant View page and its media | `getWebPageInstantView`; `downloadFile` for its photos and videos | Telegram only |
| Raw HTML as served | `urllib` (standard library), with the response headers and the date | **The site** (our IP) |
| Rendered snapshot: DOM, PDF and a screenshot | headless Edge 159 (already installed): `--dump-dom`, `--print-to-pdf`, `--screenshot`, with its own empty profile so no cookies or logins leak | **The site** |
| Readable text | extracted from the IV or the DOM, for search, summaries and embeddings | — |

Pages are fetched once at archive time and kept with their fetch date; a later re-check may mark dead links but
never overwrites a snapshot. Videos hosted elsewhere (YouTube and the like) need a downloader such as yt-dlp: a new
dependency, later and only with a trust analysis.

### Social links first: x.com through fixupx.com (2026-12-14)

"We have links to x.com that could be downloaded, so save it right away; during sync replace it with
fixupx.com to generate a preview. Sometimes at the time of sync the original is already deleted, so preserve as
much as possible." For each x.com or twitter.com status link, **in the same sync pass, before anything slower**:

1. **Telegram preview of the mirror:** `getLinkPreview` on the same path at `https://fixupx.com/...`. Telegram's
   servers fetch it, so we contact nobody; FixupX's embed carries the tweet's text, images and video.
2. **The tweet itself:** FxTwitter's JSON API (`api.fxtwitter.com/status/<id>`): text, author, date, media URLs;
   then every image and video downloaded into the media store. **This contacts FxTwitter and Twitter's media
   servers from the user's IP.**
3. Later layers as for any link (Instant View, raw HTML, Edge snapshot).

The original message is **never edited** in Telegram: the raw record shows what the user actually saved; the mirror
preview is stored beside it (Q18, decided 2026-12-14). Mirrors are a setting, a map from
domain to mirror, so others can follow (instagram.com, tiktok.com, reddit.com and their fix-up services).

### Links that are already gone (2026-12-14)

"Fixup or any link could point to a deleted URL, so preserve as much as possible and mark that the link was
deleted." Every capture attempt for a link (mirror preview, FxTwitter, Instant View, raw HTML, Edge snapshot) is
recorded with its time and outcome: `ok`, `gone` (404 or 410, "tweet not found", "post deleted", an empty
preview where one existed before) or `error` (timeouts and the like, retried later). Nothing captured earlier is
ever dropped when a later attempt finds the link gone: the message's own Telegram preview, made when it was
sent, often outlives the page. The viewer marks such links "link deleted (checked on …)" and shows what survived.

## Later: summaries and vector search

"Later we will summarize and search using vector" (2026-12-14). Prepared now: each **block** gets one clean text
document (its messages, preview, Instant View and page text), the unit to summarize and embed. Search by meaning is
decided (D053): local embeddings first, vectors in SQLite's vec1, merged with full-text search.

## Choosing chats (2026-12-14)

- **`chats [TEXT]`** lists every chat: id, kind (saved, private, group, supergroup, channel, secret), the lists and
  Telegram folders it is in, title. **Cached** in `output/chats.json`, so listing needs no session and no
  fingerprint; `--refresh` asks Telegram again (the user: "have a cache locally so I won't need to recheck").
- **Per run:** `sync --chat <saved | id | @username | unique part of a title>`.
- **Standing selection** (proposed, Q15): a policy per chat in the overlay, `ignore` (default), `archive` or
  `clean`; `sync` without `--chat` covers every selected chat. Optionally, a Telegram chat folder (say "Archive")
  marks chats as selected, so the choice can be made in the Telegram app on any device.

## Per-chat policy: archive, or archive then clean up

"Ideally I want to export everything possible and then remove from Telegram. For some chats I want to clean up, for
others I want to preserve the original channel and just have an archive" (Q9, 2026-12-14). Each chat gets a policy:

| Policy | Sync | Telegram afterwards |
| --- | --- | --- |
| **mirror** (was `archive`) | everything, with versions and deletions | untouched |
| **archive** (was `clean`) | everything | messages deleted once verified and reviewed |
| `ignore` (default) | nothing | untouched |

**Cleanup is the only irreversible action in the project.** It touches **only messages the user sent**
(`sender_id` is the user; in Saved Messages that is every message), Q12. Rules:
- **A separate command**, never part of sync: `clean --chat <id>`. A dry run listing what it would delete is the
  default; deleting needs `--yes` after reviewing it.
- **Verified first, per message:** the newest version is in the archive, every media file is downloaded and its
  size matches, and the link layers (preview, Instant View, page snapshot) are stored or recorded as unavailable.
  Anything not verified is skipped and reported.
- **What can be deleted** comes from `getMessageProperties`: `can_be_deleted_only_for_self`,
  `can_be_deleted_for_all_users`. `deleteMessages(chat_id, ids, revoke)`; `revoke` is always true in supergroups
  and channels. Others' messages in a supergroup or channel cannot be deleted without admin rights: there, clean up
  means leaving the chat (`leaveChat`) after archiving, if wanted.
- **The archive records the deletion as ours** (`deleted_by = cleanup`, with the date), so the `updateDeleteMessages`
  that follows is not mistaken for a deletion made elsewhere.
- Batches with `FLOOD_WAIT` honoured.

Chat policies live in a config file at first; later the viewer can set them.

### Review by date range, marked in Telegram (2026-12-14)

"I want a date range for sync, and an option to mark synced messages with an icon like we have in favourites: we
export the first month, you highlight it with a ? mark, I review manually and compare, then you go again removing
messages." The workflow, one date range at a time:

1. **Sync a range:** `sync --chat saved --from 2026-01-01 --to 2026-01-31`.
2. **Mark:** each message of the range that is verified archived gets the review tag. In Saved Messages, reactions
   are private **tags** (`availableReactions.are_tags`), searchable in Telegram; the tag can be labelled
   ("archived") with `setSavedMessagesTagLabel` (Telegram Premium).
3. **Review:** the user filters by the tag in Telegram and compares with the viewer. **Removing the tag from a
   message in Telegram means "keep it"**: a veto.
4. **Clean:** `clean --chat saved --from … --to …` deletes only messages that still carry the review tag and pass
   verification again at that moment. Dry run first, `--yes` to delete.

**The tag is 👀** (Q14; configurable). **A 👀 the user puts by hand counts the same** as one the tool put: in Saved
Messages every reaction is the user's own, and `clean` does not care who tagged. A hand-tagged message that is not
archived yet fails verification and is skipped until a sync archives it.

**Double check before deleting** (Q14): right before each deletion batch, `clean` re-reads each message from Telegram
(`getMessage`) and requires: the tag is still there, `edit_date` and the content hash equal the newest archived
version (an edit made after archiving blocks the deletion until it is synced), and every media file of that version
is on disk with the expected size. Any mismatch skips the message and lists it.

Constraints:
- The tag emoji must be one Telegram offers (`getMessageAvailableReactions`).
- **Outside Saved Messages a reaction is seen by the other people in the chat** and may notify them, at the time of
  marking, and it stays if the user vetoes the deletion. In Saved Messages, including on forwarded copies, nobody
  else sees anything: the original in the source chat is not touched. Other chats: marking in the viewer by default,
  in Telegram only if switched on for that chat.
- Our own tag changes the message's `interaction_info`, not its content: it must not create a new message version
  in the raw layer (versions are keyed on content and `edit_date`).

## Blocks: several messages as one unit

The user often posts several messages that are one block of discussion (a forwarded thread, a link plus their own
comment). **Blocks are exported and rendered together** (2026-12-14). Telegram has no such marker besides albums, so
blocks are inferred, then correctable by hand.

Signals, strongest first (proposed, Q11):

| Signal | TDLib field | Strength |
| --- | --- | --- |
| Same album | `media_album_id` | Certain: Telegram's own grouping |
| Forwarded in one action | consecutive ids with the same `date` | Very strong |
| Manual merge or split in the viewer | our own table, never sent to Telegram | Overrides everything |
| Reply to a message of the block | `reply_to` | Strong |
| Same source and close original times | `forward_info.origin`, `forward_info.date`, `forward_info.source` | Strong: joins with the same forwarder within 5 minutes both ways (D107) |
| Own comment right after a forward | sender is the user, small gap | Medium |
| Small time gap | `date` within N minutes | Weak alone; N to be set |

Rules propose joins and splits per boundary between neighbouring messages; manual decisions live in the overlay
layer with when and how, never change the exported messages, and win over the rules forever: a manually separated
boundary is never joined again (D009, D010).

**In the viewer (D023):** every message has a handle on its right, a thin nub that grows on hover. Drag it onto
another message to join (before or after it, by the half you drop on); a block shows as one card with a numbered tab
per part on the right, which can be dragged to reorder, out to detach, or onto another message or block. The bar on
top drags the whole block; its ✂ breaks it into single messages. Shift+click on handles selects a range,
Ctrl+click one more; a small notice "4 messages selected" offers join, detach and clear, and dragging any selected
handle carries all of them. A block stands where it was dropped; members from elsewhere leave a placeholder line
that jumps to the block. Automatic groups (same second, same sender; or forwards one by one from one source, D107) show joined with dashed
handles and a ✂. Every
change can be undone (the notice, or Ctrl+Z).

## Self-destructing messages (Q23)

Telegram's API terms (1.4) forbid "preventing self-destructing content from disappearing". A view-once or timed
message (`self_destruct_type`), or one under a chat's auto-delete timer (`auto_delete_in` > 0), is archived as a
**placeholder only**: id, date, sender, what kind it was and which timer, without text, caption, media, links or
forward origin. The viewer shows "⏱ Self-destructing photo: its content is not archived". The user: "yes, keep a
placeholder" (2026-12-14).

## Open

- **Deleted messages:** keep them in the archive marked deleted (assumed), or remove them?
- **Order of the first sync:** Saved Messages first, then the other chats from newest to oldest (assumed).
