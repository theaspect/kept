"""Resources and their projections (D236, 20-technical/30-DATA-MODEL): what a producer made of a resource, kept per
resource, so the same text in five chats is translated once.

- A **resource**: a text (`texts`, by the hash of its words), a file (its SHA-256), an item (`<chat>:<message>`), a
  page (its canonical URL). A **projection**: `(resource, kind, language)` made by a producer at its strength and
  version: `ok` with its value, `unavailable` (the producer has none: never asked again at that version), `error`
  (asked again a day later).
- **Producers are services** (plugpoints, OSGi's model): `Service(Producer(...), ranking=strength, properties=...)`
  under the name `projection-producer`, so `producers(kind)` gives them strongest first, as OSGi ranks services.
- **Strength** (the user: "если более мощная есть более простую можно пропустить"): a producer leaves a resource
  alone that has an `ok` projection of its kind and language from another producer at least as strong; a stronger
  one still comes after a weaker one, and both are kept. A stronger one's `unavailable` or `error` does not count.
- In `archive.sqlite` (Q284: backed up): a projection can be made again, at hours of the graphics card.
"""

import hashlib
import sqlite3
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from kept.core import registry

TEXT, FILE, ITEM, PAGE = "text", "file", "item", "page"  # the kinds of resource
OK, UNAVAILABLE, ERROR = "ok", "unavailable", "error"
RETRY_AFTER = timedelta(days=1)  # an error is asked again this long after
SERVICE = "projection-producer"  # the service name producers are published under
PART = 500  # resource keys in one statement


@dataclass(frozen=True)
class Producer:
    """One way of making projections of one kind: its name, its strength (higher is better), its version (a newer
    one makes its projections again), and the kinds of resource it takes."""

    kind: str  # what it makes: "translation"
    name: str  # "qwen-4b", "grok"
    strength: int
    version: str
    takes: tuple[str, ...] = (TEXT,)
    title: str = ""  # for people: "Qwen3.5-4B on this PC"
    tab: str = ""  # a tab of its projections, after the language: "this PC" ("🇷🇺 Russian · this PC"), "Grok"


def service(producer: Producer) -> registry.Service:
    """The producer as a module publishes it: ranked by its strength, its kind and what it takes as properties."""
    return registry.Service(
        producer,
        ranking=producer.strength,
        properties={
            "kind": producer.kind,
            "producer": producer.name,
            "version": producer.version,
            "takes": list(producer.takes),
        },
    )


def producers(kind: str, takes: str | None = None) -> list[Producer]:
    """The published producers of a kind (and taking that kind of resource), strongest first."""
    wanted = registry.Filter.all(
        f"(kind={registry.Filter.escape(kind)})", f"(takes={registry.Filter.escape(takes)})" if takes else None
    )
    return [p for p in registry.services(SERVICE, wanted) if isinstance(p, Producer)]


# ---------------------------------------------------------------- text resources


def text_key(text: str) -> str:
    """A text's identity: the SHA-256 of its words (Unicode NFC, without spaces at either end)."""
    return hashlib.sha256(unicodedata.normalize("NFC", text).strip().encode("utf-8")).hexdigest()


def remember_text(db: sqlite3.Connection, text: str, language: str = "") -> str:
    """The text as a resource (kept once, with its language when known); its key. The caller commits."""
    key = text_key(text)
    db.execute(
        "INSERT INTO texts (text_hash, text, language, first_seen) VALUES (?, ?, ?, ?) ON CONFLICT (text_hash) DO "
        "UPDATE SET language = excluded.language WHERE texts.language = '' AND excluded.language != ''",
        (key, unicodedata.normalize("NFC", text).strip(), language, _now()),
    )
    return key


def languages_of(db: sqlite3.Connection, texts: list[str]) -> dict[str, str]:
    """Each text's language as kept with it (`remember_text`), for those that have one."""
    keys = {text_key(t): t for t in texts}
    wanted = list(keys)
    found = {}
    for start in range(0, len(wanted), PART):
        part = wanted[start : start + PART]
        for key, language in db.execute(
            f"SELECT text_hash, language FROM texts WHERE language != '' AND text_hash IN ({','.join('?' * len(part))})",
            part,
        ):
            found[keys[key]] = language
    return found


def text_of(db: sqlite3.Connection, key: str) -> str | None:
    row = db.execute("SELECT text FROM texts WHERE text_hash = ?", (key,)).fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------- what is left, and keeping an answer


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def left(
    db: sqlite3.Connection, producer: Producer, resource: str, keys: Iterable[str], language: str = ""
) -> list[str]:
    """The keys this producer still has to make a projection of (in their order, once each): none at least as strong
    from another producer, and its own not settled (ok or unavailable at its version, an error under a day old)."""
    wanted = list(dict.fromkeys(keys))
    known: dict[str, list[tuple[str, int, str, str, str]]] = {}
    for i in range(0, len(wanted), PART):
        part = wanted[i : i + PART]
        for key, name, strength, version, status, made_at in db.execute(
            "SELECT resource_key, producer, strength, version, status, made_at FROM projections WHERE "
            f"resource_kind = ? AND kind = ? AND language = ? AND resource_key IN ({','.join('?' * len(part))})",
            (resource, producer.kind, language, *part),
        ):
            known.setdefault(key, []).append((name, strength, version, status, made_at))
    since = (datetime.now(UTC) - RETRY_AFTER).isoformat(timespec="seconds")
    found = []
    for key in wanted:
        rows = known.get(key, [])
        if any(n != producer.name and s >= producer.strength and st == OK for n, s, _, st, _ in rows):
            continue  # a producer at least as strong made it
        own = next(((v, st, at) for n, _, v, st, at in rows if n == producer.name), None)
        if own is not None:
            version, status, made_at = own
            if status in (OK, UNAVAILABLE) and version == producer.version:
                continue
            if status == ERROR and version == producer.version and made_at > since:
                continue
        found.append(key)
    return found


def keep(
    db: sqlite3.Connection,
    producer: Producer,
    resource: str,
    key: str,
    status: str,
    value: str | None = None,
    detail: str = "",
    language: str = "",
    at: str | None = None,
) -> None:
    """One answer of a producer for a resource, replacing its earlier one; an earlier answer it replaces with another
    value is kept in `projection_history` (D252: an article looked at again keeps every version). `at`: when it was
    made (a capture's time), now by default; the same ok answer again keeps the time it was first made. The caller
    commits."""
    at = at or _now()
    if status not in (OK, UNAVAILABLE, ERROR):
        raise ValueError(f"a projection's status is ok, unavailable or error, not {status!r}")
    db.execute(  # an ok answer replaced by another, or by none: kept
        "INSERT INTO projection_history (resource_kind, resource_key, kind, language, producer, version, value, "
        "made_at, replaced_at, detail) SELECT resource_kind, resource_key, kind, language, producer, version, value, "
        "made_at, ?, detail FROM projections WHERE resource_kind = ? AND resource_key = ? AND kind = ? AND language = ? "
        "AND producer = ? AND status = 'ok' AND (? != 'ok' OR value IS NOT ?)",
        (at, resource, key, producer.kind, language, producer.name, status, value),
    )
    db.execute(
        "INSERT INTO projections (resource_kind, resource_key, kind, language, producer, strength, version, status, "
        "detail, value, made_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (resource_kind, resource_key, "
        "kind, language, producer) DO UPDATE SET strength = excluded.strength, version = excluded.version, status = "
        "excluded.status, value = excluded.value, detail = CASE WHEN excluded.status = 'ok' AND projections.status = "
        "'ok' AND projections.value IS excluded.value THEN projections.detail ELSE excluded.detail END, made_at = CASE "
        "WHEN excluded.status = 'ok' AND projections.status = 'ok' AND projections.value IS excluded.value THEN "
        "projections.made_at ELSE excluded.made_at END",
        (resource, key, producer.kind, language, producer.name, producer.strength, producer.version, status, detail,
         value, at),
    )  # fmt: skip


def made_of(db: sqlite3.Connection, resource: str, keys: list[str], kind: str) -> dict[str, list[dict[str, Any]]]:
    """Many resources' `ok` projections of a kind, in one query (a page of cards): key -> each in any language, the
    strongest first."""
    found: dict[str, list[dict[str, Any]]] = {}
    for start in range(0, len(keys), 500):
        part = keys[start : start + 500]
        for key, language, p, s, v, value, detail, at in db.execute(
            "SELECT resource_key, language, producer, strength, version, value, detail, made_at FROM projections WHERE "
            f"resource_kind = ? AND kind = ? AND status = 'ok' AND resource_key IN ({', '.join('?' * len(part))}) "
            "ORDER BY strength DESC, producer",
            (resource, kind, *part),
        ):
            found.setdefault(key, []).append(
                {
                    "language": language,
                    "producer": p,
                    "strength": s,
                    "version": v,
                    "value": value,
                    "detail": detail,
                    "made_at": at,
                }  # fmt: skip
            )
    return found


def made(db: sqlite3.Connection, resource: str, key: str, kind: str, language: str = "") -> list[dict[str, Any]]:
    """A resource's `ok` projections of a kind and language, the strongest first: what a card or a search shows."""
    return [
        {"producer": p, "strength": s, "version": v, "value": value, "made_at": at, "detail": said}
        for p, s, v, value, at, said in db.execute(
            "SELECT producer, strength, version, value, made_at, detail FROM projections WHERE resource_kind = ? AND "
            "resource_key = ? AND kind = ? AND language = ? AND status = 'ok' ORDER BY strength DESC, producer",
            (resource, key, kind, language),
        )
    ]


def history(db: sqlite3.Connection, resource: str, key: str, kind: str) -> list[dict[str, Any]]:
    """A resource's earlier answers of a kind (`projection_history`), the oldest first: {producer, version, value,
    made_at, replaced_at, detail, id}."""
    return [
        {"id": i, "producer": p, "version": v, "value": value, "made_at": at, "replaced_at": gone, "detail": said}
        for i, p, v, value, at, gone, said in db.execute(
            "SELECT id, producer, version, value, made_at, replaced_at, detail FROM projection_history WHERE "
            "resource_kind = ? AND resource_key = ? AND kind = ? ORDER BY made_at, id",
            (resource, key, kind),
        )
    ]


# in costly/projections.sqlite, attached as `costly` (D254): days of the graphics card to make again, apart from the
# archive; the queries name the tables alone and SQLite finds them there
HISTORY = """
CREATE TABLE IF NOT EXISTS costly.projection_history (  -- a projection's earlier answers, replaced by another (D252)
        id              INTEGER PRIMARY KEY,
        resource_kind   TEXT NOT NULL,
        resource_key    TEXT NOT NULL,
        kind            TEXT NOT NULL,
        language        TEXT NOT NULL DEFAULT '',
        producer        TEXT NOT NULL,
        version         TEXT NOT NULL,
        value           TEXT,
        made_at         TEXT NOT NULL,
        replaced_at     TEXT NOT NULL,
        detail          TEXT NOT NULL DEFAULT ''  -- as it was: a page's answer names its capture ("capture 12")
    );
CREATE INDEX IF NOT EXISTS costly.projection_history_of ON projection_history (resource_kind, resource_key, kind);
"""

SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS costly.texts (      -- a text as a resource (D236): its words once, by their hash
        text_hash   TEXT PRIMARY KEY,          -- projections.text_key: the SHA-256 of its words (NFC, trimmed)
        text        TEXT NOT NULL,
        language    TEXT NOT NULL DEFAULT '',  -- its language when its source said or a check found ("en")
        first_seen  TEXT NOT NULL
    );

CREATE TABLE IF NOT EXISTS costly.projections (  -- what a producer made of a resource (D236)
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
    + HISTORY
)
