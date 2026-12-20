"""Videos kept more than once at different encodings (D096): the same clip as different files, so the exact-copy
rule (one file per SHA-256) cannot merge them. Found two ways:

- inside one message: a post's own video and the same clip in its link preview, mirror or translation tab (the same
  length, within LENGTH_SLACK seconds);
- across messages: two posts' own videos whose previews look the same (Telegram's tiny preview, its fingerprint within
  FINGERPRINT_BITS bits) and whose lengths agree.

Only counted for now (what the Doctor reports: how much keeping the best copy of each would free); removing the
others is a to-do (30-TODO). The best copy: the highest resolution, then the biggest file. The match is by look and
length, not by content: two different clips with the same first frame and length would pair up."""

import sqlite3
from collections import defaultdict
from itertools import pairwise
from typing import Any

LENGTH_SLACK = 1.0  # seconds
FINGERPRINT_BITS = 2  # of the preview's 64-bit fingerprint
OWN_ROLES = ("video.video", "animation.animation", "video")


def _videos(db: sqlite3.Connection) -> list[tuple]:
    """(chat, message, sha256, role, bytes, pixels, seconds) of every stored video with a known length."""
    return db.execute(
        "SELECT f.chat_id, f.message_id, f.sha256, f.role, m.size, i.width * i.height, i.seconds FROM message_files f "
        "JOIN media m USING (sha256) JOIN media_info i USING (sha256) WHERE f.status = 'stored' AND "
        "m.mime LIKE 'video/%' AND i.seconds > 0"
    ).fetchall()


def groups(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """Each clip kept as more than one file: {files: {sha256: (bytes, pixels, seconds)}, chats: {chat: [sha256]}}."""
    rows = _videos(db)
    info = {sha: (size, pixels or 0, seconds) for _, _, sha, _, size, pixels, seconds in rows}
    parent = {sha: sha for sha in info}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def join(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    per_message: dict[tuple[int, int], list[str]] = defaultdict(list)
    for chat, message, sha, *_ in rows:
        per_message[(chat, message)].append(sha)
    for shas in per_message.values():  # inside one message: the same length
        shas = sorted(set(shas), key=lambda s: info[s][2])
        for a, b in pairwise(shas):
            if info[b][2] - info[a][2] <= LENGTH_SLACK:
                join(a, b)
    prints = {
        (c, m): fp + (1 << 63)
        for c, m, fp in db.execute(
            "SELECT chat_id, message_id, fingerprint FROM picture_fingerprints WHERE fingerprint IS NOT NULL"
        )
    }
    by_second: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for chat, message, sha, role, *_ in rows:  # across messages: a post's own video, by its preview and length
        if role in OWN_ROLES and (chat, message) in prints:
            by_second[round(info[sha][2])].append((sha, prints[(chat, message)]))
    for second, near in by_second.items():
        candidates = near + by_second.get(second + 1, [])
        for sha, fp in near:
            for other, other_fp in candidates:
                if (
                    other != sha
                    and bin(fp ^ other_fp).count("1") <= FINGERPRINT_BITS
                    and abs(info[sha][2] - info[other][2]) <= LENGTH_SLACK
                ):
                    join(sha, other)
    clips: dict[str, dict[str, Any]] = {}
    for chat, _message, sha, *_ in rows:
        clip = clips.setdefault(find(sha), {"files": {}, "chats": defaultdict(set)})
        clip["files"][sha] = info[sha]
        clip["chats"][chat].add(sha)
    return [c for c in clips.values() if len(c["files"]) > 1]


def best(files: dict[str, tuple]) -> str:
    """The copy to keep: the highest resolution, then the biggest file."""
    return max(files, key=lambda sha: (files[sha][1], files[sha][0]))


def summary(db: sqlite3.Connection) -> dict[str, Any]:
    """How many clips are kept more than once, the extra files, and what keeping the best of each would free; by
    chat (a chat counts the extra copies it holds)."""
    found = groups(db)
    extra_bytes, extra_files, resolutions = 0, 0, 0
    by_chat: dict[int, int] = defaultdict(int)
    for clip in found:
        keep = best(clip["files"])
        extra = [sha for sha in clip["files"] if sha != keep]
        extra_files += len(extra)
        extra_bytes += sum(clip["files"][sha][0] for sha in extra)
        resolutions += len({pixels for _, pixels, _ in clip["files"].values()}) > 1
        for chat, shas in clip["chats"].items():
            by_chat[chat] += len(shas & set(extra))
    return {
        "clips": len(found),
        "extra_files": extra_files,
        "extra_bytes": extra_bytes,
        "at_other_resolutions": resolutions,
        "by_chat": {c: n for c, n in by_chat.items() if n},
    }
