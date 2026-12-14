"""X's own captions of a post's video (Q42), fetched from X's video server: transcript source "x".

FxEmbed's API (threads.py) gives each video's HLS master playlist (`media.videos[].formats`, container "m3u8"). That
playlist lists X's caption tracks (an SRT the author uploaded, or automatic ones):

    #EXT-X-MEDIA:TYPE=SUBTITLES,NAME="en (auto-generated)",LANGUAGE="en",URI="/amplify_video/…/pl/s0/….m3u8",
      CHARACTERISTICS="twitter.show-text-when-muted,twitter.auto-generated"

and each track's playlist points to WebVTT segments. Checked on a real post, 2026-12-14. These requests go to
video.twimg.com (X learns which videos are archived: the user's yes, Q42): once per post, ever (kind `captions`:
found, or none, are settled), spaced by `throttle.before_web`, a busy answer ends them for the run. Only for posts
that have a video by Telegram's preview of them, so most posts cost nothing. Once FxEmbed serves captions itself
(FxEmbed#2858), source "fxembed" will take the same place without any request to X.
"""

import html
import logging
import re
import sqlite3
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urljoin

from . import links, threads, versions
from .throttle import Throttle

log = logging.getLogger(__name__)

HOST = "video.twimg.com"
MAX_SEGMENTS = 60          # WebVTT segments read per track at most (one for most videos)
MAX_VIDEOS = 4             # videos of one post looked at
_ATTRIBUTE = re.compile(r'([A-Z0-9-]+)=("([^"]*)"|[^,]*)')
_TAG = re.compile(r"<[^>]+>")


def _get_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": threads.USER_AGENT})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read().decode("utf-8", "replace")


def parse_tracks(master: str, master_url: str) -> list[dict[str, Any]]:
    """The subtitle tracks an HLS master playlist lists: language, label, auto_generated, playlist URL."""
    tracks = []
    for line in master.splitlines():
        if not line.startswith("#EXT-X-MEDIA:"):
            continue
        found = {m.group(1): (m.group(3) if m.group(3) is not None else m.group(2))
                 for m in _ATTRIBUTE.finditer(line[len("#EXT-X-MEDIA:"):])}
        if found.get("TYPE") != "SUBTITLES" or not found.get("URI"):
            continue
        tracks.append({"language": found.get("LANGUAGE", ""), "label": found.get("NAME", found.get("LANGUAGE", "")),
                       "auto_generated": "twitter.auto-generated" in found.get("CHARACTERISTICS", "").split(","),
                       "playlist": urljoin(master_url, found["URI"])})
    return tracks


def parse_segments(playlist: str, playlist_url: str) -> list[str]:
    return [urljoin(playlist_url, line.strip()) for line in playlist.splitlines()
            if line.strip() and not line.startswith("#")]


def vtt_text(vtt: str) -> str:
    """The spoken text of a WebVTT file: cue lines without timings, X's word-timing tags or repeats."""
    lines: list[str] = []
    for block in re.split(r"\r?\n\r?\n", vtt):
        for line in block.splitlines():
            line = line.strip()
            if not line or line.startswith(("WEBVTT", "NOTE", "STYLE")) or "-->" in line or line.isdigit():
                continue
            text = " ".join(html.unescape(_TAG.sub("", line)).split())
            if text and (not lines or lines[-1] != text):
                lines.append(text)
    return "\n".join(lines)


def _fetch(url: str, throttle: Throttle) -> str | None:
    """One paced request to X's video server; None on failure (a busy answer ends this run's requests)."""
    if HOST in throttle.web_blocked:
        return None
    throttle.before_web(url)
    throttle.web_calls[HOST] += 1
    try:
        return _get_text(url)
    except urllib.error.HTTPError as e:
        if e.code == 429 or e.code >= 500:
            throttle.web_blocked.add(HOST)
            log.warning("X's video server answered %d: no more caption requests this run", e.code)
        return None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        log.debug("captions %s: %s", url, e)
        return None


def playlists_of(answer: Any) -> list[str]:
    """The HLS master playlists of a FxEmbed status answer's videos."""
    status = (answer or {}).get("status") if isinstance(answer, dict) else None
    media = (status or {}).get("media") or {}
    found = []
    for video in [*(media.get("videos") or []), *(media.get("all") or [])]:
        if not isinstance(video, dict) or video.get("type") != "video":
            continue
        for format_ in video.get("formats") or []:
            if format_.get("container") == "m3u8" and format_.get("url") not in found:
                found.append(format_["url"])
    return found[:MAX_VIDEOS]


def read_tracks(master_url: str, throttle: Throttle) -> list[dict[str, Any]] | None:
    """Every caption track of one video with its text; None when the requests failed (retried another run)."""
    master = _fetch(master_url, throttle)
    if master is None:
        return None
    tracks = []
    for track in parse_tracks(master, master_url):
        playlist = _fetch(track["playlist"], throttle)
        if playlist is None:
            return None
        texts = []
        for segment in parse_segments(playlist, track["playlist"])[:MAX_SEGMENTS]:
            vtt = _fetch(segment, throttle)
            if vtt is None:
                return None
            texts.append(vtt_text(vtt))
        tracks.append({"language": track["language"], "label": track["label"],
                       "auto_generated": track["auto_generated"], "text": "\n".join(t for t in texts if t)})
    return tracks


def has_video(db: sqlite3.Connection, message: dict[str, Any], url: str) -> bool:
    """Whether Telegram's preview of the post (its own, or a capture of it) shows a video."""
    previews = [(message.get("content") or {}).get("link_preview") or {}]
    previews += [links.json.loads(r[0]) for r in db.execute(
        "SELECT raw FROM link_captures WHERE source_url = ? AND kind IN ('mirror_preview', 'link_preview') AND "
        "status = 'ok' AND raw IS NOT NULL", (url,))]
    return any("Video" in ((p.get("type") or {}).get("@type") or "") for p in previews)


def capture(db: sqlite3.Connection, message: dict[str, Any], url: str, throttle: Throttle,
            answer: Any = None) -> dict[str, int]:
    """X's captions of the linked post's videos, once. `answer`: FxEmbed's status answer when the thread question
    just fetched it; otherwise it is asked here, only for a post Telegram shows a video for."""
    found = threads.post_id(url)
    key = f"https://x.com/i/status/{found}#captions"
    if found is None or links._settled(db, key, "captions") or HOST in throttle.web_blocked:
        return {}
    if answer is None:
        if not has_video(db, message, url) or threads.HOST in throttle.web_blocked:
            return {}
        status, _, answer = threads.fetch(threads.API.format(id=found), throttle)
        if status != "ok":
            return {}
    masters = playlists_of(answer)
    if not masters:
        links._record(db, message, key, "captions", url, "unavailable", "the post has no video")
        db.commit()
        return {"captions_none": 1}
    videos = []
    for master in masters:
        tracks = read_tracks(master, throttle)
        if tracks is None:  # a failed request: asked again on a later run
            links._record(db, message, key, "captions", url, "error", "X's video server did not answer")
            db.commit()
            return {"captions_error": 1}
        videos.append({"playlist": master, "tracks": tracks})
    spoken = any(t["text"].strip() for v in videos for t in v["tracks"])
    links._record(db, message, key, "captions", url, "ok" if spoken else "unavailable",
                  "captions" if spoken else "no captions on X", {"videos": videos} if spoken else None)
    if spoken:
        versions.reindex(db, message["chat_id"], message["id"])  # the captions join the message's search
    db.commit()
    return {f"captions_{'ok' if spoken else 'none'}": 1}

