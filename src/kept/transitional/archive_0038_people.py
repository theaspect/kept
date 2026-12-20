"""Archive schema 37 -> 38: the user's word on people (D144): names, merges, hidden ones, and faces put with a person
or taken out of one. Two empty tables; no data changes.

- From: schema 37. To: schema 38 (`overlay_people`, `overlay_face_people`).
- Introduced in: 1.1.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[
    38
] = """CREATE TABLE IF NOT EXISTS overlay_people (           -- the user's word on a person (D144): its latest row wins
        id          INTEGER PRIMARY KEY,
        person      TEXT NOT NULL,          -- its key: "p" and 12 hex digits, made when the user first names, hides
                                            -- or merges a group of faces
        name        TEXT NOT NULL DEFAULT '',
        hidden      INTEGER NOT NULL DEFAULT 0,
        merged_into TEXT,                   -- set: this person is now that one
        at          TEXT NOT NULL,          -- UTC
        how         TEXT NOT NULL           -- e.g. "viewer"
    );

CREATE TABLE IF NOT EXISTS overlay_face_people (      -- a face put with a person, or taken out of every one (D144): its latest row wins
        id          INTEGER PRIMARY KEY,
        sha256      TEXT NOT NULL,          -- the face: its picture,
        n           INTEGER NOT NULL,       -- and its place among the picture's faces, left to right
        person      TEXT,                   -- NULL: no one's (taken out)
        at          TEXT NOT NULL,
        how         TEXT NOT NULL
    );

CREATE INDEX IF NOT EXISTS overlay_people_by_person ON overlay_people (person, id);

CREATE INDEX IF NOT EXISTS overlay_face_people_by_face ON overlay_face_people (sha256, n, id);
"""
