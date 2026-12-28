# Files from folders

The pictures module moves a folder's pictures, GIFs, videos and PDFs into kept, or any other files you choose. Each
file is copied in once, and everything the folder said about it is kept with it: where it was, when it was taken and
added, and the folders it sat in, which become a tag you can search and browse. Once a file is in kept, you can remove
it from the folder.

[Back to the main README](../../../../README.md)

## Importing a folder

- **In the viewer:** 📥 Import in the header (`/import`), *Pictures from a folder*. Give it a folder and **Look into
  it**: how many pictures, videos and documents it holds and their size, how many are new to kept, the folder tags
  they will get, and every file left out because no pattern takes it (the 200 biggest on the page). Then **Import**:
  it runs as a job, with its progress on the Jobs page; its log lists each file left out too.
- **In a terminal:** `kept pictures import FOLDER`. `--dry-run` says what the folder holds and lists every file left
  out, changing nothing; `--no-steps` leaves out the reading and indexing that otherwise follow.

It reads every folder under the one you give, every level down, except kept's own data folder.

**Which files** (Settings > *Files from folders* > *File types*): patterns such as `*.jpg` or `*.pdf`, in any case.
`*.*` takes every file. At first they are the pictures (`.jpg`, `.jpeg`, `.png`, `.gif`, `.webp`, `.heic`, `.heif`,
`.bmp`, `.tif`, `.tiff`), the videos (`.mp4`, `.mov`, `.m4v`, `.avi`, `.mkv`, `.3gp`, `.webm`, `.wmv`, `.mts`) and PDFs.
A file that is neither a picture nor a video is kept as a document: its card names it and opens it.

- **Each distinct file once.** The same picture in two folders, or under two names, is one picture in kept with both
  places. A file whose bytes are already in kept (a photo you also sent in Telegram) is not stored again.
- **Again, safely.** Importing the same folder again adds only what is new. A file already imported from the same
  place, with the same size and date, is not even read. A file changed since is a new picture; the old one stays.
- **If it stops** (Stop on the Jobs page, the PC switched off), what it imported stays. The same import again goes on
  where it stopped, and the result is the same as if it had never stopped: nothing twice, nothing lost.
- **A file it cannot read** (locked, gone, damaged) is named in the log and left for the next import; the rest goes
  on. A damaged video or picture whose date can't be read is still imported, without a date taken.
- **Your folder is left as it is.** kept copies; it never moves or deletes your files. When the import ends, open
  🔍 Compare on the same folder: every file kept copied shows as *also in kept*, and you can move them to the Recycle
  Bin there.

Everything goes into one chat, *Files from folders*, in the order it was taken.

## Two dates: taken and added

Each picture keeps two dates, never mixed:

- **Taken**, when kept can tell, the most reliable first:
  - the camera's date in the picture (EXIF), or a video's own date;
  - a date in the file's name (`IMG_20231012_143005.jpg`, `Screenshot_2023-10-12…`, `IMG-20230101-WA0001.jpg`);
  - a date in a folder's name (`2019-07 Turkey` gives July 2019; `2019` gives the year).

  The card says which it was. A camera's date is shown as the camera wrote it, without changing time zones.
- **Added**: the file's creation date, the day it came into your collection. A picture with no date taken stands on
  the timeline at the day it was added, and its card says so.

## Folders become tags

Each picture gets one tag holding its whole folder, under the folder you imported: a picture from
`D:\Photos\Trips\2019\Italy` gets `folder:Trips/2019/Italy`.

- **Search:** `folder:Trips` finds everything under Trips, every level down; `folder:"Trips/2019"` one part of it.
  Case doesn't matter.
- **Words:** the folders' names are searchable words too, so "italy" finds those pictures. So are file names you gave
  (`passport scan.jpg`), but not the ones a camera made up (`IMG_0412`), nor folders like `DCIM` or `New folder`.
- **Browsing:** in the chat *Files from folders*, the sidebar's *Folders* lists every folder with how many pictures it holds,
  the ones under it included.

## What happens next

When the import ends, its pictures go through the same offline steps as a Telegram sync's: the text in each picture,
a description of it, faces, what is said in the videos, and both search indexes ([steps](../../steps/README.md)).

## Settings

| Section | Settings |
| --- | --- |
| 🖼 Files from folders | File types: the patterns an import takes (`*.jpg`, `*.pdf`; `*.*` every file) |

## Commands

| Command | What it does |
| --- | --- |
| `kept pictures import FOLDER [--dry-run] [--no-steps]` | import a folder's files, or look into it with `--dry-run` (every file left out listed) |

## What it keeps

In the archive, for each picture: its file (as it was, with everything the camera wrote in it, its location
included), every place it was found (the path under the imported folder's name, the file's size, creation and change
dates), the date taken and where that came from, the date added, and the camera's name. kept runs on your PC: the
location stays in the file.

## What it sends outside this PC

Nothing. It reads the folder on your PC.
