# Telegram API facts

Checked facts carry their source and date. Anything from memory is marked *unverified*.

## Routes to messages with link previews (checked 2026-12-14)

| Route | Preview data | Scope |
| --- | --- | --- |
| MTProto user client (TDLib, Telethon, GramJS, gotd…) | All: MTProto `webPage` (core.telegram.org/constructor/webPage), TDLib `linkPreview` | Every chat the account is in, full history |
| `t.me/s/<channel>` HTML | Site name, title, description, image | Public channels; pages back with `?before=<id>` |
| Bot API (10.5, 2026-11-22) | None: `Message.link_preview_options` only | Messages sent to the bot after it joined |
| Telegram Desktop export | None: `export_data_types.cpp` ignores `MTPDmessageMediaWebPage` | Only the URL survives, in `text_entities` |

## Link previews in TDLib (td_api.tl at tag v1.8.71)

- `messageText text:formattedText link_preview:linkPreview link_preview_options:linkPreviewOptions`.
- `linkPreview url display_url site_name title description:formattedText author type:LinkPreviewType
  has_large_media show_large_media show_media_above_description skip_confirmation show_above_text
  instant_view_version`.
- 41 `LinkPreviewType` constructors, for example `linkPreviewTypeArticle photo`, `linkPreviewTypeVideo video cover
  start_timestamp`, `linkPreviewTypeMessage`, `linkPreviewTypeStory`, `linkPreviewTypeUnsupported`.
- A message's own `link_preview` is of one link only, whatever the text holds: the others need `getLinkPreview`
  each (D084, seen in posts with several links, 2026-12-16).
- `getLinkPreview(text, options)` builds a preview for a URL; `getWebPageInstantView(url, only_local)` returns the
  Instant View page.
- MTProto equivalent: `webPagePending` means the server has not built the preview yet; TDLib presumably delivers it
  later as `updateMessageContent` (*unverified*).

### Checked on the real archive (2026-12-14)

- **Share trackers change the answer.** For an x.com post on fixupx.com, `getLinkPreview` with `?s=52&t=…` returned
  a still picture (Telegram's old cached preview of that exact URL), and the same link without the query returned
  the video. Other tracked links (fixupx, Instagram `?igsh=`) returned 404. So links are asked about clean.
- **Previews of `t.me/<channel>/<id>` links** returned 404 for both links tried. `getMessageLinkInfo(url)` is the
  route to the post itself (`messageLinkInfo is_public chat_id message_thread_id message media_timestamp
  for_album`; `message` is null when the account cannot see it). Whether it resolves a public username without
  joining, and how hard Telegram rate-limits that (`contacts.resolveUsername`), is *unverified* on this account.
- **Expired file references:** a file id from `getRemoteFile` has no source, so a download whose file reference
  expired fails with "File source is not found" (tdlib.log, `DownloadWaitFileReference`) and the request gets
  "400 File download has failed or was canceled". A file id from `getMessage` has the message as its source.
- **A file id saved in an earlier TDLib database names another file after a new login** (checked 2026-12-20): a
  group's small photo, downloaded by the id in its chat object saved five days and one login earlier, came back as
  someone else's picture, under the group's own photo `unique_id` in the archive. The answer's `remote.unique_id`
  tells: every download by a saved id is checked against it, and renewed by `getRemoteFile(remote.id)`.
- **FxEmbed (FixupX, FxTwitter) as the deleted-post test:** it builds an embed for any post that exists, so
  Telegram having no preview of the fixupx.com link means the post was deleted, or its account went private or was
  suspended (*unverified*: inferred from FxEmbed's purpose, not from its docs). Translation: FxEmbed's docs say
  appending a language code to the URL translates the post (docs.fxembed.com, read 2026-12-14); the exact form
  (`…/status/<id>/en`) and whether Telegram's preview carries the translation are *unverified*.
- **`getLinkPreview` error 500 "Request timeout exceeded"** after about 120 s (checked 2026-12-14, six Instagram
  links): Telegram's server waited for the site and gave up; the site does not answer Telegram's fetcher. The
  sync now settles a link that times out twice ("unavailable"), so it costs no more two-minute waits.
- **No answer at all within our 120 s** (seen 2026-12-17, one `getLinkPreview` on the real account): TDLib can
  also stay silent rather than send that error. Our client reports it as error 408 "... (timeout)", which the link
  rule above counts too. It used to be a Python `TimeoutError` that nothing caught, which ended the whole sync.
- **`td_receive` from two threads at once aborts the process** (seen 2026-12-17: the sync's close loop read updates
  while its download thread waited for a `downloadFile` answer; python.exe died in ucrtbase.dll with 0xc0000409,
  nothing in the log). Every wait in `tdjson.TdClient` (`request`, `receive`, `wait_for`) takes one turn at
  `td_receive` and hands over what it receives.
- **Instagram mirrors through `getLinkPreview`** (checked 2026-12-16 on the real account, one reel and one photo
  post, each link clean: the same path on each host, no query). What Telegram answered:

  | Host | Reel | Photo post | Text | Verdict |
  | --- | --- | --- | --- | --- |
  | instagram.com (the link itself) | 404 Not Found (1 s) | 500 "Request timeout exceeded" (120 s) | - | nothing |
  | **uuinstagram.com** (InstaFix, site name "InstaFix") | video, 91 s, 720x1280, 16 MB (4 s) | the full picture as an `image/jpeg` document, 2.1 MB, with a thumbnail (2 s) | title and caption (the post's 253 characters) | **works: the default (D086)** |
  | kkinstagram.com | the same video, 16 MB (15 s) | photo, 4 sizes (5 s) | none (no site name, title or description) | works, media only: a commented example in settings.example.toml |
  | vxinstagram.com (InstagramEmbed) | 404 (1 s), with or without the closing slash | 404 (1 s) | - | nothing for Telegram |
  | instagramez.com | 404 (1 s) | 404 (1 s) | - | nothing |
  | ddinstagram.com (InstaFix's first host) | 500 timeout (120 s) | 500 timeout (120 s) | - | nothing (gone) |

  uuinstagram and kkinstagram served the same video file (same size), so either gives the same media; uuinstagram
  adds the text. Instagram's share tag changes its name: `?igsh=` before, `?bqrl=` and `?fqnt=` on links shared in
  December 2026; the clean link is what is asked about. Not tried: InstaFix-Revived's own hosts, eeinstagram.
- **Thread Reader links** (checked 2026-12-16 on the real archive, read-only): of 15 messages linking to
  threadreaderapp.com, 10 came with Telegram's own preview (type Photo: a picture, the title, and a description
  that is the start of the first post, cut by the site itself), 3 were asked about by kept and answered, 2 not asked
  yet; none has an Instant View. FxEmbed answers a post by its number alone: `api.fxtwitter.com/i/status/20` gave the
  whole post with its author, and `fixupx.com/i/status/20` its embed page to a Telegram-like fetcher (checked
  2026-12-16 with X's first public post, nothing of the archive sent). So a Thread Reader page's thread comes from
  FxEmbed (D097).
- **A chat's first message** (checked 2026-12-16 on Saved Messages, dates and ids only): `getChatHistory` with
  `from_message_id` 1 << 20 (message #1, which no chat need have), `offset` -2, `limit` 2 returns the two oldest
  messages (newest first); `offset` -1 with `limit` 1, or `from_message_id` 1, returns the *newest* message instead
  (asking for the missing message itself falls back to the latest). Used once per sync reading history no run read,
  for the bar's share by time (sync.first_message_date). Ids are no measure there: Saved Messages' and private chats'
  ids are the account's, not the chat's.
- **Instant View templates** (checked 2026-12-16): made on instantview.telegram.org in Telegram's own rules language
  (docs: /docs, checklist: /checklist), signed in with a Telegram account, one per site; approved ones apply to every
  link of the site. An unapproved template works through `https://t.me/iv?url=<page>&rhash=<template's hash>`: the
  site's own page says those who open such a link "will see an Instant View page built using your template". Our
  Thread Reader template renders in the editor (text, pictures, video). Editing a template keeps its rhash (the
  Thread Reader one stayed `18b43263d5276e` through a dozen edits). One picture the article cannot fetch (an
  author's dead avatar, 404) leaves the page with no Instant View (NO_MEDIA_FOUND). Through TDLib (checked
  2026-12-16 with the user's session, two public threads): `getLinkPreview` on the t.me/iv link gives a
  `linkPreviewTypePhoto` with the template's site name and `instant_view_version` 1, its `url` the t.me/iv link
  (rhash first); `getWebPageInstantView` on that link returns the whole page (`is_full`, `blocks`: Title,
  AuthorDate, Paragraph, Photo, Video, BlockQuote; 53 blocks with 25 photos for one, 9 with 2 videos for the other),
  while on the page's own address it is a 404. How we make them, and the errors met:
  resources/instant-view/README.md (D098).
- **Proxies in TDLib 1.8.71** (checked 2026-12-15 against td_api.tl): `addProxy proxy:proxy enable:Bool
  comment:string = AddedProxy`, with `proxy server:string port:int32 type:ProxyType` (`proxyTypeSocks5 username
  password`, `proxyTypeHttp username password http_only`, `proxyTypeMtproto secret`, and a new `proxyTypeWeb path
  secret`); `getProxies`, `enableProxy proxy_id`, `disableProxy`, `editProxy`, `pingProxy proxy`, `testProxy proxy
  dc_id timeout`; all can be called before authorization. Older docs show `addProxy server port enable type`: not
  this version.
- **Link previews are rebuilt with new file ids** (*unverified*, inferred 2026-12-15): 59 link-preview files
  were missing from `getMessage`'s answer at download time although the posts still exist on X; the message's
  content hash includes file unique ids, so a rebuilt preview reads as a new version. Whether Telegram rebuilds
  previews on a schedule, when the page changes, or when someone shares the link again is not known; the next sync
  (D054) will show whether the fresh message carries new copies or a preview without media.
- **`FILE_DOWNLOAD_LIMIT`** appears thousands of times in tdlib.log during big runs; TDLib retries those itself and
  the downloads complete (*meaning unverified*: probably the per-account download rate limit).

## Instant View versions and looking again (checked 2026-12-17 in TDLib's source, third_party/td)

- `webPageInstantView.version` and `linkPreview.instant_view_version` are the page's **format** (1 or 2), not a
  revision of its content (td_api.tl). Nothing in td_api tells that an article changed.
- `getWebPageInstantView(url, only_local=false)` always asks the server (WebPagesManager.cpp,
  `load_web_page_instant_view`): `messages.getWebPage(url, hash)`, with the page's hash when TDLib holds the full
  Instant View, so an unchanged page is answered as not modified. Looking again costs one light request; the hash
  stays inside TDLib.
- A telegra.ph article's Instant View is complete (`is_full` true on all 28 in the archive, 2026-12-17);
  `telegra.ph/file/...` links are pictures, previewed as `linkPreviewTypePhoto` with no Instant View.

## Rich messages (checked 2026-12-23 in td_api.tl at b04fce4, and the user's archive)

- **Checked (schema):** `messageRichMessage message:richMessage` is a message content: `richMessage blocks:vector<PageBlock>
  is_rtl:Bool is_full:Bool`, the same `PageBlock`s as an Instant View page. With `is_full` false the object holds
  only the start; `getFullRichMessage chat_id message_id` returns the whole `RichMessage`. Users send them as
  `inputMessageRichMessage` (blocks; Markdown or HTML for bots only).
- **Checked (archive):** 6 rich messages arrived through `getChatHistory` in December 2026, all with `is_full` true,
  with paragraph, divider, photo and block quote blocks; a photo block's file was found and downloaded as any other.
- **Unverified:** when Telegram sends a rich message's start only (a long one, presumably), and whether a forward
  keeps the whole.

## Message addresses (checked 2026-12-23 on the user's archive and td_api.tl at b04fce4)

- t.me/c/<supergroup id>/<message id >> 20> opens a post for the chat's members, public or private chat;
  t.me/<username>/<number> opens it for anyone, in a chat with a public username only.
- Telegram's "Copy link" on an album gives its first message's number (the one with the caption): 1545 for an album
  of 1545-1547.
- A chat's username is not on the chat object: `getSupergroup` gives `usernames.active_usernames` (offline for a
  user, per td_api.tl).

## Text entity offsets are UTF-16 (checked 2026-12-14 with the built tdjson.dll)

`getTextEntities("see https://example.com 🙂 @durov")` returned the mention at offset **27**, length 6. In Python
code points it starts at 26: the emoji is one code point but two UTF-16 units. Convert offsets through
`text.encode("utf-16-le")` (2 bytes per unit) before slicing.

## Edits and versions (checked 2026-12-14 against td_api.tl v1.8.71)

**Telegram has no message versions.** The server keeps only the current content of each message.
- `message.edit_date`: the time of the **last** edit (0 if never edited). No counter, no earlier versions.
- Live updates while connected: `updateMessageContent` (new content) and `updateMessageEdited` (new `edit_date`,
  `reply_markup`); deletions: `updateDeleteMessages`.
- **The only edit history:** `getChatEventLog`, "service actions … in the last 48 hours. Available only in
  supergroups and channels" (td_api.tl), with `chatEventMessageEdited old_message new_message`. It needs
  administrator rights (*unverified* for TDLib; true for MTProto `channels.getAdminLog`).
- Some changes leave `edit_date` alone: view counts, reactions, forwards (`interaction_info`), and a preview filled in
  after sending.
- MTProto's `pts`/`qts`/`seq` are sequence numbers for the update stream (to fetch missed updates with
  `getDifference`), not per-message versions. TDLib handles them internally.

**Consequence for a sync:** keep our own version history. Store each message with its `edit_date` and a hash of its
content; when either changes on re-read or update, store the new state as a new version. Edits made while the tool
was off are caught only by re-reading.

## Editing: which messages can be edited (checked 2026-12-26 in TDLib's source at v1.8.71, third_party/td)

`MessagesManager::can_edit_message` (MessagesManager.cpp) decides; TDLib reports it per message as
`messageProperties.can_be_edited` (`getMessageProperties`).

- Never: a forward, a message not sent yet, one sent through another user's inline bot, one with a reply keyboard
  (not an inline one), a paid suggested post, a secret chat's.
- Saved Messages: any time (no time limit in your own chat).
- A private chat or a basic group: only your own messages, within the time limit.
- A supergroup: only your own; no time limit if you may pin messages there (`can_pin_messages`: an admin's right, or
  the members' default `chat.permissions`), else the time limit.
- A channel: with the right to edit messages, any post, also another admin's, with no time limit; with only the right
  to post, your own posts within the time limit.
- The time limit: the option `edit_time_limit`, from the server's config (ConfigManager.cpp); TDLib's default when it
  has none is 2 days (172,800 s), counted from the message's date (5 minutes more while an edit is under way).
- Kinds with something to edit (`is_editable_message_content`, MessageContentType.cpp): text, animation, audio,
  document, game, paid media, photo, rich text, to-do list, video, voice note, widget. A live location and an open poll
  have their own "edits" (stop, close); a sticker, video note, contact, location, dice, story and every service
  message cannot be edited.
- Checked on the first relink run (2026-12-27): `getMessage` answers `404 Not Found` for a message no longer in a
  channel whose other messages it returns; the archive records it as deleted (D230).
- Unverified: the server's `edit_time_limit` on this account (TDLib's default is assumed, D228); whether `is_outgoing`
  is set on posts you made in a channel you run (assumed, as the archive marks them).

## API Terms of Service (core.telegram.org/api/terms, read 2026-12-14)

- §2.3: "the title of your app must not include the word 'Telegram'", except when preceded by "Unofficial".
- §2.4: the official Telegram logo must not be used; the brand and logo are registered trademarks.
- §2.2: users must be told the app uses the Telegram API; prominently in store descriptions.
- §1.4: interfering with basic functionality is prohibited, including "preventing self-destructing content from
  disappearing". Archiving and storage are otherwise not addressed; nothing on licensing.
