"""Archive schema 46 -> 47: resources and their projections (D236): the tables `texts` and `projections`, empty;
translation is their first user (D237). Nothing else changes.

- From: schema 46. To: schema 47 (texts, projections).
- Introduced in: the release after 1.3.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

# as shipped: in the archive itself (archive 62 moved them to costly/projections.sqlite, D254)
ARCHIVE[47] = """
CREATE TABLE IF NOT EXISTS texts (             -- a text as a resource (D236): its words once, by their hash
        text_hash   TEXT PRIMARY KEY,          -- projections.text_key: the SHA-256 of its words (NFC, trimmed)
        text        TEXT NOT NULL,
        language    TEXT NOT NULL DEFAULT '',  -- its language when its source said or a check found ("en")
        first_seen  TEXT NOT NULL
    );

CREATE TABLE IF NOT EXISTS projections (       -- what a producer made of a resource (D236)
        id              INTEGER PRIMARY KEY,
        resource_kind   TEXT NOT NULL,         -- text, file, item, page
        resource_key    TEXT NOT NULL,         -- a text's hash, a file's SHA-256, "<chat>:<message>", a URL
        kind            TEXT NOT NULL,         -- translation, ...
        language        TEXT NOT NULL DEFAULT '',  -- the projection's language ("ru"), '' when it has none
        producer        TEXT NOT NULL,         -- qwen-4b, grok
        strength        INTEGER NOT NULL,      -- the producer's, when it made it: a weaker one skips this resource
        version         TEXT NOT NULL,         -- the producer's: a newer one makes it again
        status          TEXT NOT NULL CHECK (status IN ('ok', 'unavailable', 'error')),
        detail          TEXT NOT NULL DEFAULT '',  -- why unavailable, the error
        value           TEXT,                  -- the projection itself: text, or JSON
        made_at         TEXT NOT NULL,
        UNIQUE (resource_kind, resource_key, kind, language, producer)
    );
"""
