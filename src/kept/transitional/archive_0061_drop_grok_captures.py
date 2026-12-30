"""Archive schema 60 -> 61: Grok's old answers removed (45-TRANSLATION step 5c.12, D252): the captures of kind
`x_translation` (D141), FxEmbed's answers for X posts' translations, became projections of the posts' texts at schema
48 (D246) and have been read by nothing since; the step asks no more and writes none. The copy kept makes before an
upgrade holds them. About 26,000 rows on the user's archive.

- From: schema 60. To: schema 61 (no table changes: rows of `link_captures` deleted).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import sqlite3

from kept.transitional import ARCHIVE


def _upgrade(db: sqlite3.Connection) -> None:
    db.execute("DELETE FROM link_captures WHERE kind = 'x_translation'")


ARCHIVE[61] = _upgrade
