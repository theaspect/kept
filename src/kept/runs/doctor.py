"""The doctor (Q90-Q92, D083): walks through everything archived and counts what is missing, by kind and by chat;
`kept doctor fix` makes the quick things at once and queues the jobs for the rest (D081).

Missing means what Kept's own rules would make or fetch and have not yet: the text search's entries, the facts for
tags and duplicates, picture fingerprints, file headers (made here, in seconds); text in pictures, transcripts, the
search by meaning (the Offline steps job); files not downloaded or stored wrong, stretches of history never read,
links never asked about (Telegram: a sync, a link capture). Each chat's own settings count (D080): text in pictures
switched off in a chat is not missing there, nor files over its size; chats switched out of "all chats" are not
checked against Telegram. The check changes nothing; its last report is kept in rebuildable/doctor.json for the
Doctor page.
"""

import json
import logging
import sqlite3
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from kept.core import config, units
from kept.store import chat_settings, coverage

log = logging.getLogger("kept.doctor")

HERE, WORK, SYNC, LINKS, NONE = "here", "work", "sync", "links", "none"  # what fixes a finding
OFFLINE = (HERE, WORK)


@dataclass
class Finding:
    key: str
    what: str                   # "pictures and video frames whose text was never read"
    unit: str                   # "file": for counts ("3 files")
    fix: str                    # HERE, WORK, SYNC, LINKS, or NONE (note says why)
    chats: dict[int, int] = field(default_factory=dict)  # chat id -> how many
    total: int = 0              # distinct items (a file in two chats counts once)
    note: str = ""              # why it is not counted or cannot be fixed now
    plural: str = ""            # when not unit + "s"

    def line(self) -> str:
        if self.note and not self.total:
            return f"{self.what}: {self.note}"
        where = f" in {units.count(len(self.chats), 'chat')}" if self.chats else ""
        return f"{self.what}: {units.count(self.total, self.unit, self.plural)}{where}" + (f" ({self.note})" if self.note else "")


def _counted(rows) -> dict[int, int]:
    return {chat: n for chat, n in rows if n}


# ---------------------------------------------------------------- made here

def search(db: sqlite3.Connection) -> Finding:
    """Messages without their entry in the text search (derived.sqlite remade, or a run cut short)."""
    have = dict(db.execute("SELECT chat_id, count(*) FROM messages GROUP BY chat_id").fetchall())
    indexed = dict(db.execute("SELECT chat_id, count(*) FROM message_search GROUP BY chat_id").fetchall())
    chats = {c: n - indexed.get(c, 0) for c, n in have.items() if n > indexed.get(c, 0)}
    return Finding("search", "messages missing from the text search", "message", HERE, chats, sum(chats.values()))


def facts(db: sqlite3.Connection) -> Finding:
    from kept.store import facts as facts_
    chats = _counted(db.execute(
        "SELECT l.chat_id, count(*) FROM latest_versions l LEFT JOIN message_facts f ON f.chat_id = l.chat_id AND "
        "f.message_id = l.message_id WHERE f.message_id IS NULL OR f.version_no != l.version_no OR f.derived != ? "
        "GROUP BY l.chat_id", (facts_.DERIVED,)))
    return Finding("facts", "messages without their facts (tags, duplicates, sources)", "message", HERE, chats,
                   sum(chats.values()))


def fingerprints(db: sqlite3.Connection) -> Finding:
    from kept.store import picture
    marks = ",".join("?" * len(picture.PREVIEWED))
    chats = _counted(db.execute(
        f"SELECT l.chat_id, count(*) FROM latest_versions l LEFT JOIN picture_fingerprints p ON "
        f"p.chat_id = l.chat_id AND p.message_id = l.message_id WHERE l.content_type IN ({marks}) AND "
        f"(p.message_id IS NULL OR p.version_no != l.version_no) GROUP BY l.chat_id", picture.PREVIEWED))
    return Finding("fingerprints", "photos and videos without a fingerprint (pictures that look alike)", "message",
                   HERE, chats, sum(chats.values()))


def headers(db: sqlite3.Connection) -> Finding:
    total = db.execute("SELECT count(*) FROM media WHERE sha256 NOT IN (SELECT sha256 FROM media_info)").fetchone()[0]
    return Finding("headers", "stored files whose header was never read (format, size, length)", "file", HERE,
                   total=total)


# ---------------------------------------------------------------- the offline steps

def _files_by_chat(db: sqlite3.Connection) -> dict[str, set[int]]:
    found: dict[str, set[int]] = {}
    for chat, sha in db.execute("SELECT chat_id, sha256 FROM message_files WHERE status = 'stored'"):
        found.setdefault(sha, set()).add(chat)
    return found


def _by_chat(keys: list[str], files: dict[str, set[int]]) -> dict[int, int]:
    """Pending items (a file's sha256, or "<chat>:<message>") counted per chat."""
    counted: Counter[int] = Counter()
    for key in keys:
        chat, _, message = key.partition(":")
        if message and chat.lstrip("-").isdigit():
            counted[int(chat)] += 1
            continue
        for chat_id in files.get(key, ()):
            counted[chat_id] += 1
    return dict(counted)


def offline(db: sqlite3.Connection, settings) -> list[Finding]:
    """What the Offline steps job would do now: each step's own pending work, as the settings enable it."""
    from kept.steps import ocr, speech, vectors
    files = _files_by_chat(db)
    found = []

    def step_finding(key, what, unit, step, wanted: bool, cannot: str) -> None:
        if not wanted:
            return  # off in Settings: not missing
        if step is None:
            found.append(Finding(key, what, unit, NONE, note=cannot))
            return
        work = step.pending(db)
        keys = [w.key.split("|")[1] if "|" in w.key else w.key for w in work]  # vectors: "kind|ref|chunk"
        found.append(Finding(key, what, unit, WORK, _by_chat(keys, files), len(work)))

    engine = ocr.engine_from(settings)
    step_finding("ocr", "pictures and videos whose text was never read", "file",
                 engine and ocr.OcrStep(engine, every_seconds=settings.ocr.video_every_seconds,
                                        frame_count=settings.ocr.video_frames),
                 bool(settings.ocr.engines), "no OCR engine can run on this PC (Settings, Text in pictures)")
    t = settings.transcripts
    engine = speech.engine_from(settings)
    step_finding("speech", "videos never transcribed", "video", engine and speech.SpeechStep(engine),
                 "whisper" in t.sources, "Whisper cannot run on this PC (Settings, Transcripts; Models)")
    engine = speech.engine_from(settings, for_voice=True)
    step_finding("voice", "voice messages never transcribed", "voice message",
                 engine and speech.SpeechStep(engine, voice=True, telegram_first="telegram" in t.voice_sources),
                 "whisper" in t.voice_sources, "Whisper cannot run on this PC (Settings, Transcripts; Models)")
    engine = vectors.engine_from(settings)
    step_finding("meaning", "texts not in the search by meaning", "passage", engine and vectors.EmbeddingStep(engine),
                 settings.search.meaning, "llama.cpp or its model is missing (Models)")
    return found


# ---------------------------------------------------------------- Telegram

def files_wrong(db: sqlite3.Connection, left_out: set[int]) -> Finding:
    """Stored files that look wrong (verify without --deep: a size, a type, missing from disk)."""
    from kept.sources.telegram import verify
    seen: set[tuple] = set()
    chats: Counter[int] = Counter()
    for rows in verify.check(db).values():
        for r in rows:
            key = (r["chat_id"], r["message_id"], r["unique_id"])
            if r["chat_id"] in left_out or key in seen:
                continue
            seen.add(key)
            chats[r["chat_id"]] += 1
    return Finding("files_wrong", "stored files missing from disk or not what Telegram declared", "file", SYNC,
                   dict(chats), len(seen))


def downloads(db: sqlite3.Connection, left_out: set[int]) -> Finding:
    """Files never downloaded, or failed, within each chat's files setting."""
    chosen = chat_settings.all_values(db)
    standard = chat_settings.defaults()
    chats: Counter[int] = Counter()
    for chat, size in db.execute("SELECT chat_id, size FROM message_files WHERE status IN ('pending', 'failed')"):
        if chat in left_out:
            continue
        cap = chat_settings.file_cap(chosen.get(chat, standard))
        if cap is None or (size or 0) <= cap:
            chats[chat] += 1
    return Finding("downloads", "files not downloaded yet, or failed", "file", SYNC, dict(chats), sum(chats.values()))


def history(db: sqlite3.Connection, left_out: set[int]) -> Finding:
    """Stretches of a chat's history never read: gaps between runs, the part before the oldest read message (an
    interrupted first sync), or a chat never read through at all."""
    chats = {}
    for (chat,) in db.execute("SELECT DISTINCT chat_id FROM messages"):
        if chat in left_out:
            continue
        found = coverage.summary(db, chat)
        missing = 1 if not found["tracked"] else found["gaps"] + (0 if found["to_start"] else 1)
        if missing:
            chats[chat] = missing
    return Finding("history", "stretches of history never read", "stretch", SYNC, chats, sum(chats.values()),
                   plural="stretches")


def links(db: sqlite3.Connection, settings, left_out: set[int]) -> Finding:
    """Messages with a link Telegram was never asked about, as the link capture asks (links.capture): each link its
    preview (Q93) unless the message shows that one already, a Telegram post its post, a post on X its mirror;
    asked and settled (captured, or unavailable) is not missing, nor a link to a post known to be deleted."""
    from kept.sources.telegram import links as links_
    settled, gone = set(), set()
    for url, kind, status in db.execute("SELECT DISTINCT url, kind, status FROM link_captures "
                                        "WHERE status IN ('ok', 'unavailable')"):
        settled.add((url, kind))
        if status == "unavailable":
            gone.add((url, kind))
    rules = settings.links.mirrors
    chats: Counter[int] = Counter()
    for chat, raw in db.execute(
            "SELECT f.chat_id, v.raw FROM message_facts f JOIN message_versions v ON v.chat_id = f.chat_id AND "
            "v.message_id = f.message_id AND v.version_no = f.version_no WHERE f.sites LIKE '%,link,%'"):
        if chat in left_out:
            continue
        message = json.loads(raw)
        content = message.get("content") or {}
        own = (content.get("link_preview") or {}).get("url")
        ask_preview = settings.links.hidden_previews or (
            content.get("@type") == "messageText" and not (content.get("link_preview_options") or {}).get("is_disabled"))
        wanted = []
        for written in links_.urls_of(message):
            url = links_.clean_url(written)
            if links_.is_message_link(url):
                wanted.append([(url, "message_link")])
                continue
            mirrors = [(mirror, "mirror_preview") for _, mirror in links_.mirrors_of(url, rules)]
            if any(m in gone for m in mirrors if links_.tells_deleted(m[0])) or (
                    links_.on_previewer(url) and (url, "link_preview") in gone):
                continue  # a deleted post: never asked again
            if ask_preview and url != (links_.clean_url(own) if own else ""):
                wanted.append([(url, "link_preview"), (written, "link_preview")])  # either spelling settles it
            wanted += [[m] for m in mirrors]
        if any(not any(asked in settled for asked in either) for either in wanted):
            chats[chat] += 1
    return Finding("links", "messages whose links were never asked about", "message", LINKS, dict(chats),
                   sum(chats.values()))


# ---------------------------------------------------------------- check and fix

def near_copies(db: sqlite3.Connection) -> Finding:
    """Videos kept again at another encoding (store/near_copies.py, D096): what keeping the best copy of each would
    free. Reported only; removing them is a to-do (30-TODO)."""
    from kept.store import near_copies as copies
    found = copies.summary(db)
    note = (f"{units.size(found['extra_bytes'])} would be freed by keeping the best copy of each; not offered yet"
            if found["extra_files"] else "")
    return Finding("near_copies", "videos kept again at another encoding", "copy", NONE, found["by_chat"],
                   found["extra_files"], note, "copies")


QUICK = {"search": search, "facts": facts, "fingerprints": fingerprints, "headers": headers}


def check(db: sqlite3.Connection, settings, say: Callable[[str], None] = print) -> list[Finding]:
    """Everything missing, kind by kind; changes nothing."""
    left_out = chat_settings.left_out_of_all(db)
    found: list[Finding] = []
    kinds: list[Callable[[], list[Finding]]] = [
        *[lambda f=f: [f(db)] for f in QUICK.values()],
        lambda: offline(db, settings),
        lambda: [files_wrong(db, left_out), downloads(db, left_out), history(db, left_out)],
        lambda: [links(db, settings, left_out)],
        lambda: [near_copies(db)],
    ]
    for kind in kinds:
        for finding in kind():
            say(finding.line())
            found.append(finding)
    if left_out:
        say(f"not checked against Telegram: {units.count(len(left_out), 'chat')} switched out of \"all chats\"")
    return found


def make_quick(db: sqlite3.Connection, found: list[Finding], say: Callable[[str], None] = print) -> dict[str, int]:
    """Make here what is quick (the word index, facts, fingerprints, file headers); returns how many of each."""
    from kept.store import facts as facts_, media, picture, versions
    by_key = {f.key: f for f in found}
    made: dict[str, int] = {}
    if by_key["search"].total:
        count = 0
        for chat in by_key["search"].chats:
            indexed = {m for (m,) in db.execute("SELECT message_id FROM message_search WHERE chat_id = ?", (chat,))}
            for (message,) in db.execute("SELECT message_id FROM messages WHERE chat_id = ?", (chat,)).fetchall():
                if message not in indexed:
                    versions.reindex(db, chat, message)
                    count += 1
            db.commit()
        made["search"] = count
    if by_key["facts"].total:
        made["facts"] = facts_.fill_missing(db)
    if by_key["fingerprints"].total:
        made["fingerprints"] = picture.fill_missing(db)
        db.commit()
    if by_key["headers"].total:
        made["headers"] = media.probe_missing(db)
    for key, n in made.items():
        say(f"made here: {by_key[key].what}: {units.count(n, by_key[key].unit, by_key[key].plural)}")
    return made


def fix(db: sqlite3.Connection, found: list[Finding], with_telegram: bool,
        say: Callable[[str], None] = print) -> dict[str, Any]:
    """Make the quick things here; queue the jobs for the rest (with Telegram: sync, links). Returns what was done."""
    from kept.runs import jobs
    by_key = {f.key: f for f in found}
    made = make_quick(db, found, say)

    queued = []

    def queue(job: str, values: dict[str, Any], why: str) -> None:
        answer = jobs.enqueue(db, job, values, "doctor")
        queued.append({"job": job, "title": jobs.JOBS[job].title, "chats": values.get("chats", []), "why": why,
                       "entry": answer["queued"], "position": answer["position"], "wait": answer["why"]})
        say(f"queued: {jobs.JOBS[job].title}" + (f" of {units.count(len(values['chats']), 'chat')}"
                                                   if values.get("chats") else "") + f" ({why})")

    if with_telegram:
        if by_key["files_wrong"].total:
            from kept.sources.telegram import verify
            left_out = chat_settings.left_out_of_all(db)
            wrong = {kind: [r for r in rows if r["chat_id"] not in left_out] for kind, rows in verify.check(db).items()}
            made["files_wrong"] = verify.repair(db, wrong)
            db.commit()
            say(f"queued again for download: {units.count(made['files_wrong'], 'file')} stored wrong")
        chats = sorted({c for k in ("files_wrong", "downloads", "history") for c in by_key[k].chats})
        if chats:
            queue("sync", {"chats": chats}, "files to download, history to read")
        if by_key["links"].chats:
            queue("links", {"chats": sorted(by_key["links"].chats)}, "links never asked about")
    if any(f.fix == WORK and f.total for f in found):
        queue("work", {}, "text in pictures, transcripts, the search by meaning")
    return {"made": made, "queued": queued}


def report_path() -> Path:
    return config.rebuild_dir() / "doctor.json"


def save(db: sqlite3.Connection, found: list[Finding], fixed: dict[str, Any] | None, seconds: float) -> None:
    titles = dict(db.execute("SELECT chat_id, title FROM chats").fetchall())
    kinds = []
    for f in found:
        item = asdict(f)
        item["telegram"] = f.fix in (SYNC, LINKS)
        item["chats"] = [{"chat_id": c, "title": titles.get(c) or str(c), "count": n}
                         for c, n in sorted(f.chats.items(), key=lambda x: -x[1])]
        kinds.append(item)
    report = {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seconds": round(seconds, 1),
              "kinds": kinds, "fixed": fixed}
    path = report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)


def load() -> dict[str, Any] | None:
    try:
        return json.loads(report_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
