# Pictures: folders moved into kept, then Karakeep

**Status: Part 1 built (D231, 2026-12-28: `kept.sources.pictures`; model tags not yet); Part 2 spec (Q258-Q269).** The user: "i have folders and want to be able to search
in it. i.e. we need to do ocr and describing. the queston is how to store timeline, how to group folders and classify
ising tags"; "first load from folders, preserving timeline and then uploading missing from karakeep". Builds on the
file sources of [30-DATA-MODEL](../20-technical/30-DATA-MODEL.md) and the workers of
[50-DEPLOYMENT](../20-technical/50-DEPLOYMENT.md).

## What it is for

- **The folders go away; kept holds the pictures.** "no, i want to migrate into into kept", "i don't want to have
  folders" (Q258). Everything the folders said (where a file was, its dates, how files were grouped) is kept as data,
  because the folders will not be there to ask again.
- **Searchable by what is in them:** the text read in each picture, a description of it, its tags, its folder.
- **The size (Q259):** "several gigabytes dozen folders and 2-3 level deep": sorted folders, not camera dumps, so a
  folder's name says what its pictures are about.
- **Later on a NAS** (the user: "later kept will migrate on nas and query a separate ai machine"): reading text,
  describing and tagging are offline steps, so a worker on another machine runs them as it runs OCR today (50-DEPLOYMENT,
  *Workers that come and go*). Nothing here may assume the model runs on the machine that holds the files.

## Part 1: folders

### The import

**Which files** (the user, 2026-12-28: "not only pictures, there could be videos or gifs. also pdf files. report files
that wasn't matched. i will look and probably append a list. btw have a config param to filter file extenstions with
possibility of *.*"): Settings > *Files from folders* > *File types*, patterns (`*.jpg`, `*.pdf`, in any case; `*.*`
every file), at first the pictures, GIFs, videos and PDFs. A file neither a picture nor a video is a document. Every
file no pattern takes is listed: on the page (the 200 biggest, the rest counted), by `--dry-run` (all), and in the
import's log. The chat is *Files from folders*.

`kept pictures import PATH [--dry-run]`, and the Import page (`/import`) beside X's exports. Like X's import it runs as
a job, and a dry run first says what the folder holds: pictures and videos with their sizes, how many were imported
from there before (the same path, size and time: a look reads no file, so a copy of a picture kept has elsewhere counts
as new until the import finds its bytes), the folder tags they would get, and the files it would skip (not a picture or
a video), by extension. It reads every file under PATH, every level down, except kept's own folders.

- **Each distinct file once:** files go into the media store by SHA-256, as Telegram's do. The same bytes already in
  kept (a photo also sent in a chat) are not stored again: the picture's item says it is the same file as that
  message's (a `same-file` relation), and the card of each shows the other.
- **One item per distinct content**, in one container, *Pictures*. A file found twice (two folders, two names) is one
  item with both paths and both folder tags.
- **Again, safely:** importing the same folder a second time adds only what is new; a changed file (same path, other
  bytes) is a new item, the old one kept.
- **Restartable and fail-safe** (the user, 2026-12-28: "does reimport of the same filder is idempotent fails-safe and
  restartable"): commits every 100 files; stopped, the same import goes on from there and ends as an uninterrupted
  one would (a test compares them row for row). Each file is all or nothing (a savepoint): one that fails is named
  and left for the next import, the rest goes on; only a failure of the archive itself stops it. A damaged file's
  header is no failure (no date read); a video's date before 1990 or after next year is none.
- **kept never deletes the folders.** When the import ends, its report links to the Compare page on that folder, where
  every imported file is *also in kept* and goes to the Recycle Bin with a tick (the Compare extension's own check
  first: [compare](../../../src/kept/extensions/compare/README.md)).

### What is kept from each file (raw: never rebuilt, never lost)

| Field | From |
| --- | --- |
| path | relative to the folder imported, with its name: `Trips/2019/Italy/IMG_0412.jpg` |
| created, modified | the file's own times, as Windows gives them |
| EXIF | the taken date, its zone, the camera, the size, the location; a video's creation time. The whole block stays in the stored file, kept as it was |
| size, SHA-256 | the file |
| import | which import found it, and when |

### Dates and the timeline

Two dates per picture, never mixed:

- **Taken**, where it can be known, most reliable first: EXIF `DateTimeOriginal` (a video's creation time); a date in
  the file's name (`IMG_20231012_…`, `Screenshot_2023-10-12…`, `IMG-20230101-WA0001`); a date in a folder's name
  (`2019-07 Turkey` gives a month). `time_source` says which; a month-only date shows as that month, not as its
  first day. EXIF's wall-clock time is kept and shown as written: it has no zone, and converting it would shift
  pictures taken while travelling.
- **Added: the file's creation date** (the user: "let'sassume creation date as adding date"). Copying a file sets
  it, so it says when the picture came into the collection, never when it was taken.

The timeline places a picture by its taken date; one with none sits at its added date, marked "added" (Q269:
"269 agree"), never apart and never at 1970.

### Folders become tags (Q260, Q266)

The user: "one of tag should be folder"; "266 a) it's a good idea for now later could reconcider".

- Each picture gets **one folder tag holding its whole path**: `folder:Trips/2019/Italy` (relative to the folder
  imported, which is left out: its name is usually just "Photos"). A tag of origin `source`: it came with the file.
- **Search:** `folder:Trips` finds everything under Trips, every level down; `folder:Trips/2019/Italy` that folder.
  The folders' names are also searchable words: "italy" finds the pictures under `…/Italy/`.
- **Browsing:** the sidebar's *Folders* lists every folder, each followed by the ones under it, with counts that
  include them.
- **Where it is kept:** a tag a source gives with its items, `message_facts.source_tags` (`Item.tags`): Karakeep's tags
  and lists will be the same kind.
- Generic folder names (`DCIM`, `Camera`, `100ANDRO`, `New folder`) stay in the path but are not searchable words.
- Moving a picture to another "folder" later is changing its tag, kept with the user's other changes (the overlay).

### Text, descriptions and tags (Q260)

Every picture goes through kept's offline steps, as every source does: its text read, a description, both search
indexes, faces (People); a video's frames and Whisper. Then **two kinds of model tags**, as the user chose ("260
both"; *not built yet*: the next step after the import):

- **A fixed list**: screenshot, document, receipt, people, selfie, meme, food, pet, nature, city, car, drawing, chart
  (editable in Settings > *Text in pictures*). The model answers which of them fit.
- **Free words**: up to five words of its own for what it sees.

Both are tags of origin `model:<name>@<version>`, shown on the card apart from the user's own (lighter), searchable
with `tag:` as every tag is, and removable one by one. No confirming each one: thousands of pictures would make it a
chore. The sidebar lists the fixed list's tags; the free words are searchable and on the card, not in the sidebar,
which they would flood. The vision model gets a third question for them (beside the text and the description,
shown and editable in settings as those are); a new wording asks only that question again.

## Part 2: Karakeep

Karakeep is the user's self-hosted bookmark server ([INSPIRATION](../60-research/20-INSPIRATION.md#karakeep-formerly-hoarder)).
"also i have karakeep that want you to grab all photos"; "262 everything": its pictures, links and notes. It comes
after the folders and adds what kept does not have yet.

### Reading it

A source of its own, `karakeep:<server>`. Its address and API key are entered in the setup guide and live only in the
secret store, as Telegram's keys do: never in a file, a log or the console. It reads through Karakeep's REST API
(the standard library's HTTP, no new dependency): every bookmark with its content, page by page, and each file's bytes
from `GET /assets/{id}`, one request at a time. Its own server on the LAN: no proxy unless set. `kept karakeep import
[--dry-run]` and a card on the Import page; the dry run says how many bookmarks of each kind, how many are already in
kept, and what each brings.

**Again, safely:** each run reads every bookmark again (they are thousands, not millions) and keeps a new version of
one whose `modifiedAt` moved. A bookmark deleted in Karakeep stays in kept, marked "gone from Karakeep".

### What each bookmark becomes

- **A picture** (`asset`, `image`): matched against kept by SHA-256, then by the picture fingerprint the Compare page
  uses, as Telegram recompresses what it is sent.
  - *Already in kept:* no new item. Karakeep's tags, note, lists, text and description go to that picture, wherever
    it shows. A bigger copy is offered as the picture's original, on the user's word, as on the Compare page.
  - *Not in kept:* a new item in the container *Karakeep*. Taken date from its EXIF; added date Karakeep's
    `createdAt`, by the same rule as the folders' creation date.
- **A PDF** (`asset`, `pdf`): an item with its file, and Karakeep's text of it as the file's text.
- **A link** (`link`): **one item with both sources** when kept already has that link, in a Telegram message or an X
  post (Q268, "268 agree"): that card shows "also in Karakeep" with Karakeep's tags, note and summary; it is not
  shown twice. A link kept does not have becomes its own card in *Karakeep*. What Karakeep crawled (title,
  description, picture, screenshot, reader text, the full-page archive) becomes captures of that URL, origin
  `karakeep`, beside kept's own: a full-page archive is something kept does not make yet (30-TODO, *Web pages through
  a headless browser*).
- **A note** (`text`): a note item, its text and the link it came from.

And for every kind: Karakeep's **tags** (origin `source`; its AI tags marked as AI), **note** (the user's own text,
searchable), **lists** (tags `list:<name>`, origin `source`), **highlights** (quotes under the card, searchable),
favourite and archived (shown, and searchable as `is:favourite`, `is:archived`).

### Karakeep's text first (Q261, Q267)

The user: "i propose to skip if we already have it, but create some kind of tag called old ocr description in case i
will want to update it"; then "267 agree".

- Where Karakeep has a picture's text or its description, kept takes it (documents of engine `karakeep`) and **skips
  its own** for that part; the part Karakeep lacks, kept's steps still do.
- The picture gets the tag **`text:karakeep`**.
- **Redo text from Karakeep** (Jobs; `kept karakeep redo-text [--max N]`) runs kept's own reading and description
  on the pictures with that tag. Karakeep's text stays as **an earlier version**, the way an edited message keeps its
  old text, and the tag comes off.

*Unverified:* which field holds a picture's description. Karakeep's API has the asset's extracted text (`content`)
and a bookmark's `summary`; the dry run on the user's server shows which pictures have what, before the import is
built on it.

## What it sends outside this PC

- **The folders:** nothing; it reads files on this PC.
- **Karakeep:** only the user's own Karakeep server, with the API key; nothing else learns of it. The offline steps
  send nothing (a worker on the LAN, later, gets only its batch: 50-DEPLOYMENT).

## Open

Nothing: every question is answered. Before Part 2 is built, the user puts Karakeep's address and API key into the
secret store, and the dry run on the user's server shows which field holds a picture's description.
