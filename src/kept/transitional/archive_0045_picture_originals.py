"""Archive schema 44 -> 45: a kept picture's bigger original, taken from a compared folder on the user's word (Q212,
Q235, D224). A new table; nothing else changes.

- From: schema 44. To: schema 45 (picture_originals).
- Introduced in: 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[45] = """
CREATE TABLE IF NOT EXISTS picture_originals (
        sha256      TEXT PRIMARY KEY,
        original    TEXT NOT NULL,
        width       INTEGER NOT NULL,
        height      INTEGER NOT NULL,
        location    INTEGER NOT NULL DEFAULT 0,
        taken_at    TEXT NOT NULL,
        how         TEXT NOT NULL
    );
"""
