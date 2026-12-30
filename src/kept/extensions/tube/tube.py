"""Videos the archive links to, downloaded with yt-dlp (D202, D232, Q199-Q201, Q270): the ones Telegram gave no file
for, from YouTube, Rutube and any other site listed in Settings > Tube videos > Sites.

One background step (network work: low power, D132), paced by the module's limit on `net:tube`. It goes through the
messages linking to a listed site in the chats whose switch is on (the chat setting `youtube`: "with ★" by default, so
the ★ chats), and fetches each video once, however many messages link it, at the quality cap (720p by default) as one
MP4: yt-dlp picks the streams, FFmpeg joins them, Deno runs yt-dlp-ejs's answer to YouTube's JavaScript challenge.
The video is kept as a file of every message linking it, so the card shows it and the picture reader, Whisper and
the search take it like any video. YouTube's as before (D202): by its id, file `youtube:<id>`, role `youtube.video`,
captures of kind `youtube`; another site's by its link without share trackers (D232): file `tube:<hash>`, role
`tube.video`, captures of kind `tube`.

Every answer is a link capture: `ok` with what yt-dlp said of the video (title, channel, length, size);
`unavailable` (private, removed, members only, the channel gone, a link to many videos): never asked again; `error`:
asked again a day later. Five errors in a row, or a site asking to sign in to prove this is not a bot, end the step
for the run.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit, urlunsplit

from kept.core import config, urls

if TYPE_CHECKING:
    from kept.extensions.tube.module import TubeSettings
    from kept.steps.pipeline import Done, Work

log = logging.getLogger("kept.tube")

SPACE = "space"  # a video bigger than the room above the disk's floor: waits, nothing kept (Q294)
MIN_ROOM = 1 << 30  # less room than this above the floor: no video is started
CAPTURE = "youtube"  # YouTube's captures (D202)
FILE_KEY = "youtube:"  # message_files.unique_id: the prefix, then the video's id
ROLE = "youtube.video"
TUBE = "tube"  # every other site's (D232): its captures' kind, its files' key prefix and role, `tube.video`
SITES = ("youtube.com", "rutube.ru")  # Settings > Tube videos > Sites at first
YOUTUBE = urls.SITES["youtube"]  # youtube.com stands for all of them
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
    "http error 404",
    "http error 410",
)
# a site refusing this PC for now: the step stops for the run, tried again on a later one
REFUSED = ("not a bot", "http error 429", "too many requests")
NOT_ONE = "a link to many videos (a channel or a playlist), not to one"
MANY = 101  # yt-dlp's exit code once --break-match-filters stopped it at a playlist's first entry


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Video:
    """One video to fetch: the address yt-dlp is given (its captures' url), its captures' kind, its file's key."""

    url: str
    kind: str
    file: str


def youtube_video(video_id: str) -> Video:
    return Video(WATCH.format(id=video_id), CAPTURE, FILE_KEY + video_id)


def page_of_link(link: str) -> str | None:
    """The `page-of-link` service: a YouTube link's canonical page (youtu.be/X, /shorts/X, watch?v=X: one video),
    by which a message's link finds the video's answer (D252); None for any other link."""
    found = ID.search(link)
    return youtube_video(found.group(1)).url if found else None


def site_video(link: str) -> Video:
    """Another site's video: by its address (`address`), its file by the address's hash."""
    url = address(link)
    return Video(url, TUBE, f"{TUBE}:{hashlib.sha256(url.encode()).hexdigest()[:16]}")


def video_ids(raw: str) -> list[str]:
    """The YouTube videos a message's stored JSON links to, in order, once each."""
    return list(dict.fromkeys(m.group(1) for m in ID.finditer(raw)))


def _host(host: str | None) -> str:
    return (host or "").lower().removeprefix("www.").removeprefix("mobile.").removeprefix("m.")


def address(link: str) -> str:
    """Another site's video as it is asked and kept once: https://, the host without www. and m., no share trackers,
    no fragment."""
    parts = urlsplit(urls.clean_url(link if "://" in link else "https://" + link))
    return urlunsplit(("https", _host(parts.hostname), parts.path, parts.query, ""))


def listed(sites: Iterable[str]) -> tuple[str, ...]:
    """The sites as hosts: 'https://www.rutube.ru/' -> 'rutube.ru'; once each, in order."""
    hosts = (_host(urlsplit(s if "://" in s else "https://" + s.strip()).hostname) for s in sites if s.strip())
    return tuple(dict.fromkeys(h for h in hosts if h))


def _on(host: str, sites: tuple[str, ...]) -> bool:
    return any(host == s or host.endswith("." + s) for s in sites)


def videos_of(raw: str, links: str, youtube: bool, others: tuple[str, ...]) -> list[tuple[Video, str]]:
    """(the video, the link as written) of each video a message links to: YouTube's by their ids in its stored JSON,
    the other listed sites' in its links (a site's bare address is not a video)."""
    found = []
    if youtube:
        found += [(youtube_video(m.group(1)), _link_at(raw, m.start(), m.end())) for m in ID.finditer(raw)]
    for link in links.split() if others else ():
        try:
            parts = urlsplit(link)
            host = _host(parts.hostname)
        except ValueError:  # not an address after all ('http://[')
            continue
        if _on(host, others) and parts.path.strip("/"):
            found.append((site_video(link), link))
    return found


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
    starred = {c for c in chat_settings.home_lists(db)[0] if chosen.get(c, "star") == "star"}
    return starred | {c for c, value in chosen.items() if value == "on"}


# ---- what is left to fetch


def wanted(
    db: sqlite3.Connection, sites: Iterable[str] = SITES, chat_id: int | None = None
) -> dict[Video, list[tuple[int, int, str]]]:
    """Video -> the messages linking it, (chat, message, the link as written), in the chats switched on: those whose
    message has no video Telegram gave (its link preview's), and that were not asked already (an answer, or an error
    less than a day old)."""
    hosts = listed(sites)
    youtube = any(h in YOUTUBE for h in hosts)
    others = tuple(h for h in hosts if h not in YOUTUBE)
    chats = chats_on(db)
    if chat_id is not None:
        chats &= {chat_id}
    if not chats or not (youtube or others):
        return {}
    marks = ",".join("?" * len(chats))
    given = {
        (r[0], r[1])
        for r in db.execute(
            "SELECT DISTINCT chat_id, message_id FROM message_files WHERE role LIKE 'link_preview%video%' "
            f"AND status IN ('stored', 'pending') AND chat_id IN ({marks})",
            tuple(chats),
        )
    }
    asked = {
        r[0]
        for r in db.execute(
            "SELECT DISTINCT url FROM link_captures WHERE kind IN (?, ?) AND (status IN ('ok', 'unavailable') OR "
            f"julianday(captured_at) > julianday('now', '{RETRY_AFTER}'))",
            (CAPTURE, TUBE),
        )
    }
    linking = (["instr(x.sites, ',youtube,') > 0"] if youtube else []) + ["instr(lower(x.links), ?) > 0"] * len(others)
    found: dict[Video, list[tuple[int, int, str]]] = {}
    for chat, message, links, raw in db.execute(
        "SELECT x.chat_id, x.message_id, x.links, l.raw FROM message_facts x JOIN latest_versions l "
        f"USING (chat_id, message_id) WHERE x.chat_id IN ({marks}) AND ({' OR '.join(linking)}) "
        "ORDER BY x.chat_id, x.message_id",
        (*chats, *others),
    ):
        if (chat, message) in given:
            continue
        for video, link in videos_of(raw, links, youtube, others):
            if video.url in asked:
                continue
            where = found.setdefault(video, [])
            if (chat, message) not in [(c, m) for c, m, _ in where]:
                where.append((chat, message, link))
    return found


def _link_at(raw: str, start: int, end: int) -> str:
    """The link as written around a match in the stored JSON (its source_url)."""
    begin = max(raw.rfind('"', 0, start), raw.rfind(" ", 0, start), raw.rfind("\\n", 0, start)) + 1
    stop = min([i for i in (raw.find('"', end), raw.find(" ", end), raw.find("\\n", end)) if i != -1] or [len(raw)])
    link = raw[begin:stop]
    return link if link.startswith(("http://", "https://")) else "https://" + link


# ---- fetching one video


def command(
    tools: Tools,
    url: str,
    folder: Path,
    rules: "TubeSettings",
    cookies: Path | None,
    proxy: str | None = None,
    max_bytes: int | None = None,
) -> list[str]:
    """yt-dlp's words for one video: at most `max_height` (H.264 and AAC first, which every browser plays), joined
    into one MP4 by FFmpeg, its facts printed as JSON once it is in place; no config file of the PC's, no playlist:
    a link to many videos stops at the first (D232). `proxy`, as kept's own web requests go (Settings, Network):
    None for Windows' and the environment's (yt-dlp looks them up itself), "" for none, else the proxy's address."""
    height = rules.max_height
    words = [
        str(tools.ytdlp),
        "--ignore-config",
        "--encoding",
        "utf-8",  # its own output; it follows the Windows locale otherwise, whatever Python is told
        "--no-playlist",
        "--break-match-filters",
        "!playlist_index",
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
        "after_move:%(.{id,title,channel,uploader,duration,width,height,upload_date,ext,extractor_key,filepath})j",
    ]
    if proxy is not None:
        words += ["--proxy", proxy]
    if max_bytes is not None:  # the room above the disk's floor (Q294): yt-dlp gives up on a bigger video
        words += ["--max-filesize", str(max(1, max_bytes))]
    if rules.cookies == "firefox":
        words += ["--cookies-from-browser", "firefox"]
    elif cookies is not None:
        words += ["--cookies", str(cookies)]
    return [*words, "--", url]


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
    tools: Tools,
    url: str,
    rules: "TubeSettings",
    run: Runner = _run,
    proxy: str | None = None,
    max_bytes: int | None = None,
) -> tuple[str, str, dict[str, Any] | None, Path | None]:
    """(status, detail, facts, the file) of one video: "ok" with its facts and the MP4 in a folder of its own (the
    caller moves it into the media store and removes the folder), "unavailable" or "error" with yt-dlp's reason, or
    SPACE: bigger than `max_bytes`, the room above the disk's floor (Q294), so it waits, nothing kept."""
    folder = Path(tempfile.mkdtemp(dir=config.temp_dir(), prefix=".tube-"))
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
        code, out, err = run(command(tools, url, folder, rules, cookies, proxy, max_bytes), RUN_SECONDS)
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
    if "larger than max-filesize" in out + err:
        return SPACE, "bigger than the room left above the disk's floor", None, None
    if code == MANY or "does not pass filter" in out + err:
        return "unavailable", NOT_ONE, None, None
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
    """yt-dlp's own words for a failure: its last ERROR line, without its prefixes ('[youtube] <id>: ')."""
    errors = [line for line in err.splitlines() if line.startswith("ERROR:")]
    if not errors:
        return ""
    words = errors[-1].removeprefix("ERROR:").strip()
    return re.sub(r"^\[[\w:]+\] [^\s:]+: ", "", words)[:300]


def refused(detail: str) -> bool:
    """A site refusing this PC for now (it asks to sign in to prove this is not a bot, or too many requests)."""
    return any(r in detail.lower() for r in REFUSED)


# ---- keeping the answer


def keep(
    db: sqlite3.Connection,
    video: Video,
    where: list[tuple[int, int, str]],
    status: str,
    detail: str,
    facts: dict[str, Any] | None,
    path: Path | None,
) -> None:
    """One answer kept for every message linking the video: the capture always; for "ok", the video in the media
    store (once) and as a file of each message. The folder yt-dlp wrote into is removed. A video waiting for space
    (SPACE) keeps nothing: it is wanted again. The caller commits."""
    from kept.core import settings
    from kept.store import media

    if status == SPACE:
        return
    stored = None
    try:
        if status == "ok" and path is not None:
            stored = media.store(db, path, settings.load().media, mime="video/mp4")
    finally:
        if path is not None:
            shutil.rmtree(path.parent, ignore_errors=True)
    now = _now()
    raw = None  # the video's facts are its page's (D252): the log keeps each message's attempt
    if status in ("ok", "unavailable"):
        from kept.store import captures, projections

        projections.keep(
            db,
            captures.TUBE_VIDEO,
            projections.PAGE,
            captures.page_of(video.url),
            status,
            json.dumps(facts, ensure_ascii=False) if facts else None,
            detail or "",
        )
    role = ROLE if video.kind == CAPTURE else f"{TUBE}.video"
    for chat, message, link in where:
        db.execute(
            "INSERT INTO link_captures (chat_id, message_id, url, kind, source_url, captured_at, status, detail, raw) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (chat, message, video.url, video.kind, link, now, status, detail, raw),
        )
        if stored is None:
            continue
        db.execute(
            "INSERT INTO message_files (chat_id, message_id, unique_id, role, size, mime, tdlib_file_id, status, "
            "sha256, updated_at) VALUES (?, ?, ?, ?, ?, 'video/mp4', 0, 'stored', ?, ?) "
            "ON CONFLICT (chat_id, message_id, unique_id) DO UPDATE SET status = 'stored', sha256 = excluded.sha256, "
            "size = excluded.size, error = NULL, updated_at = excluded.updated_at",
            (chat, message, video.file, role, stored.size, stored.sha256, now),
        )


# ---- the step


class VideoStep:
    """Each video the switched-on chats link to on a listed site, and Telegram gave no file for, fetched once (D202,
    D232)."""

    name, phase, unit, batch = "tube", "downloading linked videos", "videos", 1
    uses = ("net:tube",)
    power = "low"
    doctor = "Linked videos not downloaded yet"
    accepts, produces = (), ("file:video",)

    def __init__(
        self,
        tools: Tools,
        rules: "TubeSettings",
        chat_id: int | None = None,
        run: Runner = _run,
        proxy: str | None = None,
        room: Callable[[], int] | None = None,
    ) -> None:
        self.tools, self.rules, self.chat_id, self.run, self.proxy = tools, rules, chat_id, run, proxy
        self.room = room  # bytes left above the disk's floor (core/space.py): none, no limit
        self.errors = 0

    def chat_of(self, db: sqlite3.Connection) -> Callable[["Work"], int]:
        return lambda work: work.payload[1][0][0]

    def pending(self, db: sqlite3.Connection) -> list["Work"]:
        from kept.steps.pipeline import Work

        if self.room is not None and self.room() < MIN_ROOM:  # the disk at its floor: they wait (Q294)
            return []
        found = wanted(db, self.rules.sites, self.chat_id)
        return [Work(f"tube|{video.url}", (video, where)) for video, where in found.items()]

    def process(self, db: sqlite3.Connection, batch: list["Work"]) -> list["Done"]:
        from kept.steps.pipeline import Done

        if self.errors >= IN_A_ROW:
            raise RuntimeError(f"{IN_A_ROW} videos in a row could not be had, or a site refused this PC: tried again "
                               "on a later run")  # fmt: skip
        found = []
        for work in batch:
            video, where = work.payload
            # half the room: the video and its sound, then the MP4 they are joined into
            room = self.room() // 2 if self.room is not None else None
            status, detail, facts, path = fetch(self.tools, video.url, self.rules, self.run, self.proxy, room)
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


def site_name(kind: str, url: str, facts: dict[str, Any] | None = None) -> str:
    """The site as the card names it: YouTube, else as yt-dlp does (Rutube), else its host."""
    if kind == CAPTURE:
        return "YouTube"
    return (facts or {}).get("extractor_key") or _host(urlsplit(url).hostname)


def card_part(capture: sqlite3.Row, card: Any = None) -> dict[str, Any] | None:
    """The video under its link (the `card-parts` service): the player, its title, channel and length; a video
    that will never be had says why. An error says nothing (it is asked again)."""
    from kept.core import render

    kind, url = capture["kind"], capture["url"]
    if capture["status"] == "unavailable":
        return {
            "type": "capture:tube-gone",
            "url": url,
            "site": site_name(kind, url),
            "why": capture["detail"],
            "day": render.local(capture["captured_at"], day=True),
        }
    if capture["status"] != "ok" or card is None:
        return None
    file = FILE_KEY + url.rsplit("=", 1)[-1] if kind == CAPTURE else site_video(url).file
    media = card.media_url(file)
    if not media or not media.startswith("/"):
        return None
    facts = render.raw_json(capture["raw"]) or {}
    return {
        "type": "capture:tube",
        "url": url,
        "site": site_name(kind, url, facts),
        "file": media,
        "title": facts.get("title") or "",
        "channel": facts.get("channel") or facts.get("uploader") or "",
        "seconds": int(facts.get("duration") or 0),
        "height": facts.get("height") or 0,
        "width": facts.get("width") or 0,
        "day": render.local(capture["captured_at"], day=True),
    }
