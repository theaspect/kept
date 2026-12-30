"""Liked posts, previewed (Q127, Q156, Q157, D138). An X export holds a liked post as its text and link only. Two
background steps (network work: low power, D132), paced one request at a time by the module's limits, with a generic
User-Agent (nothing about the user):

- `PreviewStep` asks FxEmbed's API once per liked post (`GET api.fxtwitter.com/2/status/{id}`): who wrote it, when,
  the full text, its pictures and videos. The answer becomes a newer version of the like (the export's version stays,
  and a later import of the same export sees nothing new: `posts.content_of` leaves the preview out); a deleted,
  private or suspended post is marked so and never asked again. Every answer is kept as a link capture (kind
  `x_post`); an error is asked again a day later, and five in a row end the step for the run (the service is down).
- `FileStep` downloads the pictures and videos into the media store: from X's own file servers (pbs.twimg.com,
  video.twimg.com), then from FxEmbed's copy when Settings allow it (`links.x_files_via_fxembed`). A file that could
  not be fetched is tried again a day later.
"""

import contextlib
import hashlib
import json
import logging
import re
import sqlite3
import tempfile
import urllib.error
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from kept.core import config, space, web
from kept.core.settings import Settings, Translation
from kept.sources.x import posts
from kept.store import captures

if TYPE_CHECKING:
    from kept.steps.pipeline import Work

log = logging.getLogger("kept.x.previews")

API = "https://api.fxtwitter.com/2/status/{id}"
FX_FILE = "https://d.fxtwitter.com/i/status/{id}/{kind}/{n}"  # FxEmbed's copy of a post's n-th photo or video
USER_AGENT = "kept archiver"
CAPTURE = "x_post"
FILE_KEY = "xpost:"  # message_files.unique_id of a previewed post's file: the prefix, then its address
IN_A_ROW = 5  # errors in a row that end a step's run: the service is down, nothing more is asked this time
RETRY_AFTER = "-1 day"  # an error or a failed file is tried again this long after
TRIES = captures.TRIES  # then skipped and passed over: a post becomes unavailable, a file gone, each saying why


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def ask(x_id: str, language: str = "") -> tuple[str, str, dict[str, Any] | None]:
    """(status, detail, post) of one API call: "ok" with the post, "unavailable" (deleted, private, suspended: never
    asked again) or "error" (asked again a day later). With a `language`, the post comes with its translation into
    it (`translation`, D141)."""
    url = API.format(id=x_id) + (f"?lang={language}" if language else "")
    try:
        found = json.loads(web.get(url, {"User-Agent": USER_AGENT, "Accept": "application/json"}, "FxEmbed"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return "unavailable", "404: FxEmbed has no such post", None
        if e.code in (401, 403):  # X shows it only to someone logged in (a protected account, a sensitive post): it
            # stays so. As an error it was asked again daily, and five in a row stopped every other post's turn
            # (133 of 159 answers on 2026-12-25)
            said = ""
            with contextlib.suppress(ValueError, OSError, AttributeError):
                said = str((json.loads(e.read() or b"{}") or {}).get("message") or "")[:80]
            return "unavailable", f"{e.code}: X shows it only when logged in" + (f" ({said})" if said else ""), None
        return "error", f"{e.code} {e.reason}", None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        return "error", str(e)[:200], None
    status = found.get("status") if isinstance(found, dict) else None
    if not isinstance(status, dict):
        return "error", "FxEmbed answered without the post", None
    if status.get("type") == "tombstone":
        return "unavailable", f"{status.get('reason') or 'unavailable'}: {status.get('message') or ''}"[:300], None
    return "ok", "", status


def original_size(url: str) -> str:
    """A picture's address on X's file server at its original size: one `name=orig`, whatever the address had.
    FxEmbed's addresses came to carry it already, and one more made `?name=orig&name=orig`, which X answers 404: all
    100 pictures tried on 2026-12-24, and the step stopped after 5 in a row."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "name"] + [("name", "orig")]
    return urlunsplit(parts._replace(query=urlencode(query)))


def files_of(post: dict[str, Any]) -> list[dict[str, Any]]:
    """A post's pictures and videos as the card draws them ({key, type, width, height}), with where to fetch each:
    `url` (X's file server: a picture at its original size, a video's best MP4) and `fx` (FxEmbed's copy)."""
    media = post.get("media") or {}
    found = []
    for n, photo in enumerate(media.get("photos") or [], 1):
        if photo.get("url"):
            found.append(
                {
                    "key": FILE_KEY + photo["url"],
                    "type": "animation" if photo.get("type") == "gif" else "photo",
                    "width": photo.get("width"),
                    "height": photo.get("height"),
                    "url": original_size(photo["url"]),
                    "fx": FX_FILE.format(id=post.get("id"), kind="photo", n=n),
                    "mime": "image/jpeg",
                    "size": 0,
                }
            )
    for n, video in enumerate(media.get("videos") or [], 1):
        mp4 = [f for f in video.get("formats") or [] if f.get("container") == "mp4" and f.get("url")]
        best = max(mp4, key=lambda f: f.get("bitrate") or 0)["url"] if mp4 else video.get("url")
        if best:
            found.append(
                {
                    "key": FILE_KEY + (video.get("url") or best),
                    "type": "animation" if video.get("type") == "gif" else "video",
                    "width": video.get("width"),
                    "height": video.get("height"),
                    "url": best,
                    "fx": FX_FILE.format(id=post.get("id"), kind="video", n=n),
                    "mime": "video/mp4",
                    "size": int(video.get("filesize") or 0),
                }
            )
    return found


def preview_of(post: dict[str, Any]) -> dict[str, Any]:
    """What the like keeps of the post: its author, time, full text, X's language for it and address."""
    author = post.get("author") or {}
    return {
        "text": post.get("text") or "",
        "created": int(post.get("created_timestamp") or 0),
        "url": post.get("url") or "",
        "lang": post.get("lang") or "",
        "author": {"name": author.get("name") or "", "screen_name": author.get("screen_name") or ""},
    }


def _versioned(db: sqlite3.Connection, chat: int, message: int, raw: dict[str, Any]) -> None:
    """The like with its preview, as a newer version (append-only, D009)."""
    from kept.sources.x import importer
    from kept.store import facts, versions

    latest = (
        db.execute(
            "SELECT max(version_no) FROM message_versions WHERE chat_id = ? AND message_id = ?", (chat, message)
        ).fetchone()[0]
        or 0
    )
    db.execute(
        "INSERT INTO message_versions (chat_id, message_id, version_no, captured_at, edit_date, content_type, "
        "content_hash, text, source, raw) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
        (
            chat,
            message,
            latest + 1,
            _now(),
            f"x{raw.get('kind', '')}",
            importer._digest(posts.content_of(raw)),
            posts.index_text(raw)[0],
            "FxEmbed",
            json.dumps(raw, ensure_ascii=False),
        ),
    )
    versions.index(db, chat, message, raw)
    facts.store(db, raw, latest + 1)


def keep_answer(
    db: sqlite3.Connection,
    chat: int,
    message: int,
    raw: dict[str, Any],
    status: str,
    detail: str,
    post: dict[str, Any] | None,
    language: Translation | None = None,
) -> None:
    """One answer kept: the capture always (an error too: asked again a day later); for a post, the like's newer
    version and its files to download, and its translation when asked with a `language` (D141). The caller
    commits."""
    x_id = str(raw.get("x_id") or "")
    if status == "error":
        before = db.execute(
            "SELECT count(*) FROM link_captures WHERE chat_id = ? AND message_id = ? AND kind = ? AND status = 'error'",
            (chat, message, CAPTURE),
        ).fetchone()[0]
        if before + 1 >= TRIES:
            status, detail = "unavailable", f"skipped after {TRIES} tries: {detail}"
    page = f"https://x.com/i/web/status/{x_id}"
    db.execute(
        "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, raw) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)",
        (chat, message, API.format(id=x_id), CAPTURE, page, _now(), status, detail or ""),
    )
    if status in ("ok", "unavailable"):  # FxEmbed's record is the post's page's (D252): the log keeps the attempt
        from kept.store import captures, projections

        said = json.dumps({"post": preview_of(post)}, ensure_ascii=False) if post else None
        projections.keep(
            db, captures.FXEMBED_POST, projections.PAGE, captures.page_of(page), status, said, detail or ""
        )
    if post is None:
        return
    files = files_of(post)
    for f in files:
        db.execute(
            "INSERT OR IGNORE INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, "
            "status, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0, 'pending', ?)",
            (chat, message, f["key"], f"x.{f['type']}", f["size"], f["mime"], _now()),
        )
    shown = [{k: f[k] for k in ("key", "type", "width", "height", "url", "fx") if f.get(k)} for f in files]
    _versioned(db, chat, message, {**raw, "preview": preview_of(post), "files": shown})
    if language is not None:
        from kept.sources.x import post_translations

        if post_translations.needs(post.get("lang"), post.get("text") or "", language.language):
            post_translations.keep_with_preview(db, chat, message, x_id, post, language)


LIKES = (
    "SELECT l.chat_id, l.message_id, l.raw FROM latest_versions l WHERE l.source IN ('x export', 'FxEmbed') "
    "AND json_extract(l.raw, '$.kind') = 'like' AND json_extract(l.raw, '$.preview') IS NULL "
    "AND NOT EXISTS (SELECT 1 FROM link_captures c WHERE c.chat_id = l.chat_id AND c.message_id = l.message_id "
    "AND c.kind = 'x_post' AND (c.status IN ('ok', 'unavailable') "
    f"OR julianday(c.captured_at) > julianday('now', '{RETRY_AFTER}')))"
)


def _key_chat(work: "Work") -> int:
    return int(work.key.split("|")[1].split(":")[0])


class PreviewStep:
    """Each liked post without its preview, asked of FxEmbed once (D138)."""

    name, phase, unit, batch = "x-previews", "previewing liked X posts", "posts", 1
    uses = ("net:api.fxtwitter.com",)
    power = "low"
    doctor = "liked X posts without their preview (author, pictures, videos)"
    accepts, produces = (), ("capture:x_post",)

    def __init__(self, chat_id: int | None = None, language: Translation | None = None) -> None:
        # language: the first of Settings' translation tabs, asked in the same request (D141)
        self.chat_id, self.language, self.errors = chat_id, language, 0

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int]:
        return _key_chat

    def pending(self, db: sqlite3.Connection) -> list:
        from kept.steps.pipeline import Work

        chat = " AND l.chat_id = ?" if self.chat_id is not None else ""
        return [
            Work(f"x|{c}:{m}", (c, m, json.loads(r)))
            for c, m, r in db.execute(LIKES + chat, (self.chat_id,) if self.chat_id is not None else ())
        ]

    def process(self, db: sqlite3.Connection, batch: list) -> list:
        from kept.steps.pipeline import Done

        if self.errors >= IN_A_ROW:
            raise RuntimeError(f"FxEmbed did not answer {IN_A_ROW} times in a row: asked again on a later run")
        found = []
        for work in batch:
            chat, message, raw = work.payload
            status, detail, post = ask(str(raw.get("x_id") or ""), self.language.language if self.language else "")
            self.errors = self.errors + 1 if status == "error" else 0
            found.append(Done(work.key, (chat, message, raw, status, detail, post, self.language)))
        return found

    def keep(self, db: sqlite3.Connection, done: list) -> None:
        for d in done:
            keep_answer(db, *d.result)
        db.commit()


class FileStep:
    """The previewed posts' pictures and videos, downloaded (D138): X's file servers first, then FxEmbed's copy when
    Settings allow it."""

    name, phase, unit, batch = "x-files", "downloading liked posts' pictures and videos", "files", 1
    uses = ("net:video.twimg.com",)
    power = "low"
    doctor = "liked X posts' pictures and videos not downloaded"
    accepts, produces = ("capture:x_post",), ("file:image", "file:video")

    def __init__(
        self, via_fxembed: bool = False, chat_id: int | None = None, room: Callable[[], int] | None = None
    ) -> None:
        self.via_fxembed, self.chat_id, self.errors = via_fxembed, chat_id, 0
        self.room = room  # bytes left above the disk's floor (core/space.py): none, no limit

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int]:
        return _key_chat

    def pending(self, db: sqlite3.Connection) -> list:
        from kept.steps.pipeline import Work

        if self.room is not None and self.room() <= 0:  # the disk at its floor: they wait (Q294)
            return []
        chat = " AND chat_id = ?" if self.chat_id is not None else ""
        rows = db.execute(
            "SELECT chat_id, message_id, unique_id FROM message_files WHERE unique_id LIKE ? AND "
            f"(status = 'pending' OR (status = 'failed' AND julianday(updated_at) <= julianday('now', "
            f"'{RETRY_AFTER}')))" + chat,
            (FILE_KEY + "%", *([self.chat_id] if self.chat_id is not None else [])),
        )
        return [Work(f"xfile|{c}:{m}|{u}", (c, m, u)) for c, m, u in rows]

    def sources(self, db: sqlite3.Connection, chat: int, message: int, key: str) -> list[str]:
        """Where to fetch a file, in order: X's file server, then FxEmbed's copy when Settings allow it."""
        row = db.execute(
            "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat, message)
        ).fetchone()
        entry = next((f for f in (json.loads(row[0]).get("files") or []) if f.get("key") == key), {}) if row else {}
        url = entry.get("url")
        if url and urlsplit(url).hostname == "pbs.twimg.com":  # kept before the fix with name=orig twice: once.
            url = original_size(url)  # By its server, not its type: the entries name none (2,396 of them, 2026-12-29)
        return [u for u in (url, entry.get("fx") if self.via_fxembed else None) if u]

    def process(self, db: sqlite3.Connection, batch: list) -> list:
        from kept.steps.pipeline import Done

        if self.errors >= IN_A_ROW:
            raise RuntimeError(f"X's file servers refused {IN_A_ROW} files in a row: tried again on a later run")
        found = []
        for work in batch:
            chat, message, key = work.payload
            body, error = None, "no address to fetch it from"
            for url in self.sources(db, chat, message, key):
                try:
                    body = web.get(url, {"User-Agent": USER_AGENT}, "X files", timeout=120)
                    break
                except (urllib.error.URLError, TimeoutError, OSError) as e:
                    error = f"{url.split('/')[2]}: {e}"[:200]
            self.errors = 0 if body is not None else self.errors + 1
            found.append(Done(work.key, (chat, message, key, body, error)))
        return found

    def keep(self, db: sqlite3.Connection, done: list) -> None:
        from kept.core import settings
        from kept.store import media

        rules = settings.load().media
        for d in done:
            chat, message, key, body, error = d.result
            if body is None:  # tried again a day later, TRIES times in all, then gone (its error says why)
                row = db.execute(
                    "SELECT error FROM message_files WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
                    (chat, message, key),
                ).fetchone()
                tried = re.match(r"try (\d+): ", (row[0] or "") if row else "")
                n = (int(tried.group(1)) if tried else 0) + 1
                gone = n >= TRIES
                db.execute(
                    "UPDATE message_files SET status = ?, error = ?, updated_at = ? WHERE chat_id = ? AND "
                    "message_id = ? AND unique_id = ?",
                    ("gone" if gone else "failed", (f"skipped after {TRIES} tries: " if gone else f"try {n}: ")
                     + error[:180], _now(), chat, message, key),
                )  # fmt: skip
                continue
            suffix = ".mp4" if b"ftyp" in body[:16] else ".jpg"
            with tempfile.TemporaryDirectory(dir=config.temp_dir(), prefix=".xfile-") as folder:
                target = Path(folder) / (hashlib.sha256(key.encode()).hexdigest()[:16] + suffix)
                target.write_bytes(body)
                stored = media.store(db, target, rules)
            db.execute(
                "UPDATE message_files SET status = 'stored', sha256 = ?, size = ?, error = NULL, updated_at = ? "
                "WHERE chat_id = ? AND message_id = ? AND unique_id = ?",
                (stored.sha256, len(body), _now(), chat, message, key),
            )
        db.commit()


def steps(settings: Settings, chat_id: int | None = None, label: str = "") -> list:
    """The module's runner steps (D101): previews of liked posts, then their files, when Settings allow them; the
    translations of posts and liked posts into each language of the translation tabs (D141)."""
    from kept.sources.x import post_translations

    languages = settings.links.translations
    found = []
    if settings.links.x_previews:
        found += [
            PreviewStep(chat_id, languages[0] if languages else None),
            FileStep(settings.links.x_files_via_fxembed, chat_id, lambda: space.room(settings)),
        ]
    if languages:
        found.append(post_translations.TranslationStep(languages, chat_id))
    return found
