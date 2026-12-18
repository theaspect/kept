"""Archive schema 35 -> 36: the eye becomes the star (D130). A chat hidden from the main page (`hidden` on) is now one
not starred (`favourite` off); the rest of the archived chats stay on the main page as ★ by default. No table changes.

- From: schema 35 (the `hidden` chat setting). To: schema 36 (the `favourite` chat setting; `hidden` no longer read).
- Introduced in: 1.1.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[36] = """INSERT INTO overlay_chat_settings (container_id, name, value, at, how)
        SELECT o.container_id, 'favourite', '0', datetime('now'), 'upgrade: hidden from the main page (D130)'
        FROM overlay_chat_settings o
        WHERE o.name = 'hidden' AND o.value = '1'
          AND o.id = (SELECT max(id) FROM overlay_chat_settings
                      WHERE container_id = o.container_id AND name = 'hidden');"""
