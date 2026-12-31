"""Checking the stored files against what their source declared: `kept telegram verify-files [--deep] [--repair]`.

A reused TDLib file id could once store a different file under a message (the id named another file; the permanent
id is now compared on the first answer, sync.py). What gives such a file away, without asking Telegram:
- **size**: a stored file whose size is not the one Telegram declared for it (3,927 of 3,928 files matched exactly
  on 2026-12-14);
- **type**: a "video" that is a picture, or the reverse (from the stored file's header, probe.py);
- **missing**: a file kept beside the archive that is no longer on disk;
- **corrupt** (--deep): contents whose SHA-256 is no longer their name (reads every file: minutes for many GB).
--repair puts the files found back in the download queue (their id renewed, the download checked by permanent id).
"""

import hashlib
import sqlite3
from datetime import UTC, datetime
from typing import Any

from kept.core import units
from kept.store import media

TYPE_MISMATCH = (
    "((f.role LIKE '%video%' AND i.format IN ('JPEG', 'PNG', 'WebP', 'GIF')) OR "
    "(f.role LIKE '%photo' AND i.format IN ('MP4', 'MOV', 'WebM')))"
)


def check(db: sqlite3.Connection, deep: bool = False, elsewhere: bool = False) -> dict[str, list[dict[str, Any]]]:
    """The stored files that look wrong, by kind of problem. The files on the other disk (D256) only with `elsewhere`
    (the health check, Q307: the Doctor's routine look would read 24,000 files over the network): quick, those
    missing or of another size there; `deep`, every hash, worked out on the other disk over SSH when it is set up."""
    found: dict[str, list[dict[str, Any]]] = {"size": [], "type": [], "missing": [], "corrupt": []}
    columns = (
        "f.chat_id, f.message_id, f.unique_id, f.role, f.size AS declared, m.size AS stored, m.sha256, m.extension"
    )
    for r in db.execute(
        f"SELECT {columns} FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored' "
        "AND f.size > 0 AND f.size != m.size"
    ):
        found["size"].append(dict(r))
    for r in db.execute(
        f"SELECT {columns} FROM message_files f JOIN media m USING (sha256) JOIN media_info i USING "
        f"(sha256) WHERE f.status = 'stored' AND {TYPE_MISMATCH}"
    ):
        found["type"].append(dict(r))
    from kept.store import otherdisk

    over_ssh: dict[str, list[dict[str, Any]]] = {}  # a place's files whose hash is worked out there
    for r in db.execute(
        f"SELECT {columns}, m.storage, m.place FROM message_files f JOIN media m USING (sha256) "
        "WHERE f.status = 'stored' AND m.storage = 'file'"
    ):
        if r["place"] and (not elsewhere or not otherdisk.reachable(r["place"])):  # away is not missing (D256)
            continue
        path = media.file_path(r["sha256"], r["extension"], r["place"])
        if not path.exists():
            found["missing"].append(dict(r))
        elif r["place"] and path.stat().st_size != r["stored"]:
            found["corrupt"].append(dict(r))
        elif deep and r["place"] and _ssh_rules() is not None:
            over_ssh.setdefault(r["place"], []).append(dict(r))
        elif deep:
            digest = hashlib.sha256()
            with open(path, "rb") as handle:
                while chunk := handle.read(1 << 20):
                    digest.update(chunk)
            if digest.hexdigest() != r["sha256"]:
                found["corrupt"].append(dict(r))
    for place, rows in over_ssh.items():
        found["corrupt"] += _hashed_there(place, rows)
    return found


def _ssh_rules() -> Any:
    """The media settings when copies can be checked on the other disk over SSH, else None."""
    from kept.core import settings
    from kept.store import otherdisk

    rules = settings.load().media
    return rules if otherdisk.ssh_ready(rules) else None


def _hashed_there(place: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Those of a place's files whose SHA-256, worked out there over SSH in batches, is not theirs; a batch SSH did
    not answer for is read here instead."""
    from kept.store import otherdisk

    rules, wrong = _ssh_rules(), []
    unique = {r["sha256"]: r for r in rows}
    files = [(media.place_relative(s, r["extension"]), r["stored"], s) for s, r in unique.items()]
    for i in range(0, len(files), otherdisk.SSH_BATCH):
        part = files[i : i + otherdisk.SSH_BATCH]
        hashes = otherdisk.hashes_over_ssh(rules, [(rel, size) for rel, size, _ in part])
        for rel, _, sha in part:
            digest = hashes.get(rel) or media.hash_of_path(media.file_path(sha, unique[sha]["extension"], place))
            if digest != sha:
                wrong += [r for r in rows if r["sha256"] == sha]
    return wrong


def repair(db: sqlite3.Connection, found: dict[str, list[dict[str, Any]]]) -> int:
    """Put the files found back in the download queue; the caller commits. Returns how many."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    done = set()
    for kind, rows in found.items():
        for r in rows:
            key = (r["chat_id"], r["message_id"], r["unique_id"])
            if key in done:
                continue
            done.add(key)
            db.execute(
                "UPDATE message_files SET status = 'pending', sha256 = NULL, tdlib_file_id = 0, error = ?, "
                "updated_at = ? WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
                (f"verify: stored file failed the {kind} check", now, *key),
            )
    return len(done)


def report(found: dict[str, list[dict[str, Any]]], total: int, deep: bool) -> str:
    """The findings in words, one line per problem kind and per file."""
    lines = [f"Checked {units.count(total, 'stored file')}" + (" (contents re-hashed)" if deep else "") + "."]
    words = {
        "size": "size is not the one Telegram declared",
        "type": "type contradicts its role",
        "missing": "file missing from where it is kept (here, or the other disk)",
        "corrupt": "contents no longer match their checksum",
    }
    for kind, rows in found.items():
        if kind == "corrupt" and not deep:
            continue
        lines.append(f"  {words[kind]}: {units.count(len(rows))}")
        for r in rows[:20]:
            detail = (
                f"declared {units.size(r['declared'])}, stored {units.size(r['stored'])}"
                if kind == "size"
                else r["sha256"][:12]
            )
            lines.append(f"    chat {r['chat_id']} #{r['message_id'] >> 20} · {r['role']} · {detail}")
        if len(rows) > 20:
            lines.append(f"    … and {len(rows) - 20} more")
    return "\n".join(lines)
