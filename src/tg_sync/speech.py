"""Speech in stored videos: transcript source "whisper" (D046, Q43).

`[transcripts] sources` lists where a video's transcript comes from, in order. "x" (xcaptions.py) reads X's own
captions of a linked post; "whisper" covers what is left: each stored video (not GIFs, which have no sound) of a
message without captions, read once per engine version (`media_speech`, by sha256: a video saved twice is read
once). The sound goes to a temporary 16 kHz mono WAV through Windows' Media Foundation (build/bin/win_audio.dll),
whisper.cpp's command-line tool (build/bin/whisper-cli.exe, v1.9.6, ALLOWLIST.md: never the server) transcribes it
with the model in third_party/models, and the WAV is deleted. The text joins the message's search and shows under
it.
"""

import ctypes
import json
import logging
import os
import sqlite3
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import config, media, versions

log = logging.getLogger(__name__)


class Unavailable(Exception):
    """The engine cannot run here (a missing tool, model or helper)."""


WA_OK, WA_NO_AUDIO = 0, -1
# Windows process priority classes for whisper-cli (subprocess.*_PRIORITY_CLASS)
PRIORITIES = {"normal": 0x00000020, "below_normal": 0x00004000, "idle": 0x00000040}


class WhisperEngine:
    name = "whisper"

    def __init__(self, cli: Path, model: Path, threads: int = 0, max_minutes: int = 30, workers: int = 1,
                 priority: str = "below_normal"):
        helper = config.BIN_DIR / "win_audio.dll"
        for path, how in ((cli, "scripts\\build-whisper.cmd"), (model, "the model in ALLOWLIST.md"),
                          (helper, "scripts\\build-win-audio.cmd")):
            if not path.exists():
                raise Unavailable(f"{path} missing: {how}")
        self.cli, self.model, self.max_minutes = cli, model, max_minutes
        self.workers = max(1, workers)
        total = threads or max(1, (os.cpu_count() or 4) - 2)  # leave the machine some room
        self.threads = max(1, total // self.workers)          # per worker
        if priority not in PRIORITIES:
            raise Unavailable(f"whisper_priority {priority!r}: one of {', '.join(PRIORITIES)}")
        self.priority = PRIORITIES[priority]
        self.version = f"{model.stem}"
        self.audio = ctypes.CDLL(str(helper))
        self.audio.wa_to_wav.restype = self.audio.wa_last_hresult.restype = ctypes.c_int32
        self.audio.wa_to_wav.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]

    def transcribe(self, video: Path) -> tuple[str, str]:
        """(the text, the language Whisper heard) of one video file; ("", "") when it has no sound."""
        with tempfile.TemporaryDirectory(dir=config.OUTPUT_DIR, prefix=".speech-") as work:
            wav = Path(work) / "sound.wav"
            code = self.audio.wa_to_wav(str(video), str(wav), self.max_minutes * 60)
            if code == WA_NO_AUDIO:
                return "", ""
            if code != WA_OK:
                raise RuntimeError(f"no sound from the video: code {code}, "
                                   f"HRESULT {self.audio.wa_last_hresult() & 0xffffffff:#x}")
            base = Path(work) / "out"
            done = subprocess.run([str(self.cli), "-m", str(self.model), "-f", str(wav), "-l", "auto", "-oj",
                                   "-of", str(base), "-np", "-t", str(self.threads)],
                                  capture_output=True, timeout=self.max_minutes * 60 * 4,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | self.priority)
            if done.returncode != 0 or not base.with_suffix(".json").exists():
                raise RuntimeError(f"whisper-cli failed ({done.returncode}): "
                                   f"{done.stderr.decode('utf-8', 'replace')[-300:]}")
            result = json.loads(base.with_suffix(".json").read_text(encoding="utf-8", errors="replace"))
        text = "\n".join(" ".join((s.get("text") or "").split()) for s in result.get("transcription") or [])
        return text.strip(), (result.get("result") or {}).get("language", "")


def engine_from(settings) -> WhisperEngine | None:
    """Whisper as configured, or None (not among the sources, or it cannot run here: logged once)."""
    t = settings.transcripts
    if "whisper" not in t.sources:
        return None
    try:
        return WhisperEngine(config.ROOT / t.whisper_cli, config.ROOT / t.whisper_model, t.whisper_threads,
                             t.max_minutes, t.whisper_workers, t.whisper_priority)
    except (Unavailable, OSError) as e:
        log.warning("Whisper off: %s", e)
        return None


# Videos worth hearing: stored, with sound (not GIFs), of messages without X's captions, not read by this version
VIDEOS = ("SELECT DISTINCT f.sha256, m.extension, coalesce(i.seconds, 0) FROM message_files f "
          "JOIN media m USING (sha256) LEFT JOIN media_info i USING (sha256) WHERE f.status = 'stored' "
          "AND m.mime LIKE 'video/%' AND m.storage = 'file' AND f.role NOT LIKE '%animation%' "
          "AND f.role NOT LIKE '%thumbnail%' "
          "AND NOT EXISTS (SELECT 1 FROM link_captures c WHERE c.chat_id = f.chat_id AND c.message_id = f.message_id "
          "AND c.kind = 'captions' AND c.status = 'ok') "
          "AND NOT EXISTS (SELECT 1 FROM media_speech s WHERE s.sha256 = f.sha256 AND s.engine = ? AND s.version = ?)")


def read_pending(db: sqlite3.Connection, engine: WhisperEngine, chat_id: int | None = None, label: str = "") -> int:
    """Hear every stored video (of one chat, or all) not heard yet; returns how many. Commits as it goes."""
    from .progress import Progress
    rows = db.execute(VIDEOS + (" AND f.chat_id = ?" if chat_id is not None else ""),
                      (engine.name, engine.version, *([chat_id] if chat_id is not None else []))).fetchall()
    rows = [r for r in rows if not r[2] or r[2] <= engine.max_minutes * 60]  # longer ones wait for a setting
    if not rows:
        return 0
    progress = Progress(f"{label} speech".strip(), total=len(rows), unit="videos")
    done = 0

    def hear(sha256: str, extension: str) -> tuple[str, str, str] | None:
        """Runs in a worker: only the engine, never the database (one connection, this thread)."""
        path = media.external_path(sha256, extension)
        if not path.exists():
            return None
        return (sha256, *engine.transcribe(path))

    workers = getattr(engine, "workers", 1)
    with ThreadPoolExecutor(max_workers=workers) as pool:  # whisper-cli is a process: threads only wait for it
        futures = {pool.submit(hear, sha256, extension): sha256 for sha256, extension, _ in rows}
        for future in as_completed(futures):
            try:
                heard = future.result()
            except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError) as e:
                log.info("speech of %s: %s", futures[future][:12], e)
                progress.update(1, failed=1)
                continue
            if heard is None:
                progress.update(1, missing=1)
                continue
            sha256, text, language = heard
            done += 1
            _keep(db, engine, sha256, text, language)
            progress.update(1, with_speech=int(bool(text)))
    progress.finish()
    return done


def _keep(db: sqlite3.Connection, engine, sha256: str, text: str, language: str) -> None:
    """Store what was heard and refresh the search text of every message holding the video."""
    db.execute("INSERT OR REPLACE INTO media_speech (sha256, engine, version, language, text, read_at) "
               "VALUES (?, ?, ?, ?, ?, datetime('now'))", (sha256, engine.name, engine.version, language, text))
    if text:
        for chat, message in db.execute("SELECT DISTINCT chat_id, message_id FROM message_files WHERE sha256 = ?",
                                        (sha256,)).fetchall():
            versions.reindex(db, chat, message)
    db.commit()


def texts_of(db: sqlite3.Connection, chat_id: int, message_ids: list[int]) -> dict[int, list[tuple[str, str]]]:
    """message id -> (language, text) heard in its videos (non-empty, each video once)."""
    if not message_ids:
        return {}
    marks = ",".join("?" * len(message_ids))
    found: dict[int, list[tuple[str, str]]] = {}
    for message_id, language, text in db.execute(
            f"SELECT DISTINCT f.message_id, s.language, s.text FROM message_files f JOIN media_speech s USING (sha256) "
            f"WHERE f.chat_id = ? AND f.message_id IN ({marks}) AND f.status = 'stored' AND trim(s.text) != ''",
            (chat_id, *message_ids)):
        found.setdefault(message_id, []).append((language, text))
    return found
