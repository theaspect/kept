"""Speech in stored videos and voice messages: transcript source "whisper" (D046, Q43, Q44).

`[transcripts] sources` lists where a video's transcript comes from, in order. "x" (xcaptions.py) reads X's own
captions of a linked post; "whisper" covers what is left: each stored video (not GIFs, which have no sound) of a
message without captions, read once per model (`media_speech`, by sha256: a video saved twice is read once).
`voice_sources` does the same for voice messages: Telegram's own transcript first (Premium, extras.py), Whisper when
Telegram refused (no Premium) or is not listed.

The sound goes to temporary 16 kHz mono WAVs through Windows' Media Foundation (build/bin/win_audio.dll); whisper.cpp's
command-line tool (v1.9.6, ALLOWLIST.md: never the server) hears a **batch** of them in one run, so the model loads
once per batch, not per video (10-15 s each on the CPU); the WAVs are deleted. Backend: "vulkan" (the GPU through its
own driver, build/bin/whisper-cli-vulkan.exe) or "cpu" (build/bin/whisper-cli.exe); a missing Vulkan build falls back
to the CPU one. The text joins the message's search and shows under it.
"""

import ctypes
import json
import logging
import os
import sqlite3
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import config, media, units, versions
from .progress import _duration

log = logging.getLogger(__name__)


class Unavailable(Exception):
    """The engine cannot run here (a missing tool, model or helper)."""


class Undecodable(Exception):
    """Windows has no decoder for this file's sound (Opus voice messages on some systems): left for later."""


WA_OK, WA_NO_AUDIO = 0, -1
# Windows process priority classes for whisper-cli (subprocess.*_PRIORITY_CLASS)
PRIORITIES = {"normal": 0x00000020, "below_normal": 0x00004000, "idle": 0x00000040}
CLI = {"vulkan": "build/bin/whisper-cli-vulkan.exe", "cpu": "build/bin/whisper-cli.exe"}
WAV_BYTES_PER_SECOND = 16000 * 2  # what win_audio writes: 16 kHz mono, 16-bit
MAX_BATCH_SECONDS = 2 * 3600  # sound per whisper-cli run at most (the WAVs take 115 MB an hour)

Heard = tuple[str, str]  # (text, language)


class WhisperEngine:
    name = "whisper"

    def __init__(self, cli: Path, model: Path, threads: int = 0, max_minutes: int = 30, workers: int = 1,
                 priority: str = "below_normal", batch: int = 16, gpu_device: int = -1, backend: str = "cpu"):
        helper = config.BIN_DIR / "win_audio.dll"
        for path, how in ((cli, "scripts\\build-whisper.cmd"), (model, "the model in ALLOWLIST.md"),
                          (helper, "scripts\\build-win-audio.cmd")):
            if not path.exists():
                raise Unavailable(f"{path} missing: {how}")
        self.cli, self.model, self.max_minutes, self.backend = cli, model, max_minutes, backend
        self.workers, self.batch = max(1, workers), max(1, batch)
        total = threads or max(1, (os.cpu_count() or 4) - 2)  # leave the machine some room
        self.threads = max(1, total // self.workers)          # per worker
        if priority not in PRIORITIES:
            raise Unavailable(f"whisper_priority {priority!r}: one of {', '.join(PRIORITIES)}")
        self.priority, self.priority_name = PRIORITIES[priority], priority
        self.runs_on = "the CPU"
        self.env = dict(os.environ, **({"GGML_VK_VISIBLE_DEVICES": str(gpu_device)} if gpu_device >= 0 else {}))
        self.version = f"{model.stem}"
        self.audio = ctypes.CDLL(str(helper))
        self.audio.wa_to_wav.restype = self.audio.wa_last_hresult.restype = ctypes.c_int32
        self.audio.wa_to_wav.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]

    def transcribe(self, path: Path) -> Heard:
        """One file: (the text, the language heard); ("", "") when it has no sound."""
        result = self.transcribe_many([path])[0]
        if isinstance(result, Exception):
            raise result
        return result

    def transcribe_many(self, paths: list[Path]) -> list[Heard | Exception]:
        """Several files in one whisper-cli run (the model loads once): a result, or the error, per file."""
        results: list[Heard | Exception | None] = [None] * len(paths)
        started = time.monotonic()
        with tempfile.TemporaryDirectory(dir=config.OUTPUT_DIR, prefix=".speech-") as work:
            wavs: dict[int, Path] = {}
            for i, path in enumerate(paths):
                wav = Path(work) / f"{i}.wav"
                code = self.audio.wa_to_wav(str(path), str(wav), self.max_minutes * 60)
                if code == WA_OK:
                    wavs[i] = wav
                elif code == WA_NO_AUDIO:
                    no_decoder = path.suffix.lower() in (".ogg", ".oga", ".opus")
                    results[i] = Undecodable(f"no decoder for {path.suffix}") if no_decoder else ("", "")
                else:
                    results[i] = RuntimeError(f"no sound: code {code}, "
                                              f"HRESULT {self.audio.wa_last_hresult() & 0xffffffff:#x}")
            if wavs:
                command = [str(self.cli), "-m", str(self.model), "-l", "auto", "-oj", "-np", "-t", str(self.threads)]
                for wav in wavs.values():
                    command += ["-f", str(wav)]  # each result lands beside its input: <i>.wav.json
                sound = sum(max(0, w.stat().st_size - 44) for w in wavs.values()) / WAV_BYTES_PER_SECOND
                log.debug("whisper-cli: %s, %s of sound (decoded in %s): %s", units.count(len(wavs), "file"),
                          _duration(sound), _duration(time.monotonic() - started), subprocess.list2cmdline(command))
                ran = time.monotonic()
                done = subprocess.run(command, capture_output=True, env=self.env,
                                      timeout=max(600, self.max_minutes * 60 * 4) * len(wavs),
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | self.priority)
                took = time.monotonic() - ran
                stderr = done.stderr.decode("utf-8", "replace")
                for line in [l for l in stderr.splitlines() if "ggml_vulkan:" in l and "=" in l][:2]:
                    log.debug("whisper-cli: %s", line.strip())  # the GPU it ran on
                if done.returncode:
                    log.warning("whisper-cli stopped with exit code %d after %s: %s", done.returncode, _duration(took),
                                " ".join(stderr[-500:].split()))
                else:
                    log.debug("whisper-cli: %s heard in %s (%.1fx real time)", units.count(len(wavs), "file"),
                              _duration(took), sound / took if took > 0 else 0)
                for i, wav in wavs.items():
                    out = wav.with_name(wav.name + ".json")
                    if not out.exists():
                        results[i] = RuntimeError(f"whisper-cli gave no result ({done.returncode}): "
                                                  f"{done.stderr.decode('utf-8', 'replace')[-300:]}")
                        continue
                    found = json.loads(out.read_text(encoding="utf-8", errors="replace"))
                    text = "\n".join(" ".join((s.get("text") or "").split()) for s in found.get("transcription") or [])
                    results[i] = (text.strip(), (found.get("result") or {}).get("language", ""))
        return [r if r is not None else RuntimeError("not heard") for r in results]


def discrete_gpu(devices: list[dict[str, str]] | None = None) -> int:
    """The first dedicated GPU in Vulkan's device order, else -1. ggml's own choice is device 0, which on a laptop is
    the integrated GPU (checked 2026-12-14: Intel UHD before the RTX)."""
    found = gpu_devices() if devices is None else devices
    return next((i for i, d in enumerate(found) if d["type"] == "dedicated"), -1)


def gpu_devices() -> list[dict[str, str]]:
    """The Vulkan devices in their order (vulkaninfo, part of the graphics drivers): name, and "dedicated" or
    "built-in"; [] without vulkaninfo."""
    started = time.monotonic()
    try:
        listing = subprocess.run(["vulkaninfo", "--summary"], capture_output=True, timeout=30,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired) as e:
        log.debug("vulkaninfo: cannot run (%s): no GPU list", e)
        return []
    devices: list[dict[str, str]] = []
    for line in listing.splitlines():
        key, _, value = line.strip().partition("=")
        if key.strip() == "deviceType":
            kind = value.strip()
            devices.append({"name": "", "type": "dedicated" if kind.endswith("DISCRETE_GPU") else
                            "built-in" if kind.endswith("INTEGRATED_GPU") else kind.removeprefix("PHYSICAL_DEVICE_TYPE_").lower()})
        elif key.strip() == "deviceName" and devices and not devices[-1]["name"]:
            devices[-1]["name"] = value.strip()
    log.debug("vulkaninfo: %s in %.0f ms", "; ".join(f"{i}: {d['name']} ({d['type']})" for i, d in enumerate(devices))
              or "no GPU", (time.monotonic() - started) * 1000)
    return devices


def engine_from(settings, for_voice: bool = False) -> WhisperEngine | None:
    """Whisper as configured, or None (not among the sources, or it cannot run here: logged once). A missing Vulkan
    build falls back to the CPU one."""
    t = settings.transcripts
    if "whisper" not in (t.voice_sources if for_voice else t.sources):
        return None
    backend = t.whisper_backend if t.whisper_backend in CLI else "cpu"
    cli = config.ROOT / (t.whisper_cli or CLI[backend])
    if not t.whisper_cli and backend == "vulkan" and not cli.exists():
        log.warning("Whisper: %s missing (scripts\\build-whisper.cmd vulkan): using the CPU build", cli)
        backend, cli = "cpu", config.ROOT / CLI["cpu"]
    device, devices = t.whisper_gpu_device, []
    if backend == "vulkan" and cli.exists():
        devices = gpu_devices()
        if device < 0:
            device = discrete_gpu(devices)  # the dedicated card, not the integrated one ggml takes by default
    try:
        engine = WhisperEngine(cli, config.ROOT / t.whisper_model, t.whisper_threads, t.max_minutes,
                               t.whisper_workers, t.whisper_priority, t.whisper_batch, device, backend)
    except (Unavailable, OSError) as e:
        log.warning("Whisper off: %s", e)
        return None
    if backend == "vulkan":
        engine.runs_on = devices[device]["name"] if 0 <= device < len(devices) else "the first GPU Vulkan lists"
    return engine


# Videos worth hearing: stored, with sound (not GIFs), of messages without X's captions, not heard by this model
VIDEOS = ("SELECT DISTINCT f.sha256, m.extension, m.storage, coalesce(i.seconds, 0) FROM message_files f "
          "JOIN media m USING (sha256) LEFT JOIN media_info i USING (sha256) WHERE f.status = 'stored' "
          "AND m.mime LIKE 'video/%' AND f.role NOT LIKE '%animation%' AND f.role NOT LIKE '%thumbnail%' "
          "AND NOT EXISTS (SELECT 1 FROM link_captures c WHERE c.chat_id = f.chat_id AND c.message_id = f.message_id "
          "AND c.kind = 'captions' AND c.status = 'ok') "
          "AND NOT EXISTS (SELECT 1 FROM media_speech s WHERE s.sha256 = f.sha256 AND s.engine = ? AND s.version = ?)")

# Voice messages worth hearing: no transcript in the message, and Telegram refused one (or is not asked: {telegram})
VOICES = ("SELECT DISTINCT f.sha256, m.extension, m.storage, 0 FROM message_files f JOIN media m USING (sha256) "
          "JOIN latest_versions l ON l.chat_id = f.chat_id AND l.message_id = f.message_id WHERE f.status = 'stored' "
          "AND l.content_type = 'messageVoiceNote' AND f.role LIKE '%voice%' "
          "AND coalesce(json_extract(l.raw, '$.content.voice_note.speech_recognition_result.@type'), '') "
          "!= 'speechRecognitionResultText' {telegram} "
          "AND NOT EXISTS (SELECT 1 FROM media_speech s WHERE s.sha256 = f.sha256 AND s.engine = ? AND s.version = ?)")
TELEGRAM_REFUSED = ("AND EXISTS (SELECT 1 FROM link_captures c WHERE c.chat_id = f.chat_id AND "
                    "c.message_id = f.message_id AND c.kind = 'transcript' AND c.status = 'unavailable')")


def _path_of(db: sqlite3.Connection, sha256: str, extension: str, storage: str, work: Path) -> Path | None:
    """The file on disk: a stored file as it is, an inline one written to the work folder (deleted with it)."""
    if storage == "file":
        path = media.external_path(sha256, extension)
        return path if path.exists() else None
    row = db.execute("SELECT data FROM media WHERE sha256 = ?", (sha256,)).fetchone()
    if row is None or row[0] is None:
        return None
    path = work / f"{sha256}{extension}"
    path.write_bytes(bytes(row[0]))
    return path


def read_pending(db: sqlite3.Connection, engine: WhisperEngine, chat_id: int | None = None, label: str = "",
                 voice: bool = False, telegram_first: bool = True) -> int:
    """Hear every stored video (or voice message) of one chat, or all, not heard yet, in batches; returns how many.
    Commits as each batch is kept."""
    from .progress import Progress
    query = VOICES.format(telegram=TELEGRAM_REFUSED if telegram_first else "") if voice else VIDEOS
    rows = db.execute(query + (" AND f.chat_id = ?" if chat_id is not None else ""),
                      (engine.name, engine.version, *([chat_id] if chat_id is not None else []))).fetchall()
    rows = [r for r in rows if not r[3] or r[3] <= engine.max_minutes * 60]  # longer ones wait for a setting
    if not rows:
        return 0
    batches, batch, seconds = [], [], 0.0
    for row in rows:  # by count and by total sound: the WAVs of one batch are on disk together
        if batch and (len(batch) >= engine.batch or seconds + (row[3] or 60) > MAX_BATCH_SECONDS):
            batches.append(batch)
            batch, seconds = [], 0.0
        batch.append(row)
        seconds += row[3] or 60
    batches.append(batch)
    log.info("%s: Whisper will hear %s on %s (model %s, batches of %d, %s, %s priority)", label or "all chats",
             units.count(len(rows), "voice message" if voice else "video"), getattr(engine, "runs_on", "the CPU"), engine.version,
             engine.batch, units.count(engine.workers, "worker"), getattr(engine, "priority_name", "normal").replace("_", " "))
    progress = Progress(f"{label} {'voice' if voice else 'speech'}".strip(), total=len(rows),
                        unit="voice messages" if voice else "videos", chat_id=chat_id,
                        phase="transcribing voice messages" if voice else "transcribing videos")
    done = 0
    with tempfile.TemporaryDirectory(dir=config.OUTPUT_DIR, prefix=".speech-in-") as inline:
        paths = {r[0]: _path_of(db, r[0], r[1], r[2], Path(inline)) for r in rows}  # this thread: one connection

        def hear(rows_in: list) -> list[tuple[str, Heard | Exception | None]]:
            """Runs in a worker: only the engine, never the database."""
            present = [r[0] for r in rows_in if paths[r[0]] is not None]
            heard = engine.transcribe_many([paths[s] for s in present]) if present else []
            found = dict(zip(present, heard))
            return [(r[0], found.get(r[0])) for r in rows_in]

        with ThreadPoolExecutor(max_workers=engine.workers) as pool:  # whisper-cli is a process: threads wait
            futures = [pool.submit(hear, b) for b in batches]
            for future in as_completed(futures):
                try:
                    results = future.result()
                except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError) as e:
                    log.warning("%s: a Whisper batch of %s failed: %s", label or "all chats",
                                units.count(len(batches[futures.index(future)]), "file"), e)
                    progress.update(len(batches[futures.index(future)]), failed=len(batches[futures.index(future)]))
                    continue
                for sha256, result in results:
                    if result is None:
                        progress.update(1, missing=1)
                    elif isinstance(result, Undecodable):
                        progress.update(1, undecodable=1)  # not kept: tried again when a decoder appears
                    elif isinstance(result, Exception):
                        log.info("speech of %s: %s", sha256[:12], result)
                        progress.update(1, failed=1)
                    else:
                        _keep(db, engine, sha256, *result)
                        done += 1
                        progress.update(1, with_speech=int(bool(result[0])))
    progress.finish()
    return done


def _keep(db: sqlite3.Connection, engine, sha256: str, text: str, language: str) -> None:
    """Store what was heard and refresh the search text of every message holding the file."""
    db.execute("INSERT OR REPLACE INTO media_speech (sha256, engine, version, language, text, read_at) "
               "VALUES (?, ?, ?, ?, ?, datetime('now'))", (sha256, engine.name, engine.version, language, text))
    if text:
        for chat, message in db.execute("SELECT DISTINCT chat_id, message_id FROM message_files WHERE sha256 = ?",
                                        (sha256,)).fetchall():
            versions.reindex(db, chat, message)
    db.commit()


def read_all(db: sqlite3.Connection, settings, chat_id: int | None = None, label: str = "") -> int:
    """Videos, then voice messages, as `[transcripts]` says; returns how many files were heard."""
    done = 0
    if engine := engine_from(settings):
        done += read_pending(db, engine, chat_id, label)
    if voice_engine := engine_from(settings, for_voice=True):
        telegram_first = "telegram" in settings.transcripts.voice_sources
        done += read_pending(db, voice_engine, chat_id, label, voice=True, telegram_first=telegram_first)
    return done


def texts_of(db: sqlite3.Connection, chat_id: int, message_ids: list[int]) -> dict[int, list[tuple[str, str]]]:
    """message id -> (language, text) heard in its videos and voice messages (non-empty, each file once)."""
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
