"""Archive schema 33 -> 34: stable ids, and the user's overlay keyed by them (D060 step 3, D111).

- From: schema 33 (the overlay keyed by Telegram's chat and message ids). To: schema 34 (the id registry; the overlay
  keyed by container and item ids; views that map them back).
- Introduced in: 0.1.0 (before the first release; development data only).
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).

Containers are numbered in the order their chats were first archived (the earliest message first), then the other
known chats by chat id; items by chat, then message id. The block log's snapshots are rewritten in item ids; its
requests stay as the viewer sent them.
"""

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from kept.transitional import ARCHIVE

REGISTRY = [
    """CREATE TABLE sources (
        source_no   INTEGER PRIMARY KEY,
        kind        TEXT NOT NULL,
        account     TEXT,
        added_at    TEXT NOT NULL
    )""",
    """CREATE TABLE registry_containers (
        container_id INTEGER PRIMARY KEY,
        source_no   INTEGER NOT NULL,
        external_id TEXT NOT NULL,
        UNIQUE (source_no, external_id)
    )""",
    """CREATE TABLE registry_items (
        item_id     INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        external_id TEXT NOT NULL,
        sort_key    INTEGER NOT NULL,
        UNIQUE (container_id, external_id)
    )""",
    "CREATE INDEX registry_items_in_order ON registry_items (container_id, sort_key)",
]

OVERLAY = [  # the new tables, filled from the old ones (renamed *_33 first)
    """CREATE TABLE overlay_blocks (
        block_id    INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        anchor_item INTEGER NOT NULL,
        updated_at  TEXT NOT NULL
    )""",
    """CREATE TABLE overlay_block_members (
        item_id     INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        block_id    INTEGER NOT NULL,
        position    INTEGER NOT NULL
    )""",
    """CREATE TABLE overlay_separations (
        container_id INTEGER NOT NULL,
        before_item INTEGER NOT NULL,
        after_item  INTEGER NOT NULL,
        decided_at  TEXT NOT NULL,
        PRIMARY KEY (container_id, before_item, after_item)
    )""",
    """CREATE TABLE overlay_block_log (
        id          INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        at          TEXT NOT NULL,
        how         TEXT NOT NULL,
        action      TEXT NOT NULL,
        request     TEXT NOT NULL,
        before      TEXT NOT NULL,
        after       TEXT NOT NULL,
        undone_by   INTEGER
    )""",
    """CREATE TABLE overlay_unduplicated (
        item_id     INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        decided_at  TEXT NOT NULL
    )""",
    """CREATE TABLE overlay_message_view (
        item_id     INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        collapsed   INTEGER,
        hidden      INTEGER NOT NULL DEFAULT 0,
        decided_at  TEXT NOT NULL
    )""",
    """CREATE TABLE overlay_message_tags (
        id          INTEGER PRIMARY KEY,
        item_id     INTEGER NOT NULL,
        tag         TEXT NOT NULL,
        added       INTEGER NOT NULL CHECK (added IN (0, 1)),
        at          TEXT NOT NULL,
        how         TEXT NOT NULL
    )""",
    """CREATE TABLE overlay_chat_settings (
        id          INTEGER PRIMARY KEY,
        container_id INTEGER NOT NULL,
        name        TEXT NOT NULL,
        value       TEXT NOT NULL,
        at          TEXT NOT NULL,
        how         TEXT NOT NULL
    )""",
]
TABLES = [
    "overlay_blocks",
    "overlay_block_members",
    "overlay_separations",
    "overlay_block_log",
    "overlay_unduplicated",
    "overlay_message_view",
    "overlay_message_tags",
    "overlay_chat_settings",
]

INDEXES_AND_VIEWS = [
    "CREATE INDEX overlay_blocks_by_chat ON overlay_blocks (container_id)",
    "CREATE INDEX overlay_block_members_by_block ON overlay_block_members (block_id, position)",
    "CREATE INDEX overlay_block_log_by_chat ON overlay_block_log (container_id, id)",
    "CREATE INDEX overlay_message_tags_by_message ON overlay_message_tags (item_id, tag, id)",
    "CREATE INDEX overlay_chat_settings_by_chat ON overlay_chat_settings (container_id, name, id)",
    """CREATE VIEW container_keys AS
        SELECT c.container_id, CAST(c.external_id AS INTEGER) AS chat_id FROM registry_containers c
        JOIN sources s USING (source_no) WHERE s.kind = 'telegram'""",
    """CREATE VIEW item_keys AS
        SELECT i.item_id, i.container_id, k.chat_id, CAST(i.external_id AS INTEGER) AS message_id, i.sort_key
        FROM registry_items i JOIN container_keys k USING (container_id)""",
    """CREATE VIEW block_members AS
        SELECT k.chat_id, k.message_id, b.block_id, b.position FROM overlay_block_members b
        JOIN item_keys k USING (item_id)""",
    """CREATE VIEW message_tags AS
        SELECT k.chat_id, k.message_id, o.tag FROM overlay_message_tags o JOIN item_keys k USING (item_id)
        WHERE o.added = 1 AND o.id = (SELECT max(id) FROM overlay_message_tags WHERE item_id = o.item_id
                                      AND tag = o.tag)""",
    """CREATE VIEW chat_settings AS
        SELECT k.chat_id, o.name, o.value FROM overlay_chat_settings o JOIN container_keys k USING (container_id)
        WHERE o.id = (SELECT max(id) FROM overlay_chat_settings WHERE container_id = o.container_id
                      AND name = o.name)""",
]


class _Ids:
    """The registry as this transition fills it."""

    def __init__(self, db: sqlite3.Connection, source_no: int) -> None:
        self.db, self.source_no = db, source_no
        self.boxes = {int(e): c for e, c in db.execute("SELECT external_id, container_id FROM registry_containers")}
        self.items = {
            (c, int(e)): i for c, e, i in db.execute("SELECT container_id, external_id, item_id FROM registry_items")
        }

    def box(self, chat_id: int) -> int:
        if chat_id not in self.boxes:
            self.boxes[chat_id] = self.db.execute(
                "INSERT INTO registry_containers (source_no, external_id) VALUES (?, ?)", (self.source_no, str(chat_id))
            ).lastrowid
        return self.boxes[chat_id]

    def item(self, chat_id: int, message_id: int) -> int:
        key = (self.box(chat_id), int(message_id))
        if key not in self.items:
            self.items[key] = self.db.execute(
                "INSERT INTO registry_items (container_id, external_id, sort_key) VALUES (?, ?, ?)",
                (key[0], str(key[1]), key[1]),
            ).lastrowid
        return self.items[key]


def _state_in_items(state: dict[str, Any], to_item: Callable[[int], int]) -> dict[str, Any]:
    """A block state (blocks.py's shape) with every message id made an item id."""
    return {
        "blocks": [
            {"anchor": to_item(b["anchor"]), "members": [to_item(m) for m in b["members"]]}
            for b in state.get("blocks", [])
        ],
        "separated": [[to_item(a), to_item(b)] for a, b in state.get("separated", [])],
        "unduplicated": [to_item(m) for m in state.get("unduplicated", [])],
        "collapsed": {str(to_item(int(k))): v for k, v in (state.get("collapsed") or {}).items()},
        "hidden": [to_item(m) for m in state.get("hidden", [])],
    }


def upgrade(db: sqlite3.Connection) -> None:
    run = db.execute
    for statement in REGISTRY:
        run(statement)
    saved = run("SELECT chat_id FROM chats WHERE kind = 'saved' LIMIT 1").fetchone()
    source_no = run(
        "INSERT INTO sources (kind, account, added_at) VALUES ('telegram', ?, datetime('now'))",
        (str(saved[0]) if saved else None,),
    ).lastrowid
    if source_no is None:  # typed optional, never after an INSERT that went through
        raise sqlite3.InterfaceError("the source was not added")
    # containers: the archived chats in the order they were first archived, then the other known chats
    run(
        "INSERT INTO registry_containers (source_no, external_id) SELECT ?, CAST(chat_id AS TEXT) FROM "
        "(SELECT chat_id, min(date) AS first FROM messages GROUP BY chat_id) ORDER BY first, chat_id",
        (source_no,),
    )
    run(
        "INSERT OR IGNORE INTO registry_containers (source_no, external_id) SELECT ?, CAST(chat_id AS TEXT) "
        "FROM chats ORDER BY chat_id",
        (source_no,),
    )
    run(
        "INSERT INTO registry_items (container_id, external_id, sort_key) SELECT c.container_id, "
        "CAST(m.message_id AS TEXT), m.message_id FROM messages m JOIN registry_containers c "
        "ON c.external_id = CAST(m.chat_id AS TEXT) ORDER BY c.container_id, m.message_id"
    )
    ids = _Ids(db, source_no)

    for table in TABLES:
        run(f"ALTER TABLE {table} RENAME TO {table}_33")
    for statement in (
        "DROP VIEW IF EXISTS message_tags",
        "DROP VIEW IF EXISTS chat_settings",
        "DROP INDEX IF EXISTS overlay_blocks_by_chat",
        "DROP INDEX IF EXISTS overlay_block_members_by_block",
        "DROP INDEX IF EXISTS overlay_block_log_by_chat",
        "DROP INDEX IF EXISTS overlay_message_tags_by_message",
        "DROP INDEX IF EXISTS overlay_chat_settings_by_chat",
    ):
        run(statement)
    for statement in OVERLAY:
        run(statement)

    for block_id, chat, anchor, updated in run(
        "SELECT block_id, chat_id, anchor_id, updated_at FROM overlay_blocks_33"
    ).fetchall():
        run(
            "INSERT INTO overlay_blocks VALUES (?, ?, ?, ?)", (block_id, ids.box(chat), ids.item(chat, anchor), updated)
        )
    for chat, message, block_id, position in run(
        "SELECT chat_id, message_id, block_id, position FROM overlay_block_members_33"
    ).fetchall():
        run(
            "INSERT INTO overlay_block_members VALUES (?, ?, ?, ?)",
            (ids.item(chat, message), ids.box(chat), block_id, position),
        )
    for chat, before, after, decided in run(
        "SELECT chat_id, before_id, after_id, decided_at FROM overlay_separations_33"
    ).fetchall():
        run(
            "INSERT INTO overlay_separations VALUES (?, ?, ?, ?)",
            (ids.box(chat), ids.item(chat, before), ids.item(chat, after), decided),
        )
    for row in run(
        "SELECT id, chat_id, at, how, action, request, before, after, undone_by FROM overlay_block_log_33"
    ).fetchall():
        number, chat = row[0], row[1]

        def to_item(message: int, chat: int = chat) -> int:
            return ids.item(chat, message)

        before = json.dumps(_state_in_items(json.loads(row[6]), to_item))
        after = json.dumps(_state_in_items(json.loads(row[7]), to_item))
        run(
            "INSERT INTO overlay_block_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (number, ids.box(chat), row[2], row[3], row[4], row[5], before, after, row[8]),
        )
    for chat, message, decided in run("SELECT chat_id, message_id, decided_at FROM overlay_unduplicated_33").fetchall():
        run("INSERT INTO overlay_unduplicated VALUES (?, ?, ?)", (ids.item(chat, message), ids.box(chat), decided))
    for chat, message, collapsed, hidden, decided in run(
        "SELECT chat_id, message_id, collapsed, hidden, decided_at FROM overlay_message_view_33"
    ).fetchall():
        run(
            "INSERT INTO overlay_message_view VALUES (?, ?, ?, ?, ?)",
            (ids.item(chat, message), ids.box(chat), collapsed, hidden, decided),
        )
    for number, chat, message, tag, added, at, how in run(
        "SELECT id, chat_id, message_id, tag, added, at, how FROM overlay_message_tags_33"
    ).fetchall():
        run(
            "INSERT INTO overlay_message_tags VALUES (?, ?, ?, ?, ?, ?)",
            (number, ids.item(chat, message), tag, added, at, how),
        )
    for number, chat, name, value, at, how in run(
        "SELECT id, chat_id, name, value, at, how FROM overlay_chat_settings_33"
    ).fetchall():
        run(
            "INSERT INTO overlay_chat_settings VALUES (?, ?, ?, ?, ?, ?)", (number, ids.box(chat), name, value, at, how)
        )

    for table in TABLES:
        run(f"DROP TABLE {table}_33")
    for statement in INDEXES_AND_VIEWS:
        run(statement)


ARCHIVE[34] = upgrade
