"""Archive schema 42 -> 43: the public usernames of channels and groups (D200), for their posts' public links
(t.me/<username>/<number>) beside the t.me/c ones. Empty at first: filled as the chat list is refreshed and each chat
synced.

- From: schema 42. To: schema 43 (a new table).
- Introduced in: 1.2.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[43] = """
CREATE TABLE IF NOT EXISTS chat_usernames (          -- a public channel's or group's @username (D200): its posts' public links
        chat_id     INTEGER PRIMARY KEY,
        username    TEXT NOT NULL           -- its first active username, without '@'
    );
"""
