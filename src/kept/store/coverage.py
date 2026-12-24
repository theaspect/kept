"""Which stretches of a chat's history the archive has read completely, and where the gaps are.

Every sync run records the span of message ids it went through (newest first, page by page), saved after each page
so an interrupted run keeps what it read. Spans that overlap join; two archived messages in different spans have a
gap between them: some run stopped before reaching the other's messages. A span that reached the chat's first
message has no older history missing; one that started at the newest message of the time knows nothing newer then.
Messages archived before tracking began are in no span: their coverage is unknown, not a gap.
"""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from kept.store import ids


@dataclass
class Span:
    low: int  # oldest message id read
    high: int  # newest message id read
    to_start: bool  # the run reached the chat's first message: nothing older is missing
    at_newest: bool  # the run started at the newest message of its time
    checked_at: str  # when the newest part was read (UTC, ISO 8601)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def start(db: sqlite3.Connection, chat_id: int, first_id: int, at_newest: bool) -> int:
    """A new run's span, from its first message. Returns the run's id. The caller commits."""
    now = _now()
    return ids.inserted(
        db.execute(
            "INSERT INTO sync_coverage (chat_id, low_id, high_id, to_start, at_newest, started_at, "
            "updated_at) VALUES (?, ?, ?, 0, ?, ?, ?)",
            (chat_id, first_id, first_id, int(at_newest), now, now),
        )
    )


def extend(
    db: sqlite3.Connection, run_id: int, low: int, high: int, to_start: bool = False, finished: bool = False
) -> None:
    """Widen the run's span to what it has read so far. The caller commits."""
    db.execute(
        "UPDATE sync_coverage SET low_id = min(low_id, ?), high_id = max(high_id, ?), "
        "to_start = max(to_start, ?), finished = max(finished, ?), updated_at = ? WHERE id = ?",
        (low, high, int(to_start), int(finished), _now(), run_id),
    )


def spans(db: sqlite3.Connection, chat_id: int) -> list[Span]:
    """The chat's read spans, overlapping ones joined, oldest first."""
    rows = db.execute(
        "SELECT low_id, high_id, to_start, at_newest, updated_at FROM sync_coverage WHERE chat_id = ? "
        "ORDER BY low_id, high_id DESC",
        (chat_id,),
    ).fetchall()
    joined: list[Span] = []
    for low, high, to_start, at_newest, updated_at in rows:
        if joined and low <= joined[-1].high:  # overlapping: one stretch read without a hole
            last = joined[-1]
            if high > last.high or (high == last.high and updated_at > last.checked_at):
                last.high, last.at_newest, last.checked_at = high, bool(at_newest), updated_at
            last.to_start = last.to_start or (bool(to_start) and low == last.low)
        else:
            joined.append(Span(low, high, bool(to_start), bool(at_newest), updated_at))
    return joined


def share_of_time(db: sqlite3.Connection, chat_id: int, first_date: int, newest_date: int) -> float | None:
    """How much of the chat's history is archived, by time: the part of [its first message, its newest] its read
    stretches cover (a stretch that reached the start covers back to the first message). The reading bar against the
    whole chat (the user, 2026-12-16: "why 69 if there are 15k messages?"). None without a span of time to measure."""
    if not first_date or newest_date <= first_date:
        return None
    covered: list[tuple[int, int]] = []
    for span in spans(db, chat_id):
        low, high = db.execute(
            "SELECT min(date), max(date) FROM messages WHERE chat_id = ? AND message_id BETWEEN ? AND ?",
            (chat_id, span.low, span.high),
        ).fetchone()
        if low is None:
            continue
        covered.append((first_date if span.to_start else max(first_date, low), min(newest_date, high)))
    total, end = 0, first_date
    for low, high in sorted(covered):  # joined by time: stretches may touch or overlap
        low = max(low, end)
        if high > low:
            total += high - low
            end = high
    return min(1.0, total / (newest_date - first_date))


def span_of(found: list[Span], message_id: int) -> Span | None:
    return next((s for s in found if s.low <= message_id <= s.high), None)


def gap_between(found: list[Span], older: int, newer: int) -> bool:
    """Both messages were read, but not by one stretch: something between them was never read."""
    a, b = span_of(found, older), span_of(found, newer)
    return a is not None and b is not None and a is not b


_untracked: dict[int, tuple[tuple, int]] = {}  # chat -> (what its count depends on, the count)


def summary(db: sqlite3.Connection, chat_id: int, messages: int | None = None) -> dict:
    """For the chat's status: tracked at all, complete, gaps, how far back it is loaded, when last checked.
    `messages`, the chat's count when the caller knows it: its messages outside the read stretches are counted again
    only when that count or the stretches change. Counted on each status poll, every 2 s while a sync runs, it read
    every chat's messages each time: a tenth of a second (85-BUG-PATTERNS 10)."""
    found = spans(db, chat_id)
    if not found:
        return {"tracked": False}
    # min and max apart: together in one SELECT, SQLite reads all of the chat's messages (60 ms for 41 chats each
    # status poll); each alone is one look at the index (1 ms for all, 2026-12-24)
    oldest = db.execute(
        "SELECT (SELECT min(message_id) FROM messages WHERE chat_id = ?1), "
        "(SELECT max(message_id) FROM messages WHERE chat_id = ?1)",
        (chat_id,),
    ).fetchone()
    first = span_of(found, oldest[0]) if oldest and oldest[0] is not None else None
    key = (messages, tuple(oldest or ()), tuple((s.low, s.high) for s in found))
    held = _untracked.get(chat_id)
    if messages is not None and held and held[0] == key:
        untracked = held[1]
    else:
        untracked = db.execute(
            "SELECT count(*) FROM messages WHERE chat_id = ? AND NOT ("
            + (" OR ".join("message_id BETWEEN ? AND ?" for _ in found))
            + ")",
            (chat_id, *[x for s in found for x in (s.low, s.high)]),
        ).fetchone()[0]
        _untracked[chat_id] = (key, untracked)
    return {
        "tracked": True,
        "gaps": len(found) - 1,
        "to_start": bool(first and first.to_start),
        "low": found[0].low,
        "checked_at": max(s.checked_at for s in found),
        "untracked": untracked,
        "complete": len(found) == 1 and found[0].to_start and untracked == 0,
    }
