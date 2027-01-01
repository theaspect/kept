# Data model: sources are adapters, the archive is neutral

**Status: draft (D060, Q62-Q64, 2026-12-15).** Written for readers outside the project too: it is meant to be
public and extendable (Q64), so a new source, capturer or enricher can be added from these pages. The user: "we should generalize the data model so TDLib will be just an
implementation, not the base". Nothing here is built yet; today's tables are Telegram-shaped (the end of this file
maps them).

## Principles

1. **Three layers, as today, now for every source.**
   - **Raw:** what a source gave, verbatim and append-only (TDLib's JSON, a WhatsApp export line, an email's bytes,
     a tweet's JSON). Owned by the source's adapter; the only layer a re-import or a new model cannot recreate.
   - **Neutral:** the same content in one shape for every source (containers, items, versions, attachments, links,
     people). **Derived from the raw layer by the adapter's normalizer**, so it can be rebuilt when the model or a
     normalizer changes.
   - **Overlay:** the user's own decisions (blocks, tags, view choices, shares, identity merges, settings),
     append-only and undoable; it refers to neutral ids, which never change (below).
2. **Everything downstream reads only the neutral layer:** search, tags and filters, the timeline, enrichers (OCR,
   speech, embeddings, captions), the command line, and the common parts of the viewer's cards. Only the adapter, and its card
   renderer for what is unique to the source, knows its raw format.
3. **Stable ids.** Each container and item gets an integer id once, recorded in a registry that rebuilds never touch:
   `(source, container external id)` and `(container, item external id)` map to the same ids forever. The overlay,
   viewer links and the command line's answers use these ids.
4. **Text is extracted into documents, and documents are what gets indexed** (full text, vectors) and annotated.

**Where each layer lives (D066):** raw and overlay in `archive.sqlite` (backed up), static media in `media.sqlite`
and files beside it, derived (the neutral layer included, as it is rebuildable) in `derived.sqlite`.

## The neutral layer

| Table | Holds | Key fields |
| --- | --- | --- |
| `sources` | one account or import; **any number per kind** (two Telegram accounts, several mailboxes) | `source_id` (`telegram:<user id>`, `whatsapp:<export name>`, `x:<handle>`, `toggl:<workspace>`, `mail:<address>`), `kind` (the adapter), `title`, `added_at` |
| `containers` | a chat, channel, mailbox folder, X timeline / likes / bookmarks, Toggl project | `container_id` (stable), `source_id`, `external_id`, `kind`, `title`, `picture` (sha256) |
| `items` | a message, post, email, time entry, note, picture or video (a file source) | `item_id` (stable), `container_id`, `external_id`, `kind`, `time` (**may be empty**), `time_source` (sent, exif, file, guessed, none), `end_time` (Toggl), `author` (identity, may be empty), `is_own`, `reply_to`, `quotes`, `forwarded_from`, `thread_key`, `group_key` (an album, a batch, a folder's group) |
| `item_versions` | each distinct content | `item_id`, `version_no`, `captured_at`, `edited_at`, `content_hash`, `text`, `spans` (neutral rich text, below), `raw_ref` (the raw row it came from) |
| `item_states` | changing numbers: views, reactions, pinned, unread | `item_id`, `captured_at`, `state` (JSON) |
| `item_events` | deleted, deleted by cleanup, restored | `item_id`, `event`, `at`, `details` |
| `attachments` | files of an item version: **any number, of any kinds** (below) | `item_id`, `key` (the adapter's stable file id), `position`, `role` (photo, video, voice, audio, document, sticker, preview.photo...), `parent` (the attachment it sits in, if any), `mime`, `size`, `status` (pending, stored, failed, gone), `sha256` → media, `adapter_ref` (JSON: TDLib file ids, a mail part, a zip path) |
| `links`, `item_links` | each URL once, and where it appears: **any number of links per item** | `url_id`, canonical `url`; `item_id`, `url_id`, `position`, `as_written`, `shown_preview` (the link the source previewed, if any) |
| `captures` | what was learned about a URL (a page, a preview, a post behind it), **per URL, not per message** | `url_id`, `kind`, `capturer@version`, `status`, `detail`, `raw`; `item_id` only for captures tied to one item |
| `identities`, `people` | an account in a source (user id, phone, email, handle), and the person behind several | `identity_id`, `source_id`, `external_id`, `name`; `person_id` (merges proposed by matching, confirmed in the overlay) |
| `media`, `media_info` | the content-addressed file store (unchanged) | `sha256` |

**Attachments, any number of any kind** (the user, 2026-12-15: "all entries could have an arbitrary count of
attachments of different types"). Nothing assumes one file per item: an email carries five documents and two
pictures, a Telegram message a photo plus its link preview's photo and video, an X post four pictures, a WhatsApp
message one file, a Toggl entry none. Each attachment has its `position` in the item and its `role`; the list of roles
is open (a new source adds its own). An attachment can sit inside another (`parent`): a file in a zip sent by mail, a
preview's picture inside its link preview. Albums stay one item per Telegram message, joined by `group_key`. Every
step on files (download, OCR, frames, transcripts, descriptions) works per attachment, so an item's documents and
annotations come from each of its files.

**Media without messages** (the user, 2026-12-15: "later just images that could be grouped, and videos; it could
be that no date will be there"). A file source (a folder, a phone dump, a Takeout album) has items that are
pictures and videos with no text: one item per file, or one item holding a group of files (an album, a burst, a
folder chosen as a group), each file an attachment. **Time is optional:** `time` comes from the source when it has
one (a message's date), else from the file (EXIF, the video's creation time), else the file's own date, else none;
`time_source` says which, so the timeline can place guessed dates apart and show undated items in their own place
(by folder, or by name) instead of at 1970. Everything downstream copes with an item without time, author or text:
its documents come from its files (text read, a description, a transcript).

**Links, any number per item** (the user, 2026-12-15: "one message could have more than one link"). Every link
of an item is a row of `item_links` in the order it appears, and is captured on its own (its page, its preview, the
post behind it), once per URL for the whole archive. The source's own preview belongs to one of them
(`shown_preview`: Telegram previews one link of a message, X shows one card); the others get theirs from capturers.
The viewer shows every link's capture, the shown one first.

**Neutral rich text:** `text` plus `spans` `[{start, end, type, url?}]` in Python string positions (code points),
types `bold italic code pre link mention hashtag quote spoiler...`. Adapters convert their own: TDLib's entities count
UTF-16 units; WhatsApp's `*bold*` and mail's HTML are parsed.

## Documents, the index and annotations

| Table | Holds |
| --- | --- |
| `documents` | one text worth indexing: `kind` (item_text, link_page, preview, picture_text, video_text, transcript, picture_description, summary, attachment_text), `subject` (an item, a file by sha256, a URL), `engine@version`, `language`, `text`, `made_at`. Today's `media_text` and `media_speech` become documents |
| `passages` + vectors | a long document cut in ~400-word passages, each with its vector (vec1, D053); every passage leads back to its document and from there to the items that hold it |
| full-text index | FTS5 over documents (and trigram, stemming later) |
| `annotations` | something said about an item, document, file, URL or person: `kind` (tag, summary, caption, entity, topic, language, relation), `value`, `origin` (`user`, `rule`, `source`, `model:<name>@<version>`), `confidence`, `status` (suggested, accepted, rejected), `at`. The user's own tags are annotations with origin `user` (the overlay's log); hashtags, X hashtags, Toggl tags and mail labels have origin `source`; a model's suggestions stay `suggested` until accepted |

## Resources and their projections (D236, Q283-Q284)

The user (2026-12-29): "что есть сообщение запись у этой записи есть разные проекции которые разные сапплаеры
энричат", "что-то типа ресурса или записи и проекций". The documents and annotations above are two kinds of one
thing, now named and built once:

- **A resource** is what has an identity and a content: an **item** (its versions are its history), a **file** (its
  SHA-256), a **page** (its canonical URL), a **text** (the hash of its words: an item's text, a picture's text, an
  article). Resources hold each other: an item holds files and links, a file shows a text, a page has an article.
- **A projection** is what a producer made of a resource: `(resource, kind, language) → value`, by `producer` at its
  `version`, with a `status` (ok, unavailable: the producer has none and is not asked again, error: asked again a day
  later) and when. A file's `ocr` text, a file's `speech`, a page's `preview`, a text's `translation` into Russian, a
  text's `embedding`. A projection's text is itself a text resource, so projections chain: a picture, its text, that
  text's translation, its vector. This is the runner's dataflow (40-RUNNER): a producer accepts one kind of resource
  and makes one kind of projection.
- **Strength:** the producers of one kind are ranked. A producer leaves a resource alone when it already has a
  projection of that kind and language, `ok`, from a producer at least as strong (the user: "нет необходимости делать
  перевод локальным если есть более мощная проекция… если более мощная есть более простую можно пропустить"). A
  stronger producer still comes after a weaker one, and both are kept. A stronger one's `unavailable` or `error` does
  not count: the weaker one goes on.
- **Once per resource, not per item:** a projection belongs to its resource, so the same post in five chats, or one
  article linked from ten messages, is translated once; an item's projections are those of the resources it holds.
- **Where:** `costly/projections.sqlite`, attached to the archive as `costly` (archive 62, D254; Q284's "in the
  archive, backed up" until then): a projection can be made again, but at hours of the graphics card each, so losing
  them costs more than a backup holds, yet less than the archive. A lost file is made again empty and the steps fill
  it. The word index over them stays in `derived.sqlite`; the vectors and the faces, days of the graphics card too,
  are in files of their own beside it, `costly/vectors.sqlite` and `costly/people.sqlite` (archive 66, D259).
- **Built step by step (Q283: "a"):** the projections' store, the producers' point and the generic "what is left,
  make it, keep it" first, with translation as its first user (10-product/45-TRANSLATION); then text in pictures and
  descriptions, speech, vectors, one module at a time, each moved with an upgrade tried on a copy of the archive;
  `link_captures` (previews, articles, mirrors) last, as it is the most tied in.

## Relations: items linked across sources (Zettelkasten)

The user (2026-12-15): "relations are a good idea: we could link together items from different sources, like in a
Zettelkasten". A **relation** joins any two things: items, notes, documents, links, people, containers, whatever
their sources. `relations`: `from`, `to` (each a kind and an id), `kind` (see-also, reply, quote, same-link, same-file,
duplicate, during (a Toggl entry), mentions, part-of, user-defined names), an optional note, `origin` (user, rule,
source, `model@version`), `status` (suggested, accepted, rejected), `at`. Relations read both ways: every item shows
its links and its backlinks. Some come from the sources (replies, quotes, forwards), some from rules (the same URL or
the same file in two sources, a message sent during a Toggl entry), some from models (near in meaning: suggested),
and the user's own are kept in the overlay with the rest of the user's decisions.

## The user's own notes

The user: "I could want to add my personal messages and attach them to any time and any group, with rich text".
**Notes are a source of their own** (`notes:<user>`), written in the viewer: an item of kind `note` with rich text
(the neutral spans: bold, italic, lists, quotes, links, code), its own attachments (any number, pasted or dropped),
and versions on every edit. A note has a `time` the user chooses (any moment, past or future, not when it was
written; that is kept too) and sits in any container: a note container of its own, or **attached to an existing
group** (a chat, a block, a thread, a Toggl project), where it shows on the timeline among that group's items. Notes
link to anything with relations (`[[...]]` in the text makes one), are indexed and annotated like every other item,
and, unlike the derived layers, are original content: their versions are kept forever, never rebuilt.

## The adapter (one per source kind)

```python
class Source(Protocol):
    kind: str                                              # "telegram", "whatsapp", "x", "toggl", "mail"
    def containers(self) -> Iterable[ContainerRecord]: ...  # what can be archived
    def read(self, container, cursor) -> Iterable[RawRecord]: ...  # resumable, paced (FLOOD_WAIT for Telegram)
    def normalize(self, raw: RawRecord) -> ItemRecord: ...  # raw -> neutral version, attachments, links, refs
    def fetch(self, attachment) -> Path | None: ...         # the file, for the media store
    card: CardRenderer                                      # the viewer's parts unique to this source
```

Live sources (Telegram, IMAP, Toggl's API) read from a saved position; file sources (WhatsApp and X exports, mbox)
are imported again safely: items without ids get a stable one (a hash of time, author and text), so a second import
merges. Capturers (links), enrichers (pictures, videos, audio, documents) and indexers are the other plug-in kinds,
each a step of the runner with its settings, health check and progress.

## Moving there from today's tables

| Today (Telegram-shaped) | Becomes |
| --- | --- |
| `chats`, `chat_photos` | Telegram's raw; `containers` |
| `messages`, `message_versions` (raw JSON), `message_states`, `message_events` | Telegram's raw; `items`, `item_versions`, `item_states`, `item_events` by the normalizer |
| `message_files` (TDLib file ids) | `attachments` (TDLib ids in `adapter_ref`) |
| `link_captures` (per message) | `links`, `item_links`, `captures` (per URL) |
| `users`, `user_photos`, `forward_origins` | `identities`; Telegram's raw for origin checks |
| `media_text` (now the files' projections `ocr`, `description`: D249), `media_speech` (now `speech`: D250), `message_search` | `documents` and their full-text index |
| `message_facts`, `picture_fingerprints` | `message_facts` is the stored neutral item row (D109), made from the Item; fingerprints from the source's `picture-preview` |
| `overlay_*` keyed by `(chat_id, message_id)` | the same overlay keyed by `container_id` / `item_id`; `overlay_message_tags` into `annotations` |
| `sync_coverage` | the Telegram adapter's cursor |

**Order, without a big bang:** (1) the id registry and the neutral tables, filled from Telegram's raw by its
normalizer, rebuildable; (2) consumers moved one at a time: search and documents first, then tags and filters,
enrichers, the assistants (removed since, D114), the viewer; (3) the overlay re-keyed to neutral ids (one migration, the old keys kept as a mapping);
(4) viewer links by container id, old `/chat/<telegram id>` links redirected; (5) the second source. Each step keeps
the tests green and the archive working. *Changed (D108):* the consumers move first, onto `store/items.Item` read
from the raw JSON by the source's normalizer; the tables come after, behind the same `items.item`. Moved so far: the
viewer's card (times, album, reply, forward, its one-line summary), the body and previews (Telegram's `card.py`);
what was captured about its links as tabs and notes (`captured.py`), its numbers (`items.numbers`: views, forwards,
replies, reactions, pinned), its web link, an archived Instant View page (`instant_view.py`); X's checks of a post's
preview. The viewer and render.py read no TDLib JSON (2026-12-16); left: the store's modules, the assistants, and
the proxy's and the throttle's TDLib requests. *Steps 3 and 4 done (D111, 2026-12-17):* the id registry
(`sources`, `registry_containers`, `registry_items` with each item's `sort_key`) in the archive, the overlay keyed by
its ids, views mapping them back to Telegram's for the code that still works in those, page links by container and
item.
