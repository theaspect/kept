"""Archive schema 50 -> 51: a projection's earlier answers (D252): the table `projection_history`, empty, where
projections.keep puts an answer it replaces with another (an article looked at again keeps every version, Q133).
Nothing else changes.

- From: schema 50. To: schema 51 (projection_history).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

# as shipped: in the archive itself (archive 62 moved it to costly/projections.sqlite, D254)
ARCHIVE[51] = """
CREATE TABLE IF NOT EXISTS projection_history (  -- a projection's earlier answers, replaced by another (D252)
        id              INTEGER PRIMARY KEY,
        resource_kind   TEXT NOT NULL,
        resource_key    TEXT NOT NULL,
        kind            TEXT NOT NULL,
        language        TEXT NOT NULL DEFAULT '',
        producer        TEXT NOT NULL,
        version         TEXT NOT NULL,
        value           TEXT,
        made_at         TEXT NOT NULL,
        replaced_at     TEXT NOT NULL,
        detail          TEXT NOT NULL DEFAULT ''  -- as it was: a page's answer names its capture ("capture 12")
    );
CREATE INDEX IF NOT EXISTS projection_history_of ON projection_history (resource_kind, resource_key, kind);
"""
