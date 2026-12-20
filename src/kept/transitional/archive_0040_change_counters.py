"""Archive schema 39 -> 40: each chat's change counters (D171): the table `chat_changes` and the triggers that count
into it, so asking whether a chat changed is one row read instead of counting its rows. Its counters start empty:
the first change of each chat makes its row (a result kept on disk with the stamp of before is made again once).
The SQL is this transition's own copy of store/changes.py's MAIN at schema 40 (a migration is history).

- From: schema 39. To: schema 40 (`chat_changes`; the triggers `chat_changed_version`, `_event`, `_tag`, `_file`,
  `_file_status`, `_file_gone`, `_capture`).
- Introduced in: 1.1.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

_START = "CAST((julianday('now') - 2440587.5) * 86400000 AS INTEGER)"


def _bump(column: str, chat: str) -> str:
    return (
        f"INSERT INTO chat_changes (chat_id, {column}) VALUES ({chat}, {_START}) "
        f"ON CONFLICT (chat_id) DO UPDATE SET {column} = coalesce({column} + 1, {_START});"
    )


_TAGGED_CHAT = (
    "(SELECT CAST(c.external_id AS INTEGER) FROM registry_items i JOIN registry_containers c "
    "USING (container_id) WHERE i.item_id = NEW.item_id)"
)

ARCHIVE[40] = f"""
CREATE TABLE IF NOT EXISTS chat_changes (
        chat_id     INTEGER PRIMARY KEY,
        firm        INTEGER,            -- NULL until the chat's first change of its kind
        noise       INTEGER
    );
CREATE TRIGGER IF NOT EXISTS chat_changed_version AFTER INSERT ON message_versions BEGIN
        {_bump("firm", "NEW.chat_id")}
    END;
CREATE TRIGGER IF NOT EXISTS chat_changed_event AFTER INSERT ON message_events BEGIN
        {_bump("firm", "NEW.chat_id")}
    END;
CREATE TRIGGER IF NOT EXISTS chat_changed_tag AFTER INSERT ON overlay_message_tags BEGIN
        {_bump("firm", _TAGGED_CHAT)}
    END;
CREATE TRIGGER IF NOT EXISTS chat_changed_file AFTER INSERT ON message_files BEGIN
        {_bump("noise", "NEW.chat_id")}
    END;
CREATE TRIGGER IF NOT EXISTS chat_changed_file_status AFTER UPDATE OF status ON message_files
    WHEN NEW.status IS NOT OLD.status BEGIN
        {_bump("noise", "NEW.chat_id")}
    END;
CREATE TRIGGER IF NOT EXISTS chat_changed_file_gone AFTER DELETE ON message_files BEGIN
        {_bump("noise", "OLD.chat_id")}
    END;
CREATE TRIGGER IF NOT EXISTS chat_changed_capture AFTER INSERT ON link_captures BEGIN
        {_bump("noise", "NEW.chat_id")}
    END;
"""
