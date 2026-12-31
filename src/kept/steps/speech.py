"""Speech in stored videos and voice messages: transcript source "whisper" (D046, Q43, Q44).

`[transcripts] sources` lists where a video's transcript comes from, in order. "x" (xcaptions.py) reads X's own
captions of a linked post; "whisper" covers what is left: each stored video (not GIFs, which have no sound) of a
message without captions, read once per model (the file's `speech` projection, D250: a video saved twice is read
once).
`voice_sources` does the same for voice messages: Telegram's own transcript first (Premium, extras.py), Whisper when
Telegram refused (no Premium) or is not listed.

The sound goes to temporary 16 kHz mono WAVs through Windows' Media Foundation (build/bin/win_audio.dll); whisper.cpp's
command-line tool (v1.9.6, approved in depbook: never the server) hears a **batch** of them in one run, so the model loads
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
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import TYPE_CHECKING

from kept.core import config, units
from kept.core.progress import _duration
from kept.steps import models as models_catalog
from kept.store import media, projections, versions
from kept.store.projections import FILE, OK

if TYPE_CHECKING:
    from kept.core.settings import Settings
    from kept.core.shapes import Job
    from kept.steps.pipeline import Done, Work

log = logging.getLogger("kept.speech")


class Unavailable(Exception):
    """The engine cannot run here (a missing tool, model or helper)."""


class Undecodable(Exception):
    """Windows has no decoder for this file's sound (Opus voice messages on some systems): left for later."""


WA_OK, WA_NO_AUDIO = 0, -1
# Windows process priority classes for whisper-cli (subprocess.*_PRIORITY_CLASS)
PRIORITIES = {"normal": 0x00000020, "below_normal": 0x00004000, "idle": 0x00000040}
CLI = {"vulkan": "whisper-cli-vulkan.exe", "cpu": "whisper-cli.exe"}  # in config.BIN_DIR
WAV_BYTES_PER_SECOND = 16000 * 2  # what win_audio writes: 16 kHz mono, 16-bit
MAX_BATCH_SECONDS = 2 * 3600  # sound per whisper-cli run at most (the WAVs take 115 MB an hour)

Heard = tuple[str, str]  # (text, language)


class WhisperEngine:
    name, title = "whisper", "Whisper"

    def __init__(
        self,
        cli: Path,
        model: Path,
        threads: int = 0,
        max_minutes: int = 30,
        workers: int = 1,
        priority: str = "below_normal",
        batch: int = 16,
        gpu_device: int = -1,
        backend: str = "cpu",
    ) -> None:
        helper = config.BIN_DIR / "win_audio.dll"
        for path, how in (
            (cli, "scripts\\build-whisper.cmd"),
            (model, "the model kept downloads on the Data folder page"),
            (helper, "scripts\\build-win-audio.cmd"),
        ):
            if not path.exists():
                raise Unavailable(f"{path} missing: {how}")
        self.cli, self.model, self.max_minutes, self.backend = cli, model, max_minutes, backend
        self.workers, self.batch = max(1, workers), max(1, batch)
        total = threads or max(1, (os.cpu_count() or 4) - 2)  # leave the machine some room
        self.threads = max(1, total // self.workers)  # per worker
        if priority not in PRIORITIES:
            raise Unavailable(f"whisper_priority {priority!r}: one of {', '.join(PRIORITIES)}")
        self.priority, self.priority_name = PRIORITIES[priority], priority
        self.runs_on = "the CPU"
        self.gpu_device = gpu_device  # the card it uses (gpu.py counts its memory there; -1: the dedicated one)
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
        with tempfile.TemporaryDirectory(dir=config.temp_dir(), prefix=".speech-") as work:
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
                    results[i] = RuntimeError(
                        f"no sound: code {code}, HRESULT {self.audio.wa_last_hresult() & 0xFFFFFFFF:#x}"
                    )
            if wavs:
                command = [str(self.cli), "-m", str(self.model), "-l", "auto", "-oj", "-np", "-t", str(self.threads)]
                for wav in wavs.values():
                    command += ["-f", str(wav)]  # each result lands beside its input: <i>.wav.json
                sound = sum(max(0, w.stat().st_size - 44) for w in wavs.values()) / WAV_BYTES_PER_SECOND
                log.debug(
                    "whisper-cli: %s, %s of sound (decoded in %s): %s",
                    units.count(len(wavs), "file"),
                    _duration(sound),
                    _duration(time.monotonic() - started),
                    subprocess.list2cmdline(command),
                )
                ran = time.monotonic()
                done = subprocess.run(
                    command,
                    capture_output=True,
                    env=self.env,
                    timeout=max(600, self.max_minutes * 60 * 4) * len(wavs),
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | self.priority,
                )
                took = time.monotonic() - ran
                stderr = done.stderr.decode("utf-8", "replace")
                for line in [out for out in stderr.splitlines() if "ggml_vulkan:" in out and "=" in out][:2]:
                    log.debug("whisper-cli: %s", line.strip())  # the GPU it ran on
                if done.returncode:
                    log.warning(
                        "whisper-cli stopped with exit code %d after %s: %s",
                        done.returncode,
                        _duration(took),
                        " ".join(stderr[-500:].split()),
                    )
                else:
                    log.debug(
                        "whisper-cli: %s heard in %s (%.1fx real time)",
                        units.count(len(wavs), "file"),
                        _duration(took),
                        sound / took if took > 0 else 0,
                    )
                for i, wav in wavs.items():
                    out = wav.with_name(wav.name + ".json")
                    if not out.exists():
                        results[i] = RuntimeError(
                            f"whisper-cli gave no result ({done.returncode}): "
                            f"{done.stderr.decode('utf-8', 'replace')[-300:]}"
                        )
                        continue
                    found = json.loads(out.read_text(encoding="utf-8", errors="replace"))
                    text = "\n".join(" ".join((s.get("text") or "").split()) for s in found.get("transcription") or [])
                    results[i] = (text.strip(), (found.get("result") or {}).get("language", ""))
        return [r if r is not None else RuntimeError("not heard") for r in results]


def engine_from(settings: "Settings", for_voice: bool = False) -> WhisperEngine | None:
    """Whisper as configured, or None (not among the sources, or it cannot run here: logged once). A missing Vulkan
    build falls back to the CPU one."""
    t = settings.transcripts
    if "whisper" not in (t.voice_sources if for_voice else t.sources):
        return None
    backend = t.whisper_backend if t.whisper_backend in CLI else "cpu"
    cli = config.ROOT / t.whisper_cli if t.whisper_cli else config.BIN_DIR / CLI[backend]
    if not t.whisper_cli and backend == "vulkan" and not cli.exists():
        log.warning("Whisper: %s missing (scripts\\build-whisper.cmd vulkan): using the CPU build", cli)
        backend, cli = "cpu", config.BIN_DIR / CLI["cpu"]
    device, devices = t.whisper_gpu_device, []
    if backend == "vulkan" and cli.exists():
        from kept.steps import gpu

        devices = gpu.devices()
        if device < 0:  # the dedicated card, not the integrated one ggml takes by default
            device = gpu.dedicated()
            device = -1 if device is None else device
    try:
        engine = WhisperEngine(
            cli,
            config.model_path(t.whisper_model),
            t.whisper_threads,
            t.max_minutes,
            t.whisper_workers,
            t.whisper_priority,
            t.whisper_batch,
            device,
            backend,
        )
    except (Unavailable, OSError) as e:
        log.warning("Whisper off: %s", e)
        return None
    if backend == "vulkan":
        engine.runs_on = devices[device]["name"] if 0 <= device < len(devices) else "the first GPU Vulkan lists"
    return engine


SPEECH = "speech"  # the projections' kind: what is said in a file (D250)
HEARD = (  # a file this engine heard as it hears now
    "EXISTS (SELECT 1 FROM projections s WHERE s.resource_kind = 'file' AND s.resource_key = f.sha256 AND "
    "s.kind = 'speech' AND s.producer = ? AND s.version = ?)"
)


def producer(engine: "WhisperEngine") -> projections.Producer:
    """The engine as a producer of what is said in a file, below Telegram's own transcripts (strength 2: Q299 "a")."""
    return projections.Producer(SPEECH, engine.name, 1, engine.version, (FILE,), engine.title)


# a file with a stronger transcript than Whisper's (Telegram's, Q299 "a"): not heard; one Telegram has none for (not
# asked, refused, could not) is (the user: "but you should allow whisper too if transcript isn't available")
STRONGER = (
    "NOT EXISTS (SELECT 1 FROM projections t WHERE t.resource_kind = 'file' AND t.resource_key = f.sha256 AND "
    "t.kind = 'speech' AND t.status = 'ok' AND t.strength > 1)"
)

# each file's strongest transcript only (Whisper's beside Telegram's says it twice), and not Telegram's on the message
# that holds it in its own text (shown there already)
SHOWN = (
    "NOT EXISTS (SELECT 1 FROM projections t WHERE t.resource_kind = 'file' AND t.resource_key = s.resource_key AND "
    "t.kind = 'speech' AND t.status = 'ok' AND t.strength > s.strength AND trim(t.value) != '') AND NOT (s.producer "
    "= 'telegram' AND EXISTS (SELECT 1 FROM message_facts x WHERE x.chat_id = f.chat_id AND x.message_id = "
    "f.message_id AND x.transcribed = 1))"
)


# Videos worth hearing: stored, with sound (not GIFs), of messages without X's captions, not heard by this model
VIDEOS = (
    "SELECT DISTINCT f.sha256, m.extension, m.storage, coalesce(i.seconds, 0) FROM message_files f "
    "JOIN media m USING (sha256) LEFT JOIN media_info i USING (sha256) WHERE f.status = 'stored' "
    "AND m.mime LIKE 'video/%' AND f.role NOT LIKE '%animation%' AND f.role NOT LIKE '%thumbnail%' "
    "AND NOT EXISTS (SELECT 1 FROM link_captures c WHERE c.chat_id = f.chat_id AND c.message_id = f.message_id "
    "AND c.kind = 'captions' AND c.status = 'ok') "
    "AND " + STRONGER + " AND NOT " + HEARD
)

# Voice messages worth hearing: no transcript in the message, and Telegram refused one (or is not asked: {telegram})
VOICES = (
    "SELECT DISTINCT f.sha256, m.extension, m.storage, 0 FROM message_files f JOIN media m USING (sha256) "
    "JOIN message_facts x ON x.chat_id = f.chat_id AND x.message_id = f.message_id WHERE f.status = 'stored' "
    "AND x.kind = 'voice' AND f.role LIKE '%voice%' AND x.transcribed = 0 {telegram} "
    "AND " + STRONGER + " AND NOT " + HEARD
)
TELEGRAM_REFUSED = (
    "AND EXISTS (SELECT 1 FROM link_captures c WHERE c.chat_id = f.chat_id AND "
    "c.message_id = f.message_id AND c.kind = 'transcript' AND c.status = 'unavailable')"
)


class SpeechStep:
    """What is said in videos (or voice messages), heard by Whisper (D046), as a runner step (D061): the GPU when
    Whisper runs there, else the CPU; after downloads. A batch is one whisper-cli run per worker."""

    unit = "videos"
    power = "high"  # Whisper on the graphics card, or every core (D132)
    produces = ("text:transcript",)
    seconds_each = 10.0  # a video heard by Whisper on the GPU, until this run measures its own pace

    def __init__(
        self,
        engine: WhisperEngine,
        chat_id: int | None = None,
        voice: bool = False,
        telegram_first: bool = True,
        label: str = "",
    ) -> None:
        self.engine, self.chat_id, self.voice, self.telegram_first, self.label = (
            engine,
            chat_id,
            voice,
            telegram_first,
            label,
        )
        self.name = "voice" if voice else "speech"
        self.accepts = ("file:audio",) if voice else ("file:video",)
        self.phase = "transcribing voice messages" if voice else "transcribing videos"
        self.unit = "voice messages" if voice else "videos"
        self.doctor = "voice messages never transcribed" if voice else "videos never transcribed"  # the Doctor's line
        self.uses = ("gpu",) if "GPU" in getattr(engine, "runs_on", "") else ("cpu",)
        self.batch = engine.batch * max(1, engine.workers)
        self._announced = False

    @property
    def scope(self) -> str:
        return "this chat" if self.chat_id is not None else "the archive"

    def message_share(self, db: sqlite3.Connection) -> float | None:
        """Of the messages with videos (or voice messages), those whose every one is heard by this model (Q118)."""
        from kept.steps.pipeline import message_share

        kind = (
            "f.role LIKE '%voice%'"
            if self.voice
            else ("m.mime LIKE 'video/%' AND f.role NOT LIKE '%animation%' AND f.role NOT LIKE '%thumbnail%'")
        )
        return message_share(
            db,
            kind,
            HEARD,
            (self.engine.name, self.engine.version),
            self.chat_id,
        )

    def done_count(self, db: sqlite3.Connection) -> int:
        """Videos (or voice messages) already heard by this model: the bar counts them too."""
        kind = "f.role LIKE '%voice%'" if self.voice else "m.mime LIKE 'video/%'"
        chat = " AND f.chat_id = ?" if self.chat_id is not None else ""
        return db.execute(
            "SELECT count(DISTINCT f.sha256) FROM message_files f JOIN media m USING (sha256) WHERE f.status = "
            f"'stored' AND {kind} AND " + HEARD + chat,
            (self.engine.name, self.engine.version, *([self.chat_id] if self.chat_id is not None else [])),
        ).fetchone()[0]

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int | None]:
        """Each video's or voice message's chat, for the main page's order (D135)."""
        from kept.steps.pipeline import file_chats

        files = file_chats(db)
        return lambda work: files.get(work.key)

    def pending(self, db: sqlite3.Connection) -> "list[Work]":
        from kept.steps.pipeline import Work

        query = VOICES.format(telegram=TELEGRAM_REFUSED if self.telegram_first else "") if self.voice else VIDEOS
        from kept.store.chat_settings import off_sql

        rows = db.execute(
            query + off_sql("transcripts") + (" AND f.chat_id = ?" if self.chat_id is not None else ""),
            (self.engine.name, self.engine.version, *([self.chat_id] if self.chat_id is not None else [])),
        ).fetchall()
        rows = [r for r in rows if not r[3] or r[3] <= self.engine.max_minutes * 60]  # longer ones wait for a setting
        if rows and not self._announced:
            self._announced = True
            log.info(
                "%s: Whisper will hear %s on %s (model %s, batches of %d, %s, %s priority)",
                self.label or "all chats",
                units.count(len(rows), "voice message" if self.voice else "video"),
                getattr(self.engine, "runs_on", "the CPU"),
                self.engine.version,
                self.engine.batch,
                units.count(self.engine.workers, "worker"),
                getattr(self.engine, "priority_name", "normal").replace("_", " "),
            )
        return [Work(r[0], (r[1], r[2], r[3])) for r in rows]

    def process(self, db: sqlite3.Connection, batch: "list[Work]") -> "list[Done]":
        from kept.steps.pipeline import Done

        runs: list[list[Work]] = []
        run: list[Work] = []
        seconds = 0.0
        for item in batch:  # by count and by total sound: the WAVs of one run are on disk together
            length = item.payload[2] or 60
            if run and (len(run) >= self.engine.batch or seconds + length > MAX_BATCH_SECONDS):
                runs.append(run)
                run, seconds = [], 0.0
            run.append(item)
            seconds += length
        runs.append(run)
        found: list[Done] = []
        with tempfile.TemporaryDirectory(dir=config.temp_dir(), prefix=".speech-in-") as inline:
            paths = {i.key: media.path_on_disk(db, i.key, i.payload[0], i.payload[1], Path(inline)) for i in batch}

            def hear(items: "list[Work]") -> list[tuple[str, Heard | Exception | None]]:
                """Runs in a worker: only the engine, never the database."""
                present = [(i.key, path) for i in items if (path := paths[i.key]) is not None]
                heard = self.engine.transcribe_many([path for _, path in present]) if present else []
                return list(zip([key for key, _ in present], heard, strict=True)) + [
                    (i.key, None) for i in items if paths[i.key] is None
                ]

            with ThreadPoolExecutor(max_workers=self.engine.workers) as pool:  # whisper-cli is a process
                futures = {pool.submit(hear, r): r for r in runs}
                for future in as_completed(futures):
                    try:
                        results = future.result()
                    except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError) as e:
                        log.warning(
                            "%s: a Whisper batch of %s failed: %s",
                            self.label or "all chats",
                            units.count(len(futures[future]), "file"),
                            e,
                        )
                        found += [Done(i.key, error=str(e)) for i in futures[future]]
                        continue
                    for key, result in results:
                        if result is None:
                            found.append(Done(key, error="missing from the media store"))
                        elif isinstance(result, Undecodable):  # not kept: tried again when a decoder appears
                            found.append(Done(key, error=str(result)))
                        elif isinstance(result, Exception):
                            log.info("speech of %s: %s", key[:12], result)
                            found.append(Done(key, error=str(result)))
                        else:
                            found.append(Done(key, result))
        return found

    def keep(self, db: sqlite3.Connection, done: "list[Done]") -> None:
        for item in done:
            _keep(db, self.engine, item.key, *item.result)


def read_pending(
    db: sqlite3.Connection,
    engine: WhisperEngine,
    chat_id: int | None = None,
    label: str = "",
    voice: bool = False,
    telegram_first: bool = True,
) -> int:
    """Hear every stored video (or voice message) of one chat, or all, not heard yet; returns how many. The speech
    step alone on the runner; `db` names the archive (each step opens its own connection)."""
    from kept.steps import pipeline
    from kept.store import archive

    step = SpeechStep(engine, chat_id, voice, telegram_first, label)
    return pipeline.Runner(archive.connect, label=label, chat_id=chat_id).run([step]).kept.get(step.name, 0)


def _keep(db: sqlite3.Connection, engine: WhisperEngine, sha256: str, text: str, language: str) -> None:
    """Keep what was heard as the file's `speech` projection ("" when nothing is said, still heard), its text among
    the texts with the language heard, and refresh the search text of every message holding the file."""
    if text.strip():
        projections.remember_text(db, text, language)
    projections.keep(db, producer(engine), FILE, sha256, OK, text)
    if text:
        for chat, message in db.execute(
            "SELECT DISTINCT chat_id, message_id FROM message_files WHERE sha256 = ?", (sha256,)
        ).fetchall():
            versions.reindex(db, chat, message)
    db.commit()


def read_all(db: sqlite3.Connection, settings: "Settings", chat_id: int | None = None, label: str = "") -> int:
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
    heard = db.execute(
        f"SELECT DISTINCT f.message_id, s.value FROM message_files f JOIN projections s ON s.resource_kind = 'file' "
        f"AND s.resource_key = f.sha256 AND s.kind = 'speech' AND s.status = 'ok' WHERE f.chat_id = ? AND "
        f"f.message_id IN ({marks}) AND f.status = 'stored' AND trim(s.value) != '' AND {SHOWN}",
        (chat_id, *message_ids),
    ).fetchall()
    languages = projections.languages_of(db, [text for _, text in heard])  # as heard, kept with the text
    for message_id, text in heard:
        found.setdefault(message_id, []).append((languages.get(text, ""), text))
    return found


# ---------------------------------------------------------------- the module (D101)

from dataclasses import dataclass  # noqa: E402
from typing import Any  # noqa: E402


@dataclass(frozen=True)
class TranscriptSettings:
    """Where a video's transcript comes from, tried in order: "fxembed" (X's captions as FxEmbed lists them,
    FxEmbed#2858: two fewer requests to X per video), "x" (X's own captions, from X's video server), "whisper"
    (local)."""

    sources: tuple[str, ...] = ("fxembed", "x", "whisper")
    # Voice messages: Telegram's own transcript (Premium), then Whisper when Telegram refused (no Premium)
    voice_sources: tuple[str, ...] = ("telegram", "whisper")
    whisper_backend: str = "vulkan"  # "vulkan" (the GPU) or "cpu"; a missing Vulkan build falls back to the CPU one
    whisper_cli: str = ""  # an explicit whisper-cli path (from the project folder); "" picks by backend
    whisper_gpu_device: int = -1  # Vulkan device index (vulkaninfo's order); -1: the first discrete GPU
    whisper_batch: int = 16  # files per whisper-cli run: the model loads once per run
    whisper_model: str = "ggml-large-v3-turbo-q5_0.bin"  # in the models folder (config.model_path)
    whisper_threads: int = 0  # 0: the CPU's cores minus two; split between the workers
    whisper_workers: int = 1  # videos heard at once (helps with many short clips: the model loads per video)
    whisper_priority: str = "below_normal"  # "normal", "below_normal" or "idle": Whisper yields to other work
    max_minutes: int = 30  # longer videos are not heard (they would take long on the CPU)


def parse_settings(values: dict[str, Any]) -> TranscriptSettings:
    """[transcripts] of the layered settings (a missing value: its default)."""
    data = {"transcripts": values}
    return TranscriptSettings(
        sources=tuple(str(s).lower() for s in data.get("transcripts", {}).get("sources", TranscriptSettings.sources)),
        voice_sources=tuple(
            str(s).lower() for s in data.get("transcripts", {}).get("voice_sources", TranscriptSettings.voice_sources)
        ),
        whisper_backend=str(
            data.get("transcripts", {}).get("whisper_backend", TranscriptSettings.whisper_backend)
        ).lower(),
        whisper_cli=str(data.get("transcripts", {}).get("whisper_cli", TranscriptSettings.whisper_cli)),
        whisper_gpu_device=int(data.get("transcripts", {}).get("whisper_gpu_device", -1)),
        whisper_batch=max(1, int(data.get("transcripts", {}).get("whisper_batch", TranscriptSettings.whisper_batch))),
        whisper_model=str(data.get("transcripts", {}).get("whisper_model", TranscriptSettings.whisper_model)),
        whisper_threads=int(data.get("transcripts", {}).get("whisper_threads", 0)),
        whisper_workers=max(1, int(data.get("transcripts", {}).get("whisper_workers", 1))),
        whisper_priority=str(
            data.get("transcripts", {}).get("whisper_priority", TranscriptSettings.whisper_priority)
        ).lower(),
        max_minutes=int(data.get("transcripts", {}).get("max_minutes", TranscriptSettings.max_minutes)),
    )


def _steps(settings: "Settings", chat_id: int | None = None, label: str = "") -> list[SpeechStep]:
    found: list[SpeechStep] = []
    if engine := engine_from(settings):
        found.append(SpeechStep(engine, chat_id, label=label))
    if engine := engine_from(settings, for_voice=True):
        found.append(
            SpeechStep(
                engine,
                chat_id,
                voice=True,
                label=label,
                telegram_first="telegram" in settings.transcripts.voice_sources,
            )
        )
    return found


def health(current: "Settings") -> list[dict[str, Any]]:
    """This PC, for Whisper: its two builds, its model, the GPU it would use, the sound from videos."""
    from kept.core import config, units
    from kept.steps.modules import built

    bin_dir = config.BIN_DIR
    found = [
        built("Whisper on the GPU", bin_dir / "whisper-cli-vulkan.exe", "scripts\\build-whisper.cmd vulkan"),
        built("Whisper on the CPU", bin_dir / "whisper-cli.exe", "scripts\\build-whisper.cmd"),
    ]
    model = config.model_path(current.transcripts.whisper_model)
    found.append(
        {
            "what": "Whisper model",
            "state": "ok" if model.exists() else "warn",
            "detail": f"{model.name}, {units.size(model.stat().st_size)}"
            if model.exists()
            else f"{model.name} missing: Download it under Data and models",
        }
    )
    from kept.steps import gpu

    devices = gpu.devices()
    chosen = current.transcripts.whisper_gpu_device
    if chosen < 0:
        chosen = gpu.dedicated()
        chosen = -1 if chosen is None else chosen
    found.append(
        {
            "what": "GPU",
            "state": "ok" if devices else "warn",
            "detail": (devices[chosen]["name"] + " (used)")
            if 0 <= chosen < len(devices)
            else ("none found by vulkaninfo" if not devices else "automatic: no dedicated card found"),
        }
    )
    found.append(built("Sound from videos", bin_dir / "win_audio.dll", "scripts\\build-win-audio.cmd"))
    return found


from kept.steps.modules import Limit, Module  # noqa: E402


def _whisper(settings: "Settings", live: bool, voice: bool = False) -> dict[str, Any]:
    engine = engine_from(settings, for_voice=voice)
    if engine is None:
        return {
            "state": "warn",
            "detail": "whisper-cli or its model is missing",
            "where": "a Command Prompt in the project folder",
            "commands": ["scripts\\build-whisper.cmd vulkan", "scripts\\build-whisper.cmd"],
        }
    return {"state": "ok", "detail": f"runs on {getattr(engine, 'runs_on', 'the CPU')}, model {engine.version}"}


ENGINES = (  # Whisper among the transcript sources (D068): for videos and for voice messages
    Module("transcripts.sources", "whisper", "Whisper", lambda s, live: _whisper(s, live), {"gpu": Limit(1)}),
    Module(
        "transcripts.voice_sources",
        "whisper",
        "Whisper",
        lambda s, live: _whisper(s, live, voice=True),
        {"gpu": Limit(1)},
    ),
)


def documents(db: sqlite3.Connection, sha256: str | None = None) -> list[tuple[str, str, str]]:
    """Its texts for the search index (a service, D101): each file's transcript; one file's with `sha256` (D184)."""
    one, args = (" AND s.resource_key = ?", [sha256]) if sha256 else ("", [])
    return [
        ("transcript", sha, text)
        for sha, text in db.execute(
            "SELECT resource_key, group_concat(value, char(10)) FROM projections s WHERE resource_kind = 'file' AND "
            "kind = 'speech' AND "
            "status = 'ok' AND trim(value) != '' AND NOT EXISTS (SELECT 1 FROM projections t WHERE t.resource_kind = "
            "'file' AND t.resource_key = s.resource_key AND t.kind = 'speech' AND t.status = 'ok' AND t.strength > "
            f"s.strength AND trim(t.value) != ''){one} GROUP BY resource_key",  # its strongest only, once
            args,
        )
    ]


def texts_of_message(db: sqlite3.Connection, chat_id: int, message_id: int) -> list[str]:
    """What is said in a message's stored videos and voice messages (a service), once each."""
    return [
        r[0]
        for r in db.execute(
            "SELECT DISTINCT s.value FROM message_files f JOIN projections s ON s.resource_kind = 'file' AND "
            "s.resource_key = f.sha256 AND s.kind = 'speech' AND s.status = 'ok' WHERE f.chat_id = ? AND "
            "f.message_id = ? AND f.status = 'stored' AND trim(s.value) != '' AND " + SHOWN,
            (chat_id, message_id),
        )
    ]


from kept.core import components, registry  # noqa: E402

# What it needs to run (D239), for videos and for voice messages: told once, read by its circle and the Doctor
CANNOT = "Whisper cannot run on this PC (Settings, Transcripts; Models)"
CONDITIONS = (
    components.Condition(
        "transcripts.chat", components.CHAT,
        lambda settings, chosen: "off in this chat's settings"
        if chosen is not None and not chosen.get("transcripts", True) else "",
    ),
    components.Condition(
        "whisper.videos", components.SETTING,
        lambda settings, chosen: "" if "whisper" in settings.transcripts.sources else "Whisper is off for videos in Settings",
    ),
    components.Condition(
        "whisper.voices", components.SETTING,
        lambda settings, chosen: "" if "whisper" in settings.transcripts.voice_sources
        else "Whisper is off for voice messages in Settings",
    ),
    components.Condition(
        "whisper.runs", components.HERE,
        lambda settings, chosen: "" if components.quietly(log, lambda: engine_from(settings)) is not None else CANNOT,
    ),
    components.Condition(
        "whisper.runs.voice", components.HERE,
        lambda settings, chosen: ""
        if components.quietly(log, lambda: engine_from(settings, for_voice=True)) is not None else CANNOT,
    ),
)  # fmt: skip
COMPONENTS = (
    components.Component(
        "speech", "Transcripts of videos", conditions=("transcripts.chat", "whisper.videos", "whisper.runs"),
        step="speech", what="videos never transcribed", unit="video",
    ),
    components.Component(
        "voice", "Transcripts of voice messages", conditions=("transcripts.chat", "whisper.voices", "whisper.runs.voice"),
        step="voice", what="voice messages never transcribed", unit="voice message",
    ),
)  # fmt: skip

# Its settings, as the settings page and `kept settings` show them (D101: published by the module)
SECTION = (
    "🗣",
    "Transcripts",
    "What is said in videos and voice messages: X's own captions, Telegram's transcripts, Whisper on this PC.",
    False,
)
DECLARES = {
    "transcripts.sources": dict(
        label="Video transcripts, in order",
        kind="order",
        options={
            "x": ("X captions", "the captions X shows on a linked post's video (asks X's video server, once per post)"),
            "fxembed": ("FxEmbed captions", "X's captions as FxEmbed lists them: two fewer requests to X per video"),
            "whisper": ("Whisper", "speech-to-text on this PC, for every other video"),
        },
        help="Tried from the top; drag to reorder, switch a source off to skip it.",
        applies="sync",
    ),
    "transcripts.voice_sources": dict(
        label="Voice messages, in order",
        kind="order",
        options={
            "telegram": ("Telegram", "Telegram's own transcript (Premium, or the weekly free tries)"),
            "whisper": ("Whisper", "speech-to-text on this PC, for the ones Telegram refused"),
        },
        help="Without Telegram, Whisper hears every voice message.",
        applies="sync",
    ),
    "transcripts.whisper_backend": dict(
        label="Whisper runs on",
        kind="choice",
        choices={"vulkan": "GPU (Vulkan)", "cpu": "CPU"},
        help="The GPU is about ten times faster here; a missing GPU build falls back to the CPU one.",
        applies="sync",
    ),
    "transcripts.whisper_gpu_device": dict(
        label="GPU",
        kind="gpu",
        help="Which graphics card Whisper uses. Automatic picks the first dedicated card "
        "(the built-in Intel one is slower than the CPU).",
        applies="sync",
    ),
    "transcripts.whisper_batch": dict(
        label="Files per run",
        kind="int",
        min=1,
        max=64,
        unit="files",
        help="Whisper loads its model once per run: bigger batches spend less time loading.",
        applies="sync",
    ),
    "transcripts.whisper_workers": dict(
        label="Runs at once",
        kind="int",
        min=1,
        max=4,
        unit="runs",
        help="Several runs share the threads; helps with many short clips on the CPU.",
        applies="sync",
    ),
    "transcripts.whisper_threads": dict(
        label="CPU threads",
        kind="int",
        min=0,
        max=64,
        unit="threads",
        help="0: the CPU's cores minus two.",
        applies="sync",
    ),
    "transcripts.whisper_priority": dict(
        label="Priority",
        kind="choice",
        choices={"below_normal": "Below normal", "idle": "Only when idle", "normal": "Normal"},
        help="How much Whisper yields to whatever else the PC is doing.",
        applies="sync",
    ),
    "transcripts.max_minutes": dict(
        label="Longest video heard",
        kind="int",
        min=1,
        max=600,
        unit="minutes",
        help="Longer videos are skipped.",
        applies="sync",
    ),
    "transcripts.whisper_model": dict(
        label="Model file",
        kind="text",
        advanced=True,
        help="From the project folder (the approved one, by its SHA-256).",
        applies="sync",
    ),
    "transcripts.whisper_cli": dict(
        label="whisper-cli path", kind="text", advanced=True, help='Empty: picked by "Whisper runs on".', applies="sync"
    ),
}


def transcribe_command(argv: list[str]) -> int:
    """`kept whisper transcribe [--chat ID ...]`: videos and voice messages not heard yet, by Whisper."""
    from kept.core import settings
    from kept.core import shapes as options
    from kept.store import archive

    rules = settings.load()
    engine = engine_from(rules) or engine_from(rules, for_voice=True)
    if engine is None:
        print("Whisper is off: not among [transcripts] sources, or it cannot run here (see logs/kept.log).")
        return 1
    db = archive.connect()
    try:
        chats = [int(c) for c in options.options(argv, "--chat") if c.lstrip("-").isdigit()] or [None]
        for chat_id in chats:
            done = read_all(db, rules, chat_id, str(chat_id) if chat_id else "all chats")
            print(
                f"{chat_id or 'All chats'}: {done} files heard ({engine.version}, {engine.backend}, "
                f"{engine.threads} threads, batches of {engine.batch})."
            )
    finally:
        db.close()
    return 0


def _command_tree() -> dict[str, Any]:
    """Its command group, named after the module (`kept whisper`, Q165)."""
    from kept.core.shapes import Action

    return {
        "whisper": (
            "what is said in videos and voice messages: Whisper on this PC",
            {
                "transcribe": Action(
                    "[--chat ID ...]", "hear the videos and voice messages not heard yet", transcribe_command
                )
            },
        )
    }


def _jobs() -> "tuple[Job, ...]":
    from kept.core.shapes import CHATS, Job

    return (
        Job(
            "transcribe", "Transcribe", "Only Whisper. No Telegram.", ("whisper", "transcribe"), (CHATS,), power="high"
        ),
    )


def _whisper_needed(settings: "Settings") -> str:
    t = settings.transcripts
    if "whisper" not in t.sources and "whisper" not in t.voice_sources:
        return ""
    return "Whisper is among the transcript sources" if Path(t.whisper_model).name == WHISPER_FILE else ""


WHISPER_FILE = "ggml-large-v3-turbo-q5_0.bin"
DOWNLOADS = (
    models_catalog.Model(
        "whisper",
        "Whisper large-v3-turbo (q5_0)",
        "speech to text: video and voice transcripts",
        (
            models_catalog.File(
                WHISPER_FILE,
                f"{models_catalog.HF}/ggerganov/whisper.cpp/resolve/main/{WHISPER_FILE}",
                574041195,
                "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2",
            ),
        ),
        needed=_whisper_needed,
    ),
)


def _chat_off(settings: "Settings", on: bool) -> "Settings":
    """A chat with transcripts off: no source transcribes its videos and voice messages, nor its links' (D080, D211)."""
    import dataclasses

    if on:
        return settings
    settings = settings.with_section(
        "transcripts", dataclasses.replace(settings.transcripts, sources=(), voice_sources=())
    )
    return settings.with_section("links", dataclasses.replace(settings.links, transcripts=False))


CHAT_SETTINGS = {
    "transcripts": dict(
        label="Transcripts",
        kind="bool",
        default=True,
        short="Transcripts",
        help="Transcribe this chat's videos and voice messages (Telegram, X captions, Whisper).",
        applies=_chat_off,
    )
}

registry.register(
    registry.Plugin(
        "whisper",
        "What is said in videos and voice messages",
        resources="web/speech",  # its package (steps) holds other modules: a folder of its own in steps/web
        contributes={
            "kept.card-parts": ("card-parts.js",),
            "kept.stages": (
                registry.Stage(
                    "transcribing",
                    "🎙",
                    "Transcripts",
                    60,
                    needs_files=True,
                    off=components.off("speech", "voice"),
                    held=components.held("speech", "voice"),
                ),
            ),
            "kept.levels": (
                {  # Light: the transcripts others give (X's captions, Telegram's own); the others add Whisper (D215)
                    "light": {
                        "settings": {"transcripts.sources": ["fxembed", "x"], "transcripts.voice_sources": ["telegram"]}
                    },
                    "recommended": {
                        "settings": {
                            "transcripts.sources": ["fxembed", "x", "whisper"],
                            "transcripts.voice_sources": ["telegram", "whisper"],
                        },
                        "models": ["whisper"],
                    },
                    "best": {
                        "settings": {
                            "transcripts.sources": ["fxembed", "x", "whisper"],
                            "transcripts.voice_sources": ["telegram", "whisper"],
                        },
                        "models": ["whisper"],
                    },
                },
            ),
            "kept.guide-checks": (
                {
                    "Whisper on the GPU": ("Transcribing on the graphics card", True),
                    "Whisper on the CPU": ("Transcribing on the processor", True),
                    "Whisper model": ("The transcription model", True),
                    "GPU": ("Graphics card", False),
                    "Sound from videos": ("Reading the sound of videos", False),
                },
            ),
            "kept.text-words": ("what is said in it",),
            "kept.chat-settings": (CHAT_SETTINGS,),
            "kept.commands": (_command_tree(),),
            "kept.settings": (
                registry.SettingsSection(
                    key="transcripts",
                    section=SECTION,
                    declares=DECLARES,
                    defaults=TranscriptSettings,
                    parse=parse_settings,
                ),
            ),
            "kept.health": (health,),
            "kept.dataflow": (
                registry.Dataflow(
                    accepts=("file:video", "file:audio"),
                    produces=SpeechStep.produces,
                    publishes=("text-in-file", "card-part:heard"),
                    consumes=("gpu",),
                ),
            ),
            "kept.engines": ENGINES,
            "kept.jobs": _jobs(),
            "kept.models": DOWNLOADS,
            "kept.components": COMPONENTS,
            "kept.steps": (_steps,),
        },
        services={
            components.SERVICE: tuple(components.condition(c) for c in CONDITIONS),
            "documents": registry.Service(documents),
            "transcripts-of": registry.Service(texts_of),
            "texts-of-message": registry.Service(texts_of_message),
        },
    )
)
