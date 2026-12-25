"""Archive schema 41 -> 42: a rich message's words in its versions' `text` (D199). Telegram's rich messages
(messageRichMessage: a post of an Instant View's page blocks) were kept whole, but their text, which the search by
meaning embeds, was empty: their words are in the blocks, which `plain_text` did not read. Each such version's
text gets its blocks' words, after what it had (a reply's quote). 6 versions on the user's archive.

- From: schema 41. To: schema 42 (no table changes: values only).
- Introduced in: 1.2.0.
- Remove: at the first MAJOR release after the next MINOR (70-RELEASES, the support window).
"""

import json
import sqlite3
from typing import Any

from kept.transitional import ARCHIVE


def _words(blocks: Any) -> str:
    """The blocks' words, each block's on its own line (raw_messages.rich_message_text as of 1.1.0)."""
    lines: list[list[str]] = []

    def walk(value: Any, line: list[str]) -> None:
        if isinstance(value, list):
            for v in value:
                walk(v, line)
            return
        if not isinstance(value, dict):
            return
        kind = value.get("@type", "")
        if kind == "richTextPlain":
            line.append(value.get("text") or "")
        elif kind == "richTextMathematicalExpression":
            line.append(value.get("expression") or "")
        elif kind.startswith("pageBlock"):
            own: list[str] = []
            lines.append(own)
            for v in value.values():
                walk(v, own)
        else:
            for v in value.values():
                walk(v, line)

    walk(blocks, [])
    return "\n".join(t for t in ("".join(line).strip() for line in lines) if t)


def _upgrade(db: sqlite3.Connection) -> None:
    rows = db.execute(
        "SELECT rowid, text, raw FROM message_versions WHERE content_type = 'messageRichMessage'"
    ).fetchall()
    for rowid, text, raw in rows:
        words = _words(((json.loads(raw).get("content") or {}).get("message") or {}).get("blocks") or [])
        if words and words not in (text or ""):
            db.execute(
                "UPDATE message_versions SET text = ? WHERE rowid = ?",
                ("\n".join(t for t in (text, words) if t), rowid),
            )


ARCHIVE[42] = _upgrade
