# X (Twitter)

The X module does two things:

1. It **imports your X data exports** into the archive: your posts, replies and reposts, your likes, and your direct
   messages, with their pictures and videos.
2. It **adds to the x.com links** found in your Telegram messages: the author's whole thread under the post, the
   captions of the post's video, and translation tabs.

[Back to the main README](../../../../README.md)

## Importing an X data export

Ask X for your data (on X: Settings > Your account > Download an archive of your data). X sends a link to a
`twitter-….zip` file a while later. Download it, then:

- **In the viewer:** 📥 Import in the header (`/import`). It lists the X exports in your Downloads folder. **Look into
  it** reads one without importing anything: the account, what it holds (posts, replies and reposts, likes, deleted
  and community posts, direct messages, pictures and videos, with their sizes), what is new against the archive, and
  the account's earlier imports. Then import it, with or without its pictures and videos. The import runs as a job,
  with its progress on the Jobs page.
- **In a terminal:** `kept x import PATH`. `--dry-run` says what the export holds and what is new, and changes
  nothing. `--no-media` leaves the pictures and videos out.

Where the items go:

- your posts, replies and reposts: one chat;
- your likes: another chat;
- each direct-message conversation: a chat of its own.

**Several exports merge** whatever order they come in, and nothing is lost:

- An item that comes again with different content gets a new version. An older export met after a newer one never
  replaces the newer text: its content is kept as an earlier record.
- Numbers such as likes and reposts are kept only when they are newer than the ones already there.
- Nothing an export lacks is removed. What a newer export dropped (a post deleted, a like taken back) stays, with the
  date of the last export that still had it.

When the import ends, the imported chats go through the same offline steps as a Telegram sync: text in pictures and
video frames, transcripts, and the search index ([steps](../../steps/README.md)). The import reads only the zip file
on your PC.

## What it adds to x.com links

These run during a Telegram sync or link capture, for each link to an x.com post (or to its other front-ends):

- **Threads** (🧵): FxEmbed's API (`api.fxtwitter.com`) is asked once per post whether the author continued it in
  replies. If so, the thread shows under the post, each part with its media. That media comes through Telegram's
  preview of the part on FixupX, so nothing is downloaded from X. On or off with Settings > *Links* > *X threads*.
- **Captions of the post's video:** the captions X shows on the video (uploaded by the author or made automatically)
  become the video's transcript, searchable and folded under the card. They come from FxEmbed's list of the video's
  caption tracks, or from X's own video server (`video.twimg.com`). Only posts with a video are asked, once each.
  Whisper on your PC hears the videos that have no captions ([transcripts](../../steps/README.md#transcripts)).
- **Translation tabs:** FxEmbed translates a post when a language code ends its address. Telegram is asked for its
  preview of that address, which becomes a tab on the card (🇷🇺 Russian by default). Only posts not already in that
  language are asked. Settings > *Links* > *Translation tabs* lists the languages.

## Settings

| Section | Settings |
| --- | --- |
| 🔗 Links | X threads (on, off), Translation tabs (one per language) |
| 🗣 Transcripts | *Video transcripts, in order*: FxEmbed captions, X captions, Whisper. Drag to reorder; switch a source off to skip it |
| 🐢 Pace and limits | Between requests to one outside site (3 seconds by default) |
| 🛡 Proxy | Other sites through (Windows' setting, none, an HTTP proxy) |

On the settings page, **Test** beside *FxEmbed captions* or *X captions* checks that the site answers. That is the
only time a Test asks an outside site.

## Commands

| Command | What it does |
| --- | --- |
| `kept x import PATH [--dry-run] [--no-media]` | import an X data export (.zip), or look into it with `--dry-run` |

## What it sends outside this PC

- **FxEmbed** (`api.fxtwitter.com`): one request per linked x.com post, ever, for its thread and the list of its
  video's captions. FxEmbed learns which posts you archive.
- **X's video server** (`video.twimg.com`): for posts with a video, the caption files, once per post. X learns which
  videos you archive.
- Both are spaced at least 3 seconds apart per site. A "too many requests" answer, or a server error, ends the calls
  for that run. They go through the proxy for other sites, with a generic User-Agent that says nothing about you.
  Turn off *X threads* and remove the two caption sources to send nothing.
- Translations of linked posts come through Telegram, which fetches FxEmbed's page, not your PC. Translations
  of your own posts and likes come from FxEmbed's API (`api.fxtwitter.com`), once per post and language.
- Importing an export sends nothing: it reads the zip file on your PC.

## Your posts and likes, translated (D141)

Every post of yours and every liked post that is not in a language of Settings > *Links* > *Translation tabs* (🇷🇺
Russian by default) gets a tab beside its text with its translation: X's own (Grok) when X has one, through
FxEmbed's API. "Original" stays open; the tab's tip says from which language and who translated it. A search finds
a post by its translation too.

- A liked post gets its translation in the same request as its preview: nothing more is asked.
- Your own posts and the likes previewed earlier are asked in the background (`x-translations`, low power), once
  per post and language, at FxEmbed's pace (one request every 3 seconds): about a day for 30,000 posts.
- Which posts: X's language for the post; when X gave none, its text not reading as Russian. Posts with no text,
  or only a link, are left out.
- FxEmbed learns which posts are translated, as it learns which are previewed. Remove the languages from
  *Translation tabs* to ask nothing.
- Each answer is kept as a translation of the post's text by `grok`, the strongest translator (the Translation
  module's projections, D246): its tab ("🇷🇺 Russian · Grok") and the search's `translation` are the Translation
  module's, beside this PC's own; a text Grok translated is not translated on this PC.

## Liked posts, previewed (D138)

An export holds a liked post as its text and link only. In the background, kept asks FxEmbed's API once per liked
post for its author, full text, pictures and videos, keeps them as a newer version of the like (the export's stays),
and downloads the files from X's file servers, slowly, one at a time. A post deleted since is marked so and not asked
again. Settings, Links: *Previews of liked X posts* (on), *Liked posts' files also through FxEmbed* (off: when X's
servers refuse a file, FxEmbed's copy).
