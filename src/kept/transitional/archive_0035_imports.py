"""Archive schema 34 -> 35: imported exports, and every source's containers mapped back (D115).

- From: schema 34 (stable ids, the mapping for Telegram's containers only). To: schema 35 (`imports`, `import_items`;
  `container_keys` over every source).
- Introduced in: 0.1.0 (before the first release; development data only).
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

from kept.transitional import ARCHIVE

ARCHIVE[35] = """CREATE TABLE imports (
        import_id   INTEGER PRIMARY KEY,
        source_no   INTEGER NOT NULL,
        file        TEXT NOT NULL,
        generated_at TEXT NOT NULL,
        imported_at TEXT NOT NULL,
        counts      TEXT NOT NULL
    );
CREATE TABLE import_items (
        chat_id     INTEGER NOT NULL,
        message_id  INTEGER NOT NULL,
        first_seen  TEXT NOT NULL,
        last_seen   TEXT NOT NULL,
        PRIMARY KEY (chat_id, message_id)
    );
DROP VIEW item_keys;
DROP VIEW block_members;
DROP VIEW message_tags;
DROP VIEW chat_settings;
DROP VIEW container_keys;
CREATE VIEW container_keys AS
        SELECT c.container_id, CAST(c.external_id AS INTEGER) AS chat_id FROM registry_containers c;
CREATE VIEW item_keys AS
        SELECT i.item_id, i.container_id, k.chat_id, CAST(i.external_id AS INTEGER) AS message_id, i.sort_key
        FROM registry_items i JOIN container_keys k USING (container_id);
CREATE VIEW block_members AS
        SELECT k.chat_id, k.message_id, b.block_id, b.position FROM overlay_block_members b
        JOIN item_keys k USING (item_id);
CREATE VIEW message_tags AS
        SELECT k.chat_id, k.message_id, o.tag FROM overlay_message_tags o JOIN item_keys k USING (item_id)
        WHERE o.added = 1 AND o.id = (SELECT max(id) FROM overlay_message_tags WHERE item_id = o.item_id
                                      AND tag = o.tag);
CREATE VIEW chat_settings AS
        SELECT k.chat_id, o.name, o.value FROM overlay_chat_settings o JOIN container_keys k USING (container_id)
        WHERE o.id = (SELECT max(id) FROM overlay_chat_settings WHERE container_id = o.container_id
                      AND name = o.name)"""
