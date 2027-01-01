"""Archive schema 66 -> 67: an index of the stored files on this PC (`media_here`: their time and size, files beside
the database that are not on the other disk), so their count and bytes are read from it alone. Read from the table,
each row past an inline file's bytes walks that file's overflow pages to reach `place` and `created_at`: 290 ms for
the Data folder page's size of media/ (the walk of 27,164 files it replaces took 2.8 s), and as long for the backup's
"new files since" on This PC.

- From: schema 66. To: schema 67 (media.sqlite: the index `media_here`).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[67] = (
    "CREATE INDEX IF NOT EXISTS media_db.media_here ON media (created_at, size) WHERE storage = 'file' AND place = ''"
)
