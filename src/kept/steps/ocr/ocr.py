"""Text in pictures (Q41): read once per stored picture, kept as a projection of its file (`ocr`, D249; a vision
model's description too, `description`), searchable, shown under the picture.

Engines are a setting (`[ocr] engine`): "windows" (Windows' own OCR through build/bin/win_ocr.dll: offline, no third
party; reads the languages whose OCR component is installed: `install_commands` gives the DISM lines, the same
in every Windows display language) or "none". Docker, later,
needs an engine that runs there (a local model server, OpenRouter): one more class with `name`, `version` and
`read`. A picture is read by each engine once (by sha256: a picture saved twice is read once); the engine's name and
version are kept, so a better one can read them again.
"""

import ctypes
import difflib
import logging
import re
import sqlite3
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from kept.core import config, units
from kept.steps.modules import PROJECT_CMD
from kept.store import media, projections, versions
from kept.store.projections import FILE, OK

if TYPE_CHECKING:
    from kept.core.settings import Settings
    from kept.core.shapes import Job
    from kept.steps.models import Model
    from kept.steps.pipeline import Done, Work

log = logging.getLogger("kept.ocr")
CUT_WORDS = {  # why a vision model's reading is not whole, in the log's words
    "loop": "the model looped; the repeat was cut",
    "limit": "its text is longer than the answer limit; the rest is not read",
}


class Engine(Protocol):
    name: str
    version: str

    def read(self, data: bytes) -> tuple[str, str]:
        """(the text, the language it was read as) of one picture."""


class Unavailable(Exception):
    """The engine cannot read at all here (its DLL, or no OCR language installed). `problem` is the short reason;
    `where` and `commands` say how to fix it; str() gives all of it, for the log."""

    def __init__(self, problem: str, where: str = "", commands: tuple[str, ...] = ()) -> None:
        self.problem, self.where, self.commands = problem, where, tuple(commands)
        fix = f". To fix it, run in {where}:\n  " + "\n  ".join(commands) if commands else ""
        super().__init__(problem + fix)


ADMIN_POWERSHELL = "a terminal opened as administrator (right-click Start, then Terminal (Admin))"
# Windows names its OCR components by a full language tag; a bare language gets its usual region
REGIONS = {
    "en": "en-US",
    "uk": "uk-UA",
    "ja": "ja-JP",
    "zh": "zh-CN",
    "ko": "ko-KR",
    "cs": "cs-CZ",
    "da": "da-DK",
    "el": "el-GR",
    "sv": "sv-SE",
    "nb": "nb-NO",
    "sr": "sr-Latn-RS",
    "pt": "pt-PT",
    "ar": "ar-SA",
}


def full_tag(language: str) -> str:
    if "-" in language:
        return language
    return REGIONS.get(language.lower(), f"{language.lower()}-{language.upper()}")


def install_commands(languages: Iterable[str]) -> tuple[str, ...]:
    """DISM lines installing Windows' OCR for these languages (as administrator, in PowerShell or cmd). The names
    don't depend on the display language, unlike the Settings app's menus. DISM, not Add-WindowsCapability: on this
    PC (2026-12-14) the latter failed with "source files not found" where DISM installed the same component."""
    return tuple(
        f"dism /Online /Add-Capability /CapabilityName:Language.OCR~~~{full_tag(lang)}~0.0.1.0"
        for lang in dict.fromkeys(full_tag(lang) for lang in languages)
    )


WO_OK, WO_NO_LANGUAGE, WO_BUFFER_TOO_SMALL = 0, -1, -4


# A word as people write it: letters of one alphabet, lower case, Capitalised or ALL CAPS, maybe with a hyphen or
# an apostrophe inside, punctuation around it. A recognizer reading another alphabet makes lookalike garbage instead
# ("BTopoe npaBVIJlo caAOBHVIKa" for "Второе правило садовника"): digits and capitals inside its words.
_WORD = re.compile(
    r"[\W_]*((?:[a-z]+|[A-Z][a-z]*|[A-Z]+)(?:['’-](?:[a-z]+|[A-Z][a-z]*|[A-Z]+))*|"
    r"(?:[а-яё]+|[А-ЯЁ][а-яё]*|[А-ЯЁ]+)(?:-(?:[а-яё]+|[А-ЯЁ][а-яё]*|[А-ЯЁ]+))*)[\W_]*"
)


def plausible_letters(text: str) -> int:
    """Letters in words that look written, not misread (_WORD): how a reading is scored against another."""
    total = 0
    for token in text.split():
        match = _WORD.fullmatch(token)
        if match:
            total += sum(ch.isalpha() for ch in match.group(1))
    return total


CYRILLIC_LANGUAGES = ("ru", "uk", "be", "bg", "sr", "mk", "kk")


def score(text: str, language: str) -> tuple[int, int]:
    """(plausible letters, letters of the language's own alphabet): the Russian recognizer reads Latin text about as
    well as the English one, so a tie goes to the recognizer whose alphabet the text is in."""
    cyrillic = language.split("-")[0].lower() in CYRILLIC_LANGUAGES
    own = sum(ch.isalpha() and (("\u0400" <= ch <= "\u04ff") == cyrillic) for ch in text)
    return plausible_letters(text), own


class WindowsEngine:
    """Windows.Media.Ocr. With several languages, each reads the picture and the reading with the most letters in
    plausible words wins (one Windows recognizer reads one alphabet well; given another, it makes lookalike garbage
    with as many letters: plausible_letters)."""

    name, version = "windows", "1"
    DLL_PATH = config.BIN_DIR / "win_ocr.dll"

    def __init__(self, languages: tuple[str, ...] = ()) -> None:
        if not self.DLL_PATH.exists():
            raise Unavailable(
                f"the OCR helper {self.DLL_PATH.name} is not built", PROJECT_CMD, ("scripts\\build-win-ocr.cmd",)
            )
        self.dll = ctypes.CDLL(str(self.DLL_PATH))
        self.dll.wo_languages.restype = self.dll.wo_read.restype = self.dll.wo_last_hresult.restype = ctypes.c_int32
        self.dll.wo_languages.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int32)]
        self.dll.wo_read.argtypes = [
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_int32),
        ]
        installed = self.installed()
        if not installed:
            raise Unavailable(
                "Windows has no OCR language installed",
                ADMIN_POWERSHELL,
                install_commands(languages or ("ru", "en-US")),
            )
        wanted = [
            lang
            for lang in languages
            if lang.lower() in {i.lower() for i in installed}
            or lang.split("-")[0].lower() in {i.split("-")[0].lower() for i in installed}
        ]
        self.languages = tuple(wanted) or tuple(installed)
        self.missing = tuple(lang for lang in languages if lang not in wanted)

    def _call(self, fn: Callable[..., int], *args: object) -> str:
        size = ctypes.c_int32(4096)
        while True:
            out = ctypes.create_unicode_buffer(size.value)
            code = fn(*args, out, ctypes.byref(size))
            if code == WO_BUFFER_TOO_SMALL:
                continue
            if code == WO_NO_LANGUAGE:
                raise Unavailable("the OCR language asked for is not installed")
            if code != WO_OK:
                raise RuntimeError(
                    f"Windows OCR failed: code {code}, HRESULT {self.dll.wo_last_hresult() & 0xFFFFFFFF:#x}"
                )
            return out.value

    def installed(self) -> list[str]:
        return [t for t in self._call(self.dll.wo_languages).split(",") if t]

    def read(self, data: bytes) -> tuple[str, str]:
        found = [(self._call(self.dll.wo_read, data, len(data), language), language) for language in self.languages]
        return max(found, key=lambda f: score(*f))


def make_engine(name: str, settings: "Settings") -> Engine:
    """One engine by its key: "windows" (Windows' own OCR) or a vision model ("vision-4b", "vision-0.8b")."""
    if name == "windows":
        return WindowsEngine(settings.ocr.languages)
    if name.startswith("vision-"):
        from kept.steps.ocr import vision

        try:
            return vision.VisionEngine(name, vision.prompts_of(settings.ocr))
        except vision.Unavailable as e:
            raise Unavailable(str(e)) from None
    raise Unavailable(f"unknown OCR engine {name!r} (known: windows, vision-4b, vision-0.8b)")


def engine_from(settings: "Settings") -> Engine | None:
    """The first engine of the user's ordered list (`ocr.engines`) that can run here, or None (none chosen, or none
    can: logged)."""
    for name in settings.ocr.engines:
        try:
            return make_engine(name, settings)
        except (Unavailable, OSError) as e:
            log.warning("OCR engine %s cannot run here: %s", name, e)
    return None


OCR, DESCRIPTION = "ocr", "description"  # the projections' kinds: a file's text, what a picture shows (D249)


def producer(engine: str, version: str, kind: str = OCR) -> projections.Producer:
    """An engine as a producer of a file's text (or description): its strength Settings' engine order (Q293: "a"),
    read now, so the order changed reads no picture again but changes which reading counts."""
    from kept.steps.ocr import readings

    engines = readings.order()
    strength = len(engines) - readings.rank(engine, engines)
    return projections.Producer(kind, engine, strength, version, (FILE,), ENGINE_NAMES.get(engine, engine))


# Not read yet by this engine as it reads now, nor by a better one (`stronger`: placeholders filled per call)
NOT_READ = (
    "AND NOT EXISTS (SELECT 1 FROM projections p WHERE p.resource_kind = 'file' AND p.resource_key = f.sha256 AND "
    "p.kind = 'ocr' AND ((p.producer = ? AND p.version = ?) OR (p.status = 'ok' AND p.producer IN ({stronger}))))"
)
# Pictures worth reading: photos and preview pictures, not stickers, avatars or thumbnails
PICTURES = (
    "SELECT DISTINCT f.sha256 FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored' "
    "AND m.mime LIKE 'image/%' AND f.role NOT LIKE '%sticker%' AND f.role NOT LIKE '%thumbnail%' " + NOT_READ
)
# Videos and animations whose frames are read (D057): a caption often sits on them; not round videos (faces) or
# video stickers
VIDEOS = (
    "SELECT DISTINCT f.sha256, m.extension, m.storage FROM message_files f JOIN media m USING (sha256) WHERE "
    "f.status = 'stored' AND m.mime LIKE 'video/%' AND f.role NOT LIKE '%sticker%' AND f.role NOT LIKE "
    "'%video_note%' " + NOT_READ
)
READ_BY = (  # a file read by this engine as it reads now (a picture's version or a video's)
    "EXISTS (SELECT 1 FROM projections p WHERE p.resource_kind = 'file' AND p.resource_key = f.sha256 AND "
    "p.kind = 'ocr' AND p.producer = ? AND p.version IN (?, ?))"
)


class FrameGrabber:
    """Frames of a video as BMP pictures, through win_audio.dll (Windows' Media Foundation, D057)."""

    DLL_PATH = config.BIN_DIR / "win_audio.dll"

    def __init__(self) -> None:
        if not self.DLL_PATH.exists():
            raise Unavailable(
                f"the media helper {self.DLL_PATH.name} is not built", PROJECT_CMD, ("scripts\\build-win-audio.cmd",)
            )
        self.dll = ctypes.CDLL(str(self.DLL_PATH))
        if not hasattr(self.dll, "wa_frames"):
            raise Unavailable(
                f"{self.DLL_PATH.name} is older than the frame reader: build it again",
                PROJECT_CMD,
                ("scripts\\build-win-audio.cmd",),
            )
        self.dll.wa_frames.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
        self.dll.wa_frames.restype = self.dll.wa_last_hresult.restype = ctypes.c_int32

    def frames(self, video: Path, work: Path, every_seconds: float, count: int) -> list[bytes]:
        """The first frame, then one every `every_seconds` (0: the first only), at most `count`, as BMP bytes; none
        when Windows cannot decode the video (no video stream, a missing codec)."""
        folder = work / "frames"
        folder.mkdir(exist_ok=True)
        for old in folder.glob("frame_*.bmp"):
            old.unlink()
        written = self.dll.wa_frames(str(video), str(folder), int(every_seconds * 1000), max(1, count))
        if written <= 0:
            log.debug(
                "frames of %s: code %d, HRESULT %#x", video.name, written, self.dll.wa_last_hresult() & 0xFFFFFFFF
            )
            return []
        return [path.read_bytes() for path in sorted(folder.glob("frame_*.bmp"))]


def _comparable(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", text.lower()).split())


def distinct_texts(texts: list[str], alike: float = 0.8) -> list[str]:
    """The texts that say something new, in order: empty ones and near-repeats of an earlier one dropped (the same
    caption read again on the next frame, with a letter or two read differently)."""
    kept: list[str] = []
    for text in texts:
        plain = _comparable(text)
        if not plain:
            continue
        if any(difflib.SequenceMatcher(None, plain, _comparable(k)).ratio() >= alike for k in kept):
            continue
        kept.append(text.strip())
    return kept


def _frames() -> FrameGrabber | None:
    try:
        return FrameGrabber()
    except (Unavailable, OSError) as e:
        log.warning("OCR of video frames off: %s", e)
        return None


def _keep(
    db: sqlite3.Connection, engine: Engine, sha256: str, text: str, language: str, version: str | None = None
) -> None:
    """A reading kept as the file's `ocr` projection by this engine: its text ("" when it found none, still a reading:
    D090), the text with the language it was read as among the texts (a resource of its own, D236)."""
    if text.strip():
        projections.remember_text(db, text, language)
    projections.keep(db, producer(engine.name, version or engine.version), FILE, sha256, OK, text)
    others = db.execute(
        "SELECT 1 FROM projections WHERE resource_kind = 'file' AND resource_key = ? AND kind = 'ocr' AND producer != ? "
        "LIMIT 1",
        (sha256, engine.name),
    ).fetchone()
    if text.strip() or others:  # an empty reading may now be the best one (D090): the search drops the other's text
        for chat, message in db.execute(
            "SELECT DISTINCT chat_id, message_id FROM message_files WHERE sha256 = ?", (sha256,)
        ).fetchall():
            versions.reindex(db, chat, message)
    db.commit()


def video_version(engine: Engine, every_seconds: float, count: int) -> str:
    """The version kept with a video's text: the engine's and how its frames were picked, so a change of either
    reads the videos again."""
    return f"{engine.version}:{every_seconds:g}s:{count}"


class OcrStep:
    """Text in pictures and in the frames of videos (D044, D057), as a runner step (D061): CPU, after downloads."""

    name, unit, uses, batch = "ocr", "pictures", ("cpu",), 4
    power = "high"  # a vision model on the graphics card, or every core (D132)
    rank = 1  # after the search index and transcripts (D176: "the search index matters more")
    accepts, produces = ("file:image", "file:video"), ("text:ocr",)
    seconds_each = 4.0  # a picture by the 4B vision model on a 4 GB card, until this run measures its own pace
    phase = "reading text in pictures"
    doctor = "pictures and videos whose text was never read"  # the Doctor's line for what is pending (D138)

    def __init__(
        self,
        engine: Engine,
        chat_id: int | None = None,
        frames: FrameGrabber | None = None,
        every_seconds: float = 0,
        frame_count: int = 1,
    ) -> None:
        self.engine, self.chat_id, self.frames = engine, chat_id, frames
        self.every_seconds, self.frame_count = every_seconds, frame_count
        self.uses = ("gpu",) if getattr(engine, "uses_gpu", False) else ("cpu",)
        self.video_version = video_version(engine, every_seconds, frame_count)
        self._looked_for_frames = frames is not None

    @property
    def scope(self) -> str:
        return "this chat" if self.chat_id is not None else "the archive"

    def message_share(self, db: sqlite3.Connection) -> float | None:
        """Of the messages with pictures or videos, those whose every one is read as it reads now (Q118)."""
        from kept.steps.pipeline import message_share

        return message_share(
            db,
            "(m.mime LIKE 'image/%' OR m.mime LIKE 'video/%') AND f.role NOT LIKE '%sticker%' "
            "AND f.role NOT LIKE '%thumbnail%'",
            READ_BY,
            (self.engine.name, self.engine.version, self.video_version),
            self.chat_id,
        )

    def done_count(self, db: sqlite3.Connection) -> int:
        """Pictures and videos already read by this engine as it reads now: the bar counts them too."""
        chat = " AND f.chat_id = ?" if self.chat_id is not None else ""
        return db.execute(
            "SELECT count(DISTINCT f.sha256) FROM message_files f WHERE f.status = 'stored' AND " + READ_BY + chat,
            (
                self.engine.name,
                self.engine.version,
                self.video_version,
                *([self.chat_id] if self.chat_id is not None else []),
            ),
        ).fetchone()[0]

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int | None]:
        """Each picture's or video's chat, for the main page's order (D135)."""
        from kept.steps.pipeline import file_chats

        files = file_chats(db)
        return lambda work: files.get(work.key)

    def pending(self, db: sqlite3.Connection) -> "list[Work]":
        from kept.steps.ocr import readings
        from kept.steps.pipeline import Work
        from kept.store.chat_settings import off_sql

        where = off_sql("ocr") + (" AND f.chat_id = ?" if self.chat_id is not None else "")  # D080
        chat = [self.chat_id] if self.chat_id is not None else []
        better = readings.stronger(self.engine.name)  # Q293: a picture a better engine read is left alone
        marks = ", ".join("?" * len(better))
        pictures, videos_sql = PICTURES.format(stronger=marks), VIDEOS.format(stronger=marks)
        work = [
            Work(sha)
            for (sha,) in db.execute(pictures + where, (self.engine.name, self.engine.version, *better, *chat))
        ]
        if self.frame_count > 0:
            videos = db.execute(videos_sql + where, (self.engine.name, self.video_version, *better, *chat)).fetchall()
            if videos and not self._looked_for_frames:
                self.frames, self._looked_for_frames = _frames(), True
            if self.frames is not None:
                work += [Work(sha, (extension, storage)) for sha, extension, storage in videos]
        return work

    def process(self, db: sqlite3.Connection, batch: "list[Work]") -> "list[Done]":
        import tempfile

        from kept.steps.pipeline import Done

        found: list[Done] = []
        with tempfile.TemporaryDirectory(dir=config.temp_dir(), prefix=".ocr-") as work:
            for item in batch:
                started = time.monotonic()
                try:
                    if item.payload is None:
                        data = media.bytes_of(db, item.key)
                        if data is None:
                            found.append(Done(item.key, error="missing from the media store"))
                            continue
                        description = ""
                        read_full = getattr(self.engine, "read_full", None)
                        if read_full is not None:  # a vision model: a description too
                            text, language, description, cut = read_full(data)
                            if cut:
                                log.info("OCR of picture %s: %s", item.key[:12], CUT_WORDS.get(cut, cut))
                        else:
                            text, language = self.engine.read(data)
                        log.debug(
                            "OCR of picture %s (%s): %s letters, read as %s, in %.0f ms",
                            item.key[:12],
                            units.size(len(data)),
                            f"{sum(ch.isalpha() for ch in text):,}",
                            language or "-",
                            (time.monotonic() - started) * 1000,
                        )
                        found.append(Done(item.key, (text, language, self.engine.version, description)))
                        continue
                    extension, storage = item.payload
                    path = media.path_on_disk(db, item.key, extension, storage, Path(work))
                    if path is None:
                        found.append(Done(item.key, error="missing from the media store"))
                        continue
                    if self.frames is None:  # never: videos are pending only with a frame grabber
                        raise RuntimeError("no frame grabber for this video")
                    # a video Windows cannot decode gives no frames: kept as read, with no text, not retried
                    shots = self.frames.frames(path, Path(work), self.every_seconds, self.frame_count)
                    readings = [self.engine.read(shot) for shot in shots]
                    kept = distinct_texts([text for text, _ in readings])
                    language = next((lang for text, lang in readings if text.strip()), "")
                    log.debug(
                        "OCR of %s of video %s: %s distinct, read as %s, in %.0f ms",
                        units.count(len(shots), "frame"),
                        item.key[:12],
                        units.count(len(kept), "text"),
                        language or "-",
                        (time.monotonic() - started) * 1000,
                    )
                    found.append(Done(item.key, ("\n\n".join(kept), language, self.video_version, "")))
                    if storage != "file" and path.exists():
                        path.unlink()  # an inline video written out for its frames
                except (RuntimeError, OSError) as e:  # not a picture Windows can decode, say: tried next run
                    found.append(Done(item.key, error=str(e)))
        return found

    def keep(self, db: sqlite3.Connection, done: "list[Done]") -> None:
        for item in done:
            text, language, version, description = item.result
            if description:
                described = producer(self.engine.name, version, DESCRIPTION)
                projections.keep(db, described, FILE, item.key, OK, description)
            _keep(db, self.engine, item.key, text, language, version)

    def close(self) -> None:
        """The engine's server (a vision model) stops with the step."""
        close = getattr(self.engine, "close", None)
        if close is not None:
            close()


def read_pending(
    db: sqlite3.Connection,
    engine: Engine,
    chat_id: int | None = None,
    label: str = "",
    frames: FrameGrabber | None = None,
    every_seconds: float = 0,
    frame_count: int = 1,
) -> int:
    """Read every stored picture, and the frames of every stored video (the first, then one every `every_seconds`,
    at most `frame_count`; 0 frames: no videos), of one chat or all, this engine has not read yet; returns how many.
    The OCR step alone on the runner; `db` names the archive (each step opens its own connection)."""
    from kept.steps import pipeline
    from kept.store import archive

    step = OcrStep(engine, chat_id, frames, every_seconds, frame_count)
    return pipeline.Runner(archive.connect, label=label, chat_id=chat_id).run([step]).kept.get(step.name, 0)


# What the page calls each engine: "Text in the picture · Windows OCR"
ENGINE_NAMES = {"windows": "Windows OCR", "vision-4b": "Qwen 4B", "vision-0.8b": "Qwen 0.8B"}


# A file's best reading for the chat page: (where, text, the engine's short name, the other engines' [(name, text)])
FileText = tuple[str, str, str, list[tuple[str, str]]]


def texts_by_file(db: sqlite3.Connection, chat_id: int, message_ids: list[int]) -> dict[int, dict[str, FileText]]:
    """message id -> {file's sha256: (where, text, the engine's short name, the other engines' readings)}: each file's
    best reading, for the chat page to draw under the file itself, in whichever tab shows it (D094)."""
    from kept.steps.ocr import readings

    if not message_ids:
        return {}
    engines = readings.order()
    marks = ",".join("?" * len(message_ids))
    by_file: dict[tuple[int, str], list[tuple[str, str, str]]] = {}
    for message_id, sha, mime, text, engine in db.execute(
        f"SELECT DISTINCT f.message_id, f.sha256, m.mime, p.value, p.producer FROM message_files f JOIN projections p "
        f"ON p.resource_kind = 'file' AND p.resource_key = f.sha256 AND p.kind = 'ocr' AND p.status = 'ok' "
        f"JOIN media m USING (sha256) WHERE f.chat_id = ? AND f.message_id IN ({marks}) AND f.status = 'stored'",
        (chat_id, *message_ids),
    ):
        by_file.setdefault((message_id, sha), []).append(
            ("video" if mime.startswith("video/") else "picture", (text or "").strip(), engine)
        )
    found: dict[int, dict[str, FileText]] = {}
    for (message_id, sha), read in by_file.items():
        read.sort(key=lambda r: (readings.rank(r[2], engines), r[2]))
        (where, text, engine), others = read[0], [(ENGINE_NAMES.get(e, e), t) for _, t, e in read[1:] if t]
        if text or others:
            found.setdefault(message_id, {})[sha] = (where, text, ENGINE_NAMES.get(engine, engine), others)
    return found


def texts_of(
    db: sqlite3.Connection, chat_id: int, message_ids: list[int], with_engine: bool = False
) -> dict[int, list[tuple]]:
    """message id -> (where, text) for the texts read in its pictures ("picture") and the frames of its videos
    ("video"), each file once: its best reading (D090, readings.py), when it has text. with_engine: (where, text,
    the engine's short name, the other engines' readings [(short name, text)]); the best reading may then be empty
    ("" text) when an other engine found text, so the page can show what it holds back."""
    found: dict[int, list[tuple]] = {}
    for message_id, files in texts_by_file(db, chat_id, message_ids).items():
        for where, text, engine, others in files.values():
            if with_engine:
                found.setdefault(message_id, []).append((where, text, engine, others))
            elif text:
                found.setdefault(message_id, []).append((where, text))
    return found


# ---------------------------------------------------------------- the module (D101)

from dataclasses import dataclass  # noqa: E402
from typing import Any  # noqa: E402

from kept.steps.ocr.vision import VISION_DESCRIPTION_PROMPT, VISION_TEXT_PROMPT  # noqa: E402


@dataclass(frozen=True)
class OcrSettings:
    """Text in pictures (ocr.py)."""

    # in order, the first that can run reads: windows, vision-4b, vision-0.8b. The 4B model by default (D087): it reads
    # the text and describes the picture; Windows OCR reads while the model is not downloaded
    engines: tuple[str, ...] = ("vision-4b", "windows")
    languages: tuple[str, ...] = ("ru", "en-US")  # each reads the picture; the most letters in plausible words wins
    video_every_seconds: float = 0.0  # videos: the first frame, then one every N seconds (0: the first only)
    video_frames: int = 1  # videos: at most this many frames read (0: videos not read)
    windows_at_once: int = 2  # pictures Windows OCR reads at once (its limit `cpu`, D118)
    vision_text_prompt: str = VISION_TEXT_PROMPT  # what a vision model is asked, for the text
    vision_description_prompt: str = VISION_DESCRIPTION_PROMPT  # and for the description (vision.py)


def _ocr_engines(values: dict[str, Any]) -> tuple[str, ...]:
    """The OCR engines in order (the first that can run here reads)."""
    return tuple(str(e).lower() for e in values.get("engines", OcrSettings.engines))


def parse_settings(values: dict[str, Any]) -> OcrSettings:
    """[ocr] of the layered settings (a missing value: its default)."""
    data = {"ocr": values}
    return OcrSettings(
        engines=_ocr_engines(data.get("ocr", {})),
        languages=tuple(str(lang) for lang in data.get("ocr", {}).get("languages", OcrSettings.languages)),
        video_every_seconds=max(
            0.0, float(data.get("ocr", {}).get("video_every_seconds", OcrSettings.video_every_seconds))
        ),
        video_frames=max(0, int(data.get("ocr", {}).get("video_frames", OcrSettings.video_frames))),
        windows_at_once=max(1, int(data.get("ocr", {}).get("windows_at_once", OcrSettings.windows_at_once))),
        vision_text_prompt=str(data.get("ocr", {}).get("vision_text_prompt", "")).strip() or VISION_TEXT_PROMPT,
        vision_description_prompt=str(data.get("ocr", {}).get("vision_description_prompt", "")).strip()
        or VISION_DESCRIPTION_PROMPT,
    )


def _steps(settings: "Settings", chat_id: int | None = None, label: str = "") -> list[OcrStep]:
    engine = engine_from(settings)
    return (
        [
            OcrStep(
                engine, chat_id, every_seconds=settings.ocr.video_every_seconds, frame_count=settings.ocr.video_frames
            )
        ]
        if engine
        else []
    )


def health(current: "Settings") -> list[dict[str, Any]]:
    """This PC, for text in pictures: Windows OCR and its languages (the vision models: Data and models)."""
    try:
        engine = WindowsEngine(current.ocr.languages)
        item: dict[str, Any] = {"what": "Windows OCR", "state": "ok", "detail": "reads " + ", ".join(engine.languages)}
        if engine.missing:
            item.update(
                state="warn",
                detail=item["detail"] + "; not installed: " + ", ".join(engine.missing),
                where=ADMIN_POWERSHELL,
                commands=list(install_commands(engine.missing)),
            )
        return [item]
    except Unavailable as e:
        return [
            {
                "what": "Windows OCR",
                "state": "warn",
                "detail": e.problem,
                "where": e.where,
                "commands": list(e.commands),
            }
        ]
    except OSError as e:
        return [{"what": "Windows OCR", "state": "warn", "detail": f"cannot load the helper: {e}"}]


from typing import Any as _Any  # noqa: E402

from kept.steps.modules import Limit, Module  # noqa: E402

SAMPLE_PICTURES = 3


def _ocr_engine(key: str) -> Callable[["Settings", bool], dict[str, _Any]]:
    """The check of an OCR engine: can it run here; live (Test), it reads SAMPLE_PICTURES of the archive's pictures
    and returns them with what it read, so engines are compared on the user's own pictures, on the page."""

    def check(settings: "Settings", live: bool) -> dict[str, _Any]:
        import random
        import time

        from kept.store import archive

        try:
            engine = make_engine(key, settings)
        except (Unavailable, OSError) as e:
            return {"state": "warn", "detail": str(e)}
        if not live:
            close = getattr(engine, "close", None)
            if close:
                close()
            return {"state": "ok", "detail": "can run here; Test reads three of your pictures with it"}
        db = archive.connect_readonly()
        try:
            shas = [
                r[0]
                for r in db.execute(
                    "SELECT DISTINCT m.sha256 FROM media m JOIN message_files f USING (sha256) WHERE m.mime LIKE 'image/%' "
                    "AND m.size > 20000 AND f.status = 'stored' AND f.role NOT LIKE '%sticker%' "
                    "AND f.role NOT LIKE '%thumbnail%'"
                ).fetchall()
            ]
            picked = random.sample(shas, min(SAMPLE_PICTURES, len(shas)))
            samples: list[dict[str, _Any]] = []
            started = time.monotonic()
            read_full = getattr(engine, "read_full", None)
            for sha in picked:
                data = media.bytes_of(db, sha)
                if data is None:
                    continue
                began = time.monotonic()
                if read_full is not None:
                    text, _, description, cut = read_full(data)
                else:
                    (text, _), description, cut = engine.read(data), "", ""
                samples.append(
                    {
                        "url": f"/media/{sha}",
                        "text": text,
                        "description": description,
                        "cut": cut,
                        "seconds": round(time.monotonic() - began, 1),
                    }
                )
        except (RuntimeError, OSError, ValueError) as e:
            return {"state": "warn", "detail": f"the test failed: {e}"}
        finally:
            db.close()
            close = getattr(engine, "close", None)
            if close:
                close()
        took = time.monotonic() - started
        return {
            "state": "ok",
            "detail": f"read {len(samples)} of your pictures in {took:.0f} s (the model's start included)",
            "samples": samples,
        }

    return check


ENGINES = (  # the engines of ocr.engines (D068): each with its check and Test, and what it holds while it reads
    Module("ocr.engines", "vision-4b", "Qwen3.5-4B", _ocr_engine("vision-4b"), {"gpu": Limit(1)}),
    Module("ocr.engines", "vision-0.8b", "Qwen3.5-0.8B", _ocr_engine("vision-0.8b"), {"gpu": Limit(1)}),
    Module(
        "ocr.engines",
        "windows",
        "Windows OCR",
        _ocr_engine("windows"),
        {"cpu": Limit(2, setting="ocr.windows_at_once")},
    ),
)


def documents(db: sqlite3.Connection, sha256: str | None = None) -> list[tuple[str, str, str]]:
    """Its texts for the search index (a service, D101): each file's best reading (D090) and each picture's
    description (Q72: search by meaning finds pictures by what they show); one file's alone with `sha256` (the
    passage a search by meaning matched, D184)."""
    from kept.steps.ocr import readings

    one, args = (" AND p.resource_key = ?", [sha256]) if sha256 else ("", [])
    found = [
        ("picture_text", sha, text)
        for sha, text in db.execute(
            "SELECT p.resource_key, p.value FROM projections p WHERE p.resource_kind = 'file' AND p.kind = 'ocr' AND "
            "p.status = 'ok' AND trim(p.value) != '' AND " + readings.best_sql("p") + one,
            args,
        )
    ]
    found += [
        ("picture_description", sha, text)
        for sha, text in db.execute(
            "SELECT p.resource_key, group_concat(p.value, char(10)) FROM projections p WHERE p.resource_kind = 'file' "
            "AND p.kind = 'description' AND p.status = 'ok' AND trim(p.value) != ''" + one + " GROUP BY p.resource_key",
            args,
        )
    ]
    return found


def texts_of_message(db: sqlite3.Connection, chat_id: int, message_id: int) -> list[str]:
    """What it read in a message's stored files (a service): each file's best reading, once."""
    from kept.steps.ocr import readings

    return [
        r[0]
        for r in db.execute(
            "SELECT DISTINCT p.value FROM message_files f JOIN projections p ON p.resource_kind = 'file' AND "
            "p.resource_key = f.sha256 AND p.kind = 'ocr' AND p.status = 'ok' WHERE f.chat_id = ? AND f.message_id = ? "
            "AND f.status = 'stored' AND trim(p.value) != '' AND " + readings.best_sql("p"),
            (chat_id, message_id),
        )
    ]


from kept.core import components, registry  # noqa: E402

# What it needs to run (D239): told once, read by its circle and the Doctor
CONDITIONS = (
    components.Condition(
        "ocr.chat", components.CHAT,
        lambda settings, chosen: "off in this chat's settings" if chosen is not None and not chosen.get("ocr", True) else "",
    ),
    components.Condition(
        "ocr.enabled", components.SETTING, lambda settings, chosen: "" if settings.ocr.engines else "off in Settings"
    ),
    components.Condition(
        "ocr.engine", components.HERE,
        lambda settings, chosen: "" if components.quietly(log, lambda: engine_from(settings)) is not None
        else "no OCR engine can run on this PC (Settings, Text in pictures)",
    ),
)  # fmt: skip
COMPONENT = components.Component(
    "ocr", "Text in pictures", conditions=tuple(c.id for c in CONDITIONS), step=OcrStep.name, what=OcrStep.doctor,
    unit="picture",
)  # fmt: skip


def read_command(argv: list[str]) -> int:
    """`kept ocr read [--chat ID ...]`: the text in pictures not read yet, by the first engine that runs here."""
    from kept.core import settings
    from kept.core import shapes as options
    from kept.store import archive

    rules = settings.load()
    engine = engine_from(rules)
    if engine is None:
        print(f"OCR is off: none of {', '.join(rules.ocr.engines) or 'no engine'} can run here (see logs/kept.log).")
        return 1
    db = archive.connect()
    try:
        chats = [int(c) for c in options.options(argv, "--chat") if c.lstrip("-").isdigit()] or [None]
        for chat_id in chats:
            done = read_pending(
                db,
                engine,
                chat_id,
                str(chat_id) if chat_id else "all chats",
                every_seconds=rules.ocr.video_every_seconds,
                frame_count=rules.ocr.video_frames,
            )
            print(
                f"{chat_id or 'All chats'}: {done} pictures read ({engine.name}, "
                f"{', '.join(getattr(engine, 'languages', ())) or engine.version})."
            )
    finally:
        db.close()
    return 0


def _command_tree() -> dict[str, Any]:
    """Its command group, named after the module (`kept ocr`, Q165), and its job."""
    from kept.core.shapes import Action

    return {
        "ocr": (
            "text in pictures and video frames: read what is not read yet",
            {
                "read": Action(
                    "[--chat ID ...]", "read the text in pictures and videos not read yet ([ocr] engines)", read_command
                )
            },
        )
    }


def _jobs() -> "tuple[Job, ...]":
    from kept.core.shapes import CHATS, Job

    return (
        Job("ocr", "Read text in pictures", "Only the OCR step. No Telegram.", ("ocr", "read"), (CHATS,), power="high"),
    )


# Its settings, as the settings page and `kept settings` show them (D101: published by the module)
SECTION = ("📝", "Text in pictures", "Reading the text in stored pictures, so it can be searched.", False)
DECLARES = {
    "ocr.engines": dict(
        label="Engines, in order",
        kind="order",
        options={
            "vision-4b": (
                "Qwen3.5-4B (vision model)",
                "reads text and describes the picture; better, about 5 s a picture on a 4 GB GPU",
            ),
            "vision-0.8b": ("Qwen3.5-0.8B (vision model)", "the same, faster (about 1 s), less careful"),
            "windows": (
                "Windows OCR",
                "Windows' own, instant, weaker on screenshots and memes; reads only the installed languages",
            ),
        },
        help="The first one switched on that can run here reads the pictures; Test reads three of your pictures "
        "with it, here. A change reads the pictures again with the new engine (each engine's results are kept).",
        applies="sync",
    ),
    "ocr.languages": dict(
        label="Languages",
        kind="list",
        placeholder="ru, en-US",
        help="Each reads the picture; the reading with the most letters in plausible words wins.",
        applies="sync",
    ),
    "ocr.vision_text_prompt": dict(
        label="Vision models: the question for the text",
        kind="prompt",
        rows=4,
        help='What Qwen3.5 is asked about each picture\'s text; its answer is forced into {"text": ...}. A change '
        "reads the pictures again with the new wording; save, then Test an engine above to see it.",
        applies="sync",
    ),
    "ocr.vision_description_prompt": dict(
        label="Vision models: the question for the description",
        kind="prompt",
        rows=2,
        help='Asked separately, so a loop in one answer never costs the other; forced into {"description": ...}.',
        applies="sync",
    ),
    "ocr.video_frames": dict(
        label="Video frames read",
        kind="int",
        min=0,
        max=60,
        unit="frames",
        help="A caption often sits on a video: its first frame is read, then one every so often (below), up to this "
        "many; only texts that differ are kept. 0: videos are not read.",
        applies="sync",
    ),
    "ocr.windows_at_once": dict(
        label="Windows OCR: pictures at once",
        kind="int",
        min=1,
        max=16,
        unit="pictures",
        advanced=True,
        help="Windows OCR runs on the processor: more at once reads faster and leaves less for the rest.",
        applies="sync",
    ),
    "ocr.video_every_seconds": dict(
        label="A frame every",
        kind="int",
        min=0,
        max=600,
        unit="seconds",
        help="0: only the first frame. A change reads the videos again.",
        applies="sync",
    ),
}


def _vision_needed(key: str) -> Callable[["Settings"], str]:
    def needed(settings: "Settings") -> str:
        return f"{key} is among the OCR engines" if key in settings.ocr.engines else ""

    return needed


def _downloads() -> "tuple[Model, ...]":
    from kept.steps.models import HF, File, Model

    hub = f"{HF}/unsloth"
    return (
        Model(
            "vision-4b",
            "Qwen3.5 4B (Q4_K_M) and its projector",
            "text and descriptions of pictures (better)",
            (
                File(
                    "Qwen3.5-4B-Q4_K_M.gguf",
                    f"{hub}/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf",
                    2740937888,
                    "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4",
                ),
                File(
                    "Qwen3.5-4B-mmproj-F16.gguf",
                    f"{hub}/Qwen3.5-4B-GGUF/resolve/main/mmproj-F16.gguf",
                    672423616,
                    "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864",
                ),
            ),
            needed=_vision_needed("vision-4b"),
        ),
        Model(
            "vision-0.8b",
            "Qwen3.5 0.8B (Q8_0) and its projector",
            "text and descriptions of pictures (faster)",
            (
                File(
                    "Qwen3.5-0.8B-Q8_0.gguf",
                    f"{hub}/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q8_0.gguf",
                    811843840,
                    "0ad885ffd4bb022fc4f0d33a3308fa108ef8613159d3b3a67e23abca056b7a6c",
                ),
                File(
                    "Qwen3.5-0.8B-mmproj-F16.gguf",
                    f"{hub}/Qwen3.5-0.8B-GGUF/resolve/main/mmproj-F16.gguf",
                    204987232,
                    "56e4c6cfe73b0c82e3e82bc518d7591997e61d81f723fc41a586f4fa69ea2453",
                ),
            ),
            needed=_vision_needed("vision-0.8b"),
        ),
    )


def _chat_off(settings: "Settings", on: bool) -> "Settings":
    """A chat with text in pictures off: no engine reads its pictures (D080, D211)."""
    import dataclasses

    return settings if on else settings.with_section("ocr", dataclasses.replace(settings.ocr, engines=()))


CHAT_SETTINGS = {
    "ocr": dict(
        label="Text in pictures",
        kind="bool",
        default=True,
        short="Text in pictures",
        help="Read the text in this chat's pictures and video frames.",
        applies=_chat_off,
    )
}

registry.register(
    registry.Plugin(
        "ocr",
        "Text in pictures",
        resources="web",
        contributes={
            "kept.card-parts": ("card-parts.js",),
            "kept.stages": (  # short, so the name never wraps under the circle
                registry.Stage(
                    "reading text in pictures",
                    "🔤",
                    "OCR",
                    50,
                    "text in pictures",
                    needs_files=True,
                    off=components.off("ocr"),
                    held=components.held("ocr"),
                ),
            ),
            "kept.levels": (
                {  # Light: Windows' own reader; the others the 4B picture model first, the default (D087, D215)
                    "light": {"settings": {"ocr.engines": ["windows"]}},
                    "recommended": {"settings": {"ocr.engines": ["vision-4b", "windows"]}, "models": ["vision-4b"]},
                    "best": {"settings": {"ocr.engines": ["vision-4b", "windows"]}, "models": ["vision-4b"]},
                },
            ),
            "kept.guide-checks": ({"Windows OCR": ("Reading text in pictures (Windows)", False)},),
            "kept.text-words": ("text in its pictures",),
            "kept.chat-settings": (CHAT_SETTINGS,),
            "kept.commands": (_command_tree(),),
            "kept.settings": (
                registry.SettingsSection(
                    key="ocr", section=SECTION, declares=DECLARES, defaults=OcrSettings, parse=parse_settings
                ),
            ),
            "kept.health": (health,),
            "kept.dataflow": (
                registry.Dataflow(
                    accepts=OcrStep.accepts,
                    produces=OcrStep.produces,
                    publishes=("text-in-file", "card-part:file-text"),
                    consumes=("gpu",),
                ),
            ),
            "kept.engines": ENGINES,
            "kept.jobs": _jobs(),
            "kept.models": _downloads(),
            "kept.components": (COMPONENT,),
            "kept.steps": (_steps,),
        },
        services={
            components.SERVICE: tuple(components.condition(c) for c in CONDITIONS),
            "documents": registry.Service(documents),
            "texts-of-message": registry.Service(texts_of_message),
            "texts-by-file": registry.Service(texts_by_file),
            "texts-in-files": registry.Service(texts_of),
        },
    )
)
