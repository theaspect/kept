"""The import page's routes and the `kept x` commands (D115): find X exports, look into one without importing it
(what it holds, how much is new against what kept has, the account's earlier imports), import it as a job."""

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from kept.core import registry
from kept.core.shapes import Action
from kept.sources.x.export import Export

MAX_LISTED = 50


def _downloads() -> Path:
    return Path.home() / "Downloads"


def exports(db: sqlite3.Connection | None, request: dict[str, Any]) -> dict[str, Any]:
    """X exports in the Downloads folder (by their name: twitter-….zip), newest first: name, path, size."""
    folder = _downloads()
    found = (
        sorted((p for p in folder.glob("twitter-*.zip") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)[
            :MAX_LISTED
        ]
        if folder.is_dir()
        else []
    )
    return {
        "folder": str(folder),
        "exports": [{"name": p.name, "path": str(p), "bytes": p.stat().st_size} for p in found],
    }


def _path(value: Any) -> Path:
    path = Path(str(value or "")).expanduser()
    if not str(value or "").strip() or not path.is_file() or path.suffix.lower() != ".zip":
        raise registry.Refused("give the path of an X export's .zip file")
    return path


def compare(db: sqlite3.Connection, export: Export) -> dict[str, Any]:
    """How much of the export is new: by kind, the items kept has not kept yet, and the account's earlier imports."""
    from kept.sources.x import posts

    row = db.execute("SELECT source_no FROM sources WHERE kind = 'x' AND account = ?", (export.account_id,)).fetchone()
    earlier = []
    have: set[tuple[int, int]] = set()
    posts_chat = likes_chat = None
    if row:
        posts_chat, likes_chat = posts.chat_ids(row[0])
        earlier = [
            {"file": f, "generated": g, "imported": i, "counts": json.loads(c)}
            for f, g, i, c in db.execute(
                "SELECT file, generated_at, imported_at, counts FROM imports WHERE source_no = ? ORDER BY generated_at",
                (row[0],),
            )
        ]
        have = {
            (c, m)
            for c, m in db.execute(
                "SELECT chat_id, message_id FROM messages WHERE chat_id BETWEEN ? AND ?",
                (posts.conversation_chat(row[0], posts.ACCOUNT_SPAN - 3), posts_chat),
            )
        }
    new = {"posts": 0, "likes": 0}
    for kind in ("tweets", "deletedTweets", "communityTweet"):
        for record in export.records(kind):
            x_id = str((record.get("tweet") or {}).get("id_str") or "")
            if x_id and (posts_chat, posts.message_id_of(x_id)) not in have:
                new["posts"] += 1
    for record in export.records("like"):
        x_id = str((record.get("like") or {}).get("tweetId") or "")
        if x_id and (likes_chat, posts.message_id_of(x_id)) not in have:
            new["likes"] += 1
    kept_ids = {m for _, m in have}
    new["messages"] = sum(
        1
        for kind in ("directMessages", "directMessagesGroup")
        for record in export.records(kind)
        for m in (record.get("dmConversation") or {}).get("messages") or []
        if "messageCreate" in m and posts.message_id_of(m["messageCreate"].get("id") or 0) not in kept_ids
    )
    return {"new": new, "earlier": earlier, "known_account": bool(row)}


def preview(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    """A look into an export, nothing written: what it holds, what is new, the account's earlier imports."""
    from kept.sources.x.export import Export, NotAnExport

    try:
        with Export(_path(request.get("path"))) as export:
            return {**export.summary(), **compare(db, export)}
    except NotAnExport as e:
        raise registry.Refused(str(e)) from None


def start(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    """Import an export as a job (its live bar, its log, Stop): {"run": id} or {"queued": …}."""
    from kept.runs import jobs

    values = {"path": str(_path(request.get("path"))), "no_media": not request.get("media", True)}
    try:
        return jobs.submit(db, "x-import", values)
    except ValueError as e:
        raise registry.Refused(str(e)) from None


ROUTES = {
    "GET /api/x/exports": exports,
    "GET /api/x/preview": preview,
    "POST /api/x/start": start,
}


# ---------------------------------------------------------------- the command line


def import_command(argv: list[str]) -> int:
    from kept.sources.x import importer
    from kept.sources.x.export import Export, NotAnExport
    from kept.store import archive

    words = [w for w in argv if not w.startswith("--")]
    if not words:
        print("kept x import PATH [--dry-run] [--no-media] [--no-steps]: an X data export's .zip", file=sys.stderr)
        return 2
    path = Path(words[0]).expanduser()
    try:
        if "--dry-run" in argv:
            db = archive.connect_readonly()
            try:
                with Export(path) as export:
                    found = {**export.summary(), **compare(db, export)}
            finally:
                db.close()
            print(json.dumps(found, ensure_ascii=False, indent=1))
            return 0
        counts = importer.run(path, with_media="--no-media" not in argv)
    except (NotAnExport, OSError) as e:
        print(f"Not imported: {e}", file=sys.stderr)
        return 1
    print(", ".join(f"{n:,} {what}" for what, n in sorted(counts.items())) or "nothing in it")
    if "--no-steps" in argv:
        return 0
    return _processed()


def _processed() -> int:
    """Every source is read, heard and indexed as Telegram is (the user, 2026-12-18): the offline steps (text in
    pictures and videos, speech, the search index) for the X chats, as a sync runs them for the chat it syncs. What
    was done before is skipped by each step. The registry's steps on the runner, as `kept steps run` does."""
    from kept.core import progress, registry, settings, units
    from kept.sources.x import posts
    from kept.steps import pipeline
    from kept.store import archive

    low, high = posts.BAND
    db = archive.connect_readonly()
    try:
        titles = {
            chat: title
            for chat, title in db.execute(
                "SELECT chat_id, title FROM chats WHERE chat_id BETWEEN ? AND ? ORDER BY chat_id DESC", (low, high)
            )
        }
    finally:
        db.close()
    rules = settings.load()
    for chat_id, title in titles.items():
        steps = registry.steps(rules, chat_id, title)
        if not steps:
            print("Nothing to run: OCR and Whisper are both off or cannot run here (see logs/kept.log).")
            return 1
        runner = pipeline.Runner(archive.connect, label=title, chat_id=chat_id)
        progress.plan([stage for stage in progress.stages() if any(s.phase.startswith(stage) for s in steps)])
        try:
            report = runner.run(steps)
        except KeyboardInterrupt:
            runner.stop()
            raise
        finally:
            progress.plan([])
        done = ", ".join(f"{name} {units.count(n, 'item')}" for name, n in report.kept.items())
        print(f"{title}: {done}." + "".join(f" {name} stopped: {why}." for name, why in report.errors.items()))
    return 0


def exports_command(argv: list[str]) -> int:
    """`kept x exports`: the X exports in the Downloads folder, as the Import page lists them."""
    from kept.core import units

    found = exports(None, {})
    if not found["exports"]:
        print(f"No X export (twitter-....zip) in {found['folder']}.")
        return 0
    for export in found["exports"]:
        print(f"{units.size(export['bytes']):>10}  {export['path']}")
    return 0


GROUPS = {
    "x": (
        "X (Twitter): import its data exports",
        {
            "exports": Action(
                "",
                "the X exports in your Downloads folder (twitter-....zip), newest first, as the Import page lists them",
                exports_command,
            ),
            "import": Action(
                "PATH [--dry-run] [--no-media]",
                "import an X data export (.zip): your posts, replies and reposts, likes, direct messages, with "
                "their pictures and videos; several exports merge, nothing an older one had is dropped; "
                "--dry-run says what it holds and what is new, changing nothing",
                import_command,
            ),
        },
    )
}
