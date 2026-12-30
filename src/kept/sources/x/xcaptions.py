"""X's own captions of a post's video (Q42), fetched from X's video server: transcript source "x".

FxEmbed's API (threads.py) gives each video's HLS master playlist (`media.videos[].formats`, container "m3u8"). That
playlist lists X's caption tracks (an SRT the author uploaded, or automatic ones):

    #EXT-X-MEDIA:TYPE=SUBTITLES,NAME="en (auto-generated)",LANGUAGE="en",URI="/amplify_video/…/pl/s0/….m3u8",
      CHARACTERISTICS="twitter.show-text-when-muted,twitter.auto-generated"

and each track's playlist points to WebVTT segments. Checked on a real post, 2026-12-14. These requests go to
video.twimg.com (X learns which videos are archived: the user's yes, Q42): once per post, ever (kind `captions`:
found, or none, are settled), spaced by `throttle.before_web`, a busy answer ends them for the run. Only for posts
that have a video by Telegram's preview of them, so most posts cost nothing.

Source "fxembed" (Q65, FxEmbed#2858, live since 2026-12-14): FxEmbed's answer asked with `?captions=1` lists each
video's caption tracks and their WebVTT segment URLs, so X's two playlists per video are not asked; only the
segments' text comes from X's video server. When FxEmbed could not read a video's captions it leaves the field out,
and the next source in the user's order ("x") is tried. Both are one ordered list with Whisper (Settings).
"""

import html
import json
import logging
import re
import sqlite3
import urllib.error
from typing import Any
from urllib.parse import urljoin

from kept.core import web
from kept.core.throttle import Throttle
from kept.sources.x import threads
from kept.store import captures, items, versions

log = logging.getLogger("kept.xcaptions")

HOST = "video.twimg.com"
MAX_SEGMENTS = 60  # WebVTT segments read per track at most (one for most videos)
MAX_VIDEOS = 4  # videos of one post looked at
_ATTRIBUTE = re.compile(r'([A-Z0-9-]+)=("([^"]*)"|[^,]*)')
_TAG = re.compile(r"<[^>]+>")


def _get_text(url: str) -> str:
    return web.get(url, {"User-Agent": threads.USER_AGENT}, "X video server").decode("utf-8", "replace")


def parse_tracks(master: str, master_url: str) -> list[dict[str, Any]]:
    """The subtitle tracks an HLS master playlist lists: language, label, auto_generated, playlist URL."""
    tracks = []
    for line in master.splitlines():
        if not line.startswith("#EXT-X-MEDIA:"):
            continue
        found = {
            m.group(1): (m.group(3) if m.group(3) is not None else m.group(2))
            for m in _ATTRIBUTE.finditer(line[len("#EXT-X-MEDIA:") :])
        }
        if found.get("TYPE") != "SUBTITLES" or not found.get("URI"):
            continue
        tracks.append(
            {
                "language": found.get("LANGUAGE", ""),
                "label": found.get("NAME", found.get("LANGUAGE", "")),
                "auto_generated": "twitter.auto-generated" in found.get("CHARACTERISTICS", "").split(","),
                "playlist": urljoin(master_url, found["URI"]),
            }
        )
    return tracks


def parse_segments(playlist: str, playlist_url: str) -> list[str]:
    return [
        urljoin(playlist_url, line.strip())
        for line in playlist.splitlines()
        if line.strip() and not line.startswith("#")
    ]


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
        tracks.append(
            {
                "language": track["language"],
                "label": track["label"],
                "auto_generated": track["auto_generated"],
                "text": "\n".join(t for t in texts if t),
            }
        )
    return tracks


def _videos_of(answer: Any) -> list[dict[str, Any]]:
    status = (answer or {}).get("status") if isinstance(answer, dict) else None
    media = (status or {}).get("media") or {}
    found, seen = [], set()
    for video in [*(media.get("videos") or []), *(media.get("all") or [])]:
        if (
            isinstance(video, dict)
            and video.get("type") == "video"
            and (video.get("id") or video.get("url")) not in seen
        ):
            seen.add(video.get("id") or video.get("url"))
            found.append(video)
    return found[:MAX_VIDEOS]


def read_fxembed(answer: Any, throttle: Throttle) -> list[dict[str, Any]] | None:
    """The caption tracks FxEmbed listed (`?captions=1`), with their text from the WebVTT segments; None when FxEmbed
    did not read them (no `captions` field on any video: the next source is tried) or a request failed."""
    videos = [v for v in _videos_of(answer) if "captions" in v]
    if not videos:
        return None
    found = []
    for video in videos:
        tracks = []
        for caption in (video.get("captions") or [])[:8]:
            texts = []
            for segment in (caption.get("segments") or [caption.get("url")])[:MAX_SEGMENTS]:
                if not segment:
                    continue
                vtt = _fetch(segment, throttle)
                if vtt is None:
                    return None
                texts.append(vtt_text(vtt))
            tracks.append(
                {
                    "language": caption.get("language", ""),
                    "label": caption.get("label", ""),
                    "auto_generated": bool(caption.get("auto_generated")),
                    "text": "\n".join(t for t in texts if t),
                }
            )
        found.append({"playlist": "", "via": "FxEmbed", "tracks": tracks})
    return found


def has_video(db: sqlite3.Connection, message: dict[str, Any], url: str) -> bool:
    """Whether Telegram's preview of the post (its own, or a capture of it) shows a video."""
    previews = [items.body(message, lambda unique_id: None).get("preview") or {}]  # as the card has them
    from kept.store import captures

    rows = db.execute(
        "SELECT * FROM link_captures WHERE source_url = ? AND kind IN ('mirror_preview', 'link_preview') AND "
        "status = 'ok'",
        (url,),
    )
    previews += [  # a page kind's answer from the page (D252)
        items.preview(json.loads(c["raw"]), lambda unique_id: None) or {}
        for c in captures.answers(db, rows)
        if c["raw"]
    ]
    return any("Video" in (p.get("type") or "") for p in previews)  # Video, EmbeddedVideoPlayer...


def capture(
    db: sqlite3.Connection,
    message: dict[str, Any],
    url: str,
    throttle: Throttle,
    answer: Any = None,
    order: tuple[str, ...] = ("x",),
) -> dict[str, int]:
    """X's captions of the linked post's videos, once, by the sources in the user's `order` ("fxembed", "x").
    `answer`: FxEmbed's status answer when the thread question just fetched it; otherwise it is asked here, only for
    a post Telegram shows a video for."""
    found = threads.post_id(url)
    key = f"https://x.com/i/status/{found}#captions"
    if found is None or captures.settled(db, key, "captions") or HOST in throttle.web_blocked:
        return {}
    if answer is None:
        if not has_video(db, message, url) or threads.HOST in throttle.web_blocked:
            return {}
        query = "?captions=1" if "fxembed" in order else ""
        status, _, answer = threads.fetch(threads.API.format(id=found) + query, throttle)
        if status != "ok":
            return {}
    masters = playlists_of(answer)
    if not masters and not _videos_of(answer):
        captures.record(db, message, key, "captions", url, "unavailable", "the post has no video")
        db.commit()
        return {"captions_none": 1}
    videos, via = None, ""
    for source in order:
        if source == "fxembed":
            videos, via = read_fxembed(answer, throttle), "FxEmbed"
        elif source == "x":
            videos, via = [], "X"
            for master in masters:
                tracks = read_tracks(master, throttle)
                if tracks is None:
                    videos = None
                    break
                videos.append({"playlist": master, "tracks": tracks})
        if videos is not None:
            break
    if videos is None:  # FxEmbed had none to give and X did not answer: asked again on a later run
        captures.record(db, message, key, "captions", url, "error", "no source could read the captions this time")
        db.commit()
        return {"captions_error": 1}
    spoken = any(t["text"].strip() for v in videos for t in v["tracks"])
    captures.record(
        db,
        message,
        key,
        "captions",
        url,
        "ok" if spoken else "unavailable",
        f"captions (via {via})" if spoken else "no captions on X",
        {"videos": videos} if spoken else None,
    )
    if spoken:
        versions.reindex(db, message["chat_id"], message["id"])  # the captions join the message's search
    db.commit()
    return {f"captions_{'ok' if spoken else 'none'}": 1}
