"""YouTube videos the archive links to, downloaded with yt-dlp (D202, Q199-Q201): the ones Telegram gave no file for.

One background step (network work: low power, D132), paced by the module's limit on `net:youtube.com`. It goes
through the messages linking to YouTube in the chats whose switch is on (the chat setting `youtube`: "with ★" by
default, so the ★ chats), and fetches each video once, however many messages link it, at the quality cap (720p by
default) as one MP4: yt-dlp picks the streams, FFmpeg joins them, Deno runs yt-dlp-ejs's answer to YouTube's
JavaScript challenge. The video is kept as a file of every message linking it (`youtube:<id>`, role
`youtube.video`), so the card shows it and the picture reader, Whisper and the search take it like any video.

Every answer is a link capture (kind `youtube`): `ok` with what yt-dlp said of the video (title, channel, length,
size); `unavailable` (private, removed, members only, the channel gone): never asked again; `error`: asked again a
day later. Five errors in a row, or YouTube asking to sign in to prove this is not a bot, end the step for the run.
"""

import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kept.core import config

if TYPE_CHECKING:
    from kept.extensions.youtube.module import YouTubeSettings
    from kept.steps.pipeline import Done, Work

log = logging.getLogger("kept.youtube")

CAPTURE = "youtube"
FILE_KEY = "youtube:"  # message_files.unique_id: the prefix, then the video's id
ROLE = "youtube.video"
RETRY_AFTER = "-1 day"
IN_A_ROW = 5  # errors in a row that end the step's run
RUN_SECONDS = 3 * 3600  # one video's download at most (a long one at 720p takes minutes, not hours)
WATCH = "https://www.youtube.com/watch?v={id}"

# a video's id in a link: watch?v=, youtu.be/, shorts/, live/, embed/ (11 characters)
ID = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:[^\s\"'<>]*?&)?v=|shorts/|live/|embed/|v/)|youtu\.be/|youtube-nocookie\.com/embed/)"
    r"([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])"
)
# what yt-dlp says of a video that will never be had: never asked again
GONE = (
    "private video",
    "video unavailable",
    "has been removed",
    "account associated with this video has been terminated",
    "members-only",
    "join this channel",
    "this video is no longer available",
    "copyright claim",
)
# YouTube refusing this PC for now: the step stops for the run, tried again on a later one
REFUSED = ("not a bot", "http error 429", "too many requests")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def video_ids(raw: str) -> list[str]:
    """The YouTube videos a message's stored JSON links to, in order, once each."""
    return list(dict.fromkeys(m.group(1) for m in ID.finditer(raw)))


@dataclass(frozen=True)
class Tools:
    """The downloaded programs (the module's Model): yt-dlp, Deno and FFmpeg."""

    ytdlp: Path
    deno: Path
    ffmpeg: Path


# ---- which chats: each chat's switch, "with ★" by default


def chats_on(db: sqlite3.Connection) -> set[int]:
    """The chats whose videos are fetched: switched on, or "with ★" (the default) and ★."""
    from kept.store import chat_settings

    chosen = dict(db.execute("SELECT chat_id, value FROM chat_settings WHERE name = 'youtube'").fetchall())
    starred = set(chat_settings.home_lists(db)[0])
    linking = {
        r[0] for r in db.execute("SELECT DISTINCT chat_id FROM message_facts WHERE instr(sites, ',youtube,') > 0")
    }

    def on(chat: int) -> bool:
        choice = chosen.get(chat, "star")
        return choice == "on" or (choice == "star" and chat in starred)

    return {c for c in linking if on(c)}


# ---- what is left to fetch


def wanted(db: sqlite3.Connection, chat_id: int | None = None) -> dict[str, list[tuple[int, int, str]]]:
    """Video id -> the messages linking it, (chat, message, the link as written), in the chats switched on: those
    whose message has no video Telegram gave (its link preview's), and that were not asked already (an answer, or an
    error less than a day old)."""
    chats = chats_on(db)
    if chat_id is not None:
        chats &= {chat_id}
    if not chats:
        return {}
    given = {
        (r[0], r[1])
        for r in db.execute(
            "SELECT DISTINCT f.chat_id, f.message_id FROM message_files f JOIN message_facts x USING (chat_id, "
            "message_id) WHERE instr(x.sites, ',youtube,') > 0 AND f.role LIKE 'link_preview%video%' "
            "AND f.status IN ('stored', 'pending')"
        )
    }
    asked = {
        r[0]
        for r in db.execute(
            "SELECT DISTINCT url FROM link_captures WHERE kind = ? AND (status IN ('ok', 'unavailable') OR "
            f"julianday(captured_at) > julianday('now', '{RETRY_AFTER}'))",
            (CAPTURE,),
        )
    }
    found: dict[str, list[tuple[int, int, str]]] = {}
    marks = ",".join("?" * len(chats))
    for chat, message, raw in db.execute(
        "SELECT x.chat_id, x.message_id, l.raw FROM message_facts x JOIN latest_versions l USING (chat_id, message_id) "
        f"WHERE instr(x.sites, ',youtube,') > 0 AND x.chat_id IN ({marks}) ORDER BY x.chat_id, x.message_id",
        tuple(chats),
    ):
        if (chat, message) in given:
            continue
        for match in ID.finditer(raw):
            video = match.group(1)
            if WATCH.format(id=video) in asked:
                continue
            where = found.setdefault(video, [])
            if (chat, message) not in [(c, m) for c, m, _ in where]:
                where.append((chat, message, _link_at(raw, match.start(), match.end())))
    return found


def _link_at(raw: str, start: int, end: int) -> str:
    """The link as written around a match in the stored JSON (its source_url)."""
    begin = max(raw.rfind('"', 0, start), raw.rfind(" ", 0, start), raw.rfind("\\n", 0, start)) + 1
    stop = min([i for i in (raw.find('"', end), raw.find(" ", end), raw.find("\\n", end)) if i != -1] or [len(raw)])
    link = raw[begin:stop]
    return link if link.startswith(("http://", "https://")) else "https://" + link


# ---- fetching one video


def command(
    tools: Tools, video: str, folder: Path, rules: "YouTubeSettings", cookies: Path | None, proxy: str | None = None
) -> list[str]:
    """yt-dlp's words for one video: at most `max_height` (H.264 and AAC first, which every browser plays), joined
    into one MP4 by FFmpeg, its facts printed as JSON once it is in place; no config file of the PC's, no playlist.
    `proxy`, as kept's own web requests go (Settings, Network): None for Windows' and the environment's (yt-dlp
    looks them up itself), "" for none, else the proxy's address."""
    height = rules.max_height
    words = [
        str(tools.ytdlp),
        "--ignore-config",
        "--encoding",
        "utf-8",  # its own output; it follows the Windows locale otherwise, whatever Python is told
        "--no-playlist",
        "--no-progress",
        "--no-mtime",
        "--socket-timeout",
        "60",
        "--retries",
        "3",
        "-f",
        f"bv*[height<={height}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={height}]+ba/b[height<={height}]/b",
        "--merge-output-format",
        "mp4",
        "--ffmpeg-location",
        str(tools.ffmpeg),
        "--js-runtimes",
        f"deno:{tools.deno}",
        "-o",
        str(folder / "video.%(ext)s"),
        "--print",
        "after_move:%(.{id,title,channel,uploader,duration,width,height,upload_date,ext,filepath})j",
    ]
    if proxy is not None:
        words += ["--proxy", proxy]
    if rules.cookies == "firefox":
        words += ["--cookies-from-browser", "firefox"]
    elif cookies is not None:
        words += ["--cookies", str(cookies)]
    return [*words, "--", WATCH.format(id=video)]


Runner = Callable[[list[str], float], tuple[int, str, str]]  # (words, timeout) -> (exit code, stdout, stderr)


def _run(words: list[str], timeout: float) -> tuple[int, str, str]:
    """yt-dlp's exe (a bundled Python) writes in the Windows code page unless told otherwise: its curly apostrophe
    came back as a replacement character, and a Russian title would have been lost. UTF-8 asked for, as it is
    read (2026-12-23)."""
    done = subprocess.run(
        words,
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    return done.returncode, done.stdout, done.stderr


def fetch(
    tools: Tools, video: str, rules: "YouTubeSettings", run: Runner = _run, proxy: str | None = None
) -> tuple[str, str, dict[str, Any] | None, Path | None]:
    """(status, detail, facts, the file) of one video: "ok" with its facts and the MP4 in a folder of its own (the
    caller moves it into the media store and removes the folder), "unavailable" or "error" with yt-dlp's reason."""
    folder = Path(tempfile.mkdtemp(dir=config.temp_dir(), prefix=".youtube-"))
    cookies = None
    if rules.cookies == "file" and rules.cookies_file:
        # a copy: yt-dlp writes its cookie jar back into the file it is given
        cookies = folder / "cookies.txt"
        try:
            shutil.copyfile(rules.cookies_file, cookies)
        except OSError as e:
            shutil.rmtree(folder, ignore_errors=True)
            return "error", f"the cookies file cannot be read: {e}", None, None
    try:
        code, out, err = run(command(tools, video, folder, rules, cookies, proxy), RUN_SECONDS)
    except subprocess.TimeoutExpired:
        shutil.rmtree(folder, ignore_errors=True)
        return "error", f"yt-dlp took more than {RUN_SECONDS // 3600} hours", None, None
    except OSError as e:
        shutil.rmtree(folder, ignore_errors=True)
        return "error", f"yt-dlp did not start: {e}", None, None
    facts = _facts(out)
    path = Path(facts["filepath"]) if facts and facts.get("filepath") else None
    if code == 0 and facts and path is not None and path.is_file():
        return "ok", "", {k: v for k, v in facts.items() if k != "filepath"}, path
    shutil.rmtree(folder, ignore_errors=True)
    why = _reason(err) or f"yt-dlp ended with {code} and no video"
    status = "unavailable" if any(g in why.lower() for g in GONE) else "error"
    return status, why, None, None


def _facts(out: str) -> dict[str, Any] | None:
    """The JSON line --print wrote once the video was in place."""
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                found = json.loads(line)
            except ValueError:
                continue
            if isinstance(found, dict):
                return found
    return None


def _reason(err: str) -> str:
    """yt-dlp's own words for a failure: its last ERROR line, without its prefixes."""
    errors = [line for line in err.splitlines() if line.startswith("ERROR:")]
    if not errors:
        return ""
    words = errors[-1].removeprefix("ERROR:").strip()
    return re.sub(r"^\[youtube\] [A-Za-z0-9_-]{11}: ", "", words)[:300]


def refused(detail: str) -> bool:
    """YouTube refusing this PC for now (it asks to sign in to prove this is not a bot, or too many requests)."""
    return any(r in detail.lower() for r in REFUSED)


# ---- keeping the answer


def keep(
    db: sqlite3.Connection,
    video: str,
    where: list[tuple[int, int, str]],
    status: str,
    detail: str,
    facts: dict[str, Any] | None,
    path: Path | None,
) -> None:
    """One answer kept for every message linking the video: the capture always; for "ok", the video in the media
    store (once) and as a file of each message. The folder yt-dlp wrote into is removed. The caller commits."""
    from kept.core import settings
    from kept.store import media

    stored = None
    try:
        if status == "ok" and path is not None:
            stored = media.store(db, path, settings.load().media, mime="video/mp4")
    finally:
        if path is not None:
            shutil.rmtree(path.parent, ignore_errors=True)
    now = _now()
    raw = json.dumps(facts, ensure_ascii=False) if facts else None
    for chat, message, link in where:
        db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, raw) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (chat, message, WATCH.format(id=video), CAPTURE, link, now, status, detail, raw),
        )
        if stored is None:
            continue
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "sha256, updated_at) VALUES (?, ?, ?, ?, ?, 'video/mp4', 0, 'stored', ?, ?) "
            "ON CONFLICT (chat_id, message_id, unique_id) DO UPDATE SET status = 'stored', sha256 = excluded.sha256, "
            "size = excluded.size, error = NULL, updated_at = excluded.updated_at",
            (chat, message, FILE_KEY + video, ROLE, stored.size, stored.sha256, now),
        )


# ---- the step


class VideoStep:
    """Each YouTube video the switched-on chats link to and Telegram gave no file for, fetched once (D202)."""

    name, phase, unit, batch = "youtube", "downloading YouTube videos", "videos", 1
    uses = ("net:youtube.com",)
    power = "low"
    doctor = "YouTube videos linked and not downloaded"
    accepts, produces = (), ("file:video",)

    def __init__(
        self,
        tools: Tools,
        rules: "YouTubeSettings",
        chat_id: int | None = None,
        run: Runner = _run,
        proxy: str | None = None,
    ) -> None:
        self.tools, self.rules, self.chat_id, self.run, self.proxy = tools, rules, chat_id, run, proxy
        self.errors = 0

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int]:
        return lambda work: work.payload[1][0][0]

    def pending(self, db: sqlite3.Connection) -> list["Work"]:
        from kept.steps.pipeline import Work

        return [Work(f"yt|{video}", (video, where)) for video, where in wanted(db, self.chat_id).items()]

    def process(self, db: sqlite3.Connection, batch: list["Work"]) -> list["Done"]:
        from kept.steps.pipeline import Done

        if self.errors >= IN_A_ROW:
            raise RuntimeError(f"YouTube refused {IN_A_ROW} videos in a row: tried again on a later run")
        found = []
        for work in batch:
            video, where = work.payload
            status, detail, facts, path = fetch(self.tools, video, self.rules, self.run, self.proxy)
            self.errors = self.errors + 1 if status == "error" else 0
            if status == "error" and refused(detail):
                self.errors = IN_A_ROW  # this PC is refused for now: the next batch ends the step
            found.append(Done(work.key, (video, where, status, detail, facts, path)))
        return found

    def keep(self, db: sqlite3.Connection, done: list["Done"]) -> None:
        for d in done:
            keep(db, *d.result)
        db.commit()


# ---- on the card


def proxy_of(rules: Any) -> str | None:
    """kept's web proxy setting (ProxySettings) as yt-dlp's --proxy: None for the system's, "" for none."""
    if rules.web == "none":
        return ""
    if rules.web == "http" and rules.web_url:
        return rules.web_url
    return None


def card_part(capture: sqlite3.Row, card: Any = None) -> dict[str, Any] | None:
    """The video under its link (the `card-parts` service): the player, its title, channel and length; a video
    that will never be had says why. An error says nothing (it is asked again)."""
    from kept.core import render

    video = capture["url"].rsplit("=", 1)[-1]
    if capture["status"] == "unavailable":
        return {
            "type": "capture:youtube-gone",
            "url": capture["url"],
            "why": capture["detail"],
            "day": render.local(capture["captured_at"], day=True),
        }
    if capture["status"] != "ok" or card is None:
        return None
    url = card.media_url(FILE_KEY + video)
    if not url or not url.startswith("/"):
        return None
    facts = render.raw_json(capture["raw"]) or {}
    return {
        "type": "capture:youtube",
        "url": capture["url"],
        "file": url,
        "title": facts.get("title") or "",
        "channel": facts.get("channel") or facts.get("uploader") or "",
        "seconds": int(facts.get("duration") or 0),
        "height": facts.get("height") or 0,
        "width": facts.get("width") or 0,
        "day": render.local(capture["captured_at"], day=True),
    }
