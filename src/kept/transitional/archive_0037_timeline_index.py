"""Archive schema 36 -> 37: an index of the messages in time order, every chat at once, for the Timeline: its
page of 50 messages read every version in the archive and sorted them (0.65 s on 197,000 messages, 2026-12-19).
No data changes.

- From: schema 36. To: schema 37 (`messages_in_time`).
- Introduced in: 1.1.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[37] = "CREATE INDEX IF NOT EXISTS messages_in_time ON messages (date, chat_id, message_id);"
