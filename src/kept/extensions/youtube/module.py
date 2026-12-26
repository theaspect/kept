"""YouTube videos as a module of its own (D202): its settings ([youtube], off until the user turns it on: it fetches
from YouTube, possibly with the user's own cookies), its step (videos the archive links to, downloaded with yt-dlp),
its downloads (yt-dlp, Deno, FFmpeg: depbook, each pinned by SHA-256), its pace and its card part."""

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from kept.core import registry
from kept.core.limits import Limit
from kept.extensions.youtube import youtube
from kept.steps.models import File, Model

if TYPE_CHECKING:
    from kept.core.settings import Settings

log = logging.getLogger("kept.youtube")

COOKIES = {"none": "None", "firefox": "Firefox's", "file": "A cookies.txt file"}


@dataclass(frozen=True)
class YouTubeSettings:
    """YouTube videos (youtube.py)."""

    enabled: bool = False  # nothing is fetched from YouTube until the user turns it on
    max_height: int = 720  # the quality cap (Q199: "720 is ok")
    cookies: str = "none"  # none | firefox | file (Q200: all three)
    cookies_file: str = ""  # a Netscape cookies.txt, with cookies "file"
    # its own proxy (Q203: "a"), for a YouTube this PC reaches only through one while the rest of kept goes direct
    # (D203): "" follows Settings > Proxy; else its address, http://host:port or socks5://host:port
    proxy: str = ""


EVERY = 30.0  # seconds between two videos' starts: YouTube is asked at an unhurried pace (the module's limit)


def parse_settings(values: dict[str, Any]) -> YouTubeSettings:
    d = YouTubeSettings()
    cookies = str(values.get("cookies", d.cookies))
    return YouTubeSettings(
        enabled=bool(values.get("enabled", d.enabled)),
        max_height=min(2160, max(144, int(values.get("max_height", d.max_height)))),
        cookies=cookies if cookies in COOKIES else d.cookies,
        cookies_file=str(values.get("cookies_file", d.cookies_file)),
        proxy=str(values.get("proxy", d.proxy)).strip(),
    )


YTDLP = "yt-dlp-2026.12.06/yt-dlp.exe"
DENO = "deno-2.9.9/deno.exe"
FFMPEG = "ffmpeg-9.0.2/ffmpeg.exe"
TOOLS = Model(
    "youtube",
    "YouTube: yt-dlp, Deno and FFmpeg",
    "downloading the YouTube videos the archive links to",
    (
        File(
            YTDLP,
            "https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.06/yt-dlp.exe",
            23634477,
            "ac8abef21e2c2a6a341cff7969b05497aad40390b22beb5ab1bd1cdcf8792df5",
        ),
        File(
            DENO,
            "https://github.com/denoland/deno/releases/download/v2.9.9/deno-x86_64-pc-windows-msvc.zip",
            101419296,
            "0c4af03c7512cd49fb3133539a75d4df13359ea4dc60fbf0029c8303ec061b88",
            member="deno.exe",
            zip_size=44360302,
            zip_sha256="efdeb5d780faba02b4af2dddaaae6b360c188f97f0e43774df56e0240b7aeade",
        ),
        File(
            FFMPEG,
            "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip",
            105423872,
            "3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec",
            member="ffmpeg-9.0.2-essentials_build/bin/ffmpeg.exe",
            zip_size=114768076,
            zip_sha256="60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba",
        ),
    ),
    needed=lambda settings: (
        "YouTube videos is on" if getattr(settings, "youtube", None) and settings.youtube.enabled else ""
    ),
)


def tools() -> youtube.Tools | None:
    """The downloaded programs, or None while one is missing."""
    paths = [f.path() for f in TOOLS.files]
    if not all(p.is_file() for p in paths):
        return None
    return youtube.Tools(*paths)


def _cookies_problem(rules: YouTubeSettings) -> str:
    if rules.cookies == "file" and not rules.cookies_file:
        return "cookies from a file, but no file is named (Settings, YouTube videos)"
    if rules.cookies == "file":
        from pathlib import Path

        if not Path(rules.cookies_file).is_file():
            return f"the cookies file {rules.cookies_file} is not there"
    return ""


def _steps(settings: "Settings", chat_id: int | None = None, label: str = "") -> list[youtube.VideoStep]:
    rules = settings.youtube
    if not rules.enabled:
        return []
    found = tools()
    if found is None:
        log.warning("YouTube videos cannot run here: its downloads are missing (Settings > Data and models)")
        return []
    if problem := _cookies_problem(rules):
        log.warning("YouTube videos cannot run here: %s", problem)
        return []
    return [youtube.VideoStep(found, rules, chat_id, proxy=through(settings))]


def through(settings: "Settings") -> str | None:
    """yt-dlp's --proxy: YouTube's own when set, else as kept's other web requests go."""
    return settings.youtube.proxy or youtube.proxy_of(settings.proxy)


def stage_off(settings: "Settings", chosen: dict | None = None) -> str:
    """Its circle on the run's strip, crossed out with why while it cannot run (the user, 2026-12-23: "don't see
    youtube": a stage that is off was left out, so the feature did not seem to exist; D212)."""
    rules = settings.youtube
    if not rules.enabled:
        return "off: Settings, YouTube videos turns it on"
    if tools() is None:
        return "its downloads are missing (Settings, Data and models)"
    if chosen is not None and chosen.get("youtube") == "off":
        return "off in this chat's settings"
    return _cookies_problem(rules)


def _cannot_run(settings: "Settings", running: set[str]) -> list[tuple[str, str, str, str]]:
    """The Doctor's line when YouTube videos is on but cannot run here."""
    if not settings.youtube.enabled or youtube.VideoStep.name in running:
        return []
    why = (
        "its downloads are missing (Settings, Data and models)"
        if tools() is None
        else _cookies_problem(settings.youtube)
    )
    return [(youtube.VideoStep.name, youtube.VideoStep.doctor, "video", why)] if why else []


def health(current: "Settings") -> list[dict[str, Any]]:
    """This PC, for YouTube videos: the downloads and the cookies."""
    rules = current.youtube
    if not rules.enabled:
        return [{"what": "YouTube videos", "state": "off", "detail": "off: Settings > YouTube videos turns it on"}]
    if tools() is None:
        return [{"what": "YouTube videos", "state": "warn", "detail": "yt-dlp, Deno and FFmpeg not downloaded yet "
                 "(Settings, Data and models)"}]  # fmt: skip
    if problem := _cookies_problem(rules):
        return [{"what": "YouTube videos", "state": "warn", "detail": problem}]
    said = {"none": "without cookies", "firefox": "with Firefox's cookies", "file": "with the cookies file"}
    via = through(current)
    route = "direct" if via == "" else "through this PC's proxy" if via is None else f"through {via}"
    return [{"what": "YouTube videos", "state": "ok", "detail": f"yt-dlp, up to {rules.max_height}p, "
             f"{said[rules.cookies]}, {route}"}]  # fmt: skip


SECTION = (
    "▶️",
    "YouTube videos",
    "The YouTube videos your chats link to, downloaded with yt-dlp when Telegram gave no file: kept with their "
    "message, played on the card, read and searched like any video.",
    True,
)
DECLARES = {
    "youtube.enabled": dict(
        label="Download linked YouTube videos",
        kind="bool",
        help="Each YouTube video a chat links to, and Telegram gave no file for, is downloaded once and kept with "
        "every message linking it. Which chats: each chat's own setting, at first the ★ chats. Needs yt-dlp, "
        "Deno and FFmpeg (Data and models, 230 MB).",
        applies="sync",
    ),
    "youtube.max_height": dict(
        label="Best quality",
        kind="int",
        min=144,
        max=2160,
        unit="p",
        help="Videos are downloaded at this height or the best below it (720: about 0.5 to 1 GB an hour of video).",
        applies="sync",
    ),
    "youtube.cookies": dict(
        label="Signed in with",
        kind="choice",
        choices=COOKIES,
        help="None: as anyone, for public videos. Firefox's: your YouTube session in Firefox (Chrome and Edge "
        "cannot be read on Windows). A file: a cookies.txt you exported, best from a private window. Videos "
        "you can see only when signed in (age-restricted, members only) need one; many downloads under your "
        "account may get it asked to prove it is not a bot.",
        applies="sync",
    ),
    "youtube.proxy": dict(
        label="Through a proxy of its own",
        kind="text",
        placeholder="http://127.0.0.1:8118",
        help="For a YouTube this PC reaches only through a proxy, while the rest of kept goes direct. Empty: as "
        "Settings, Proxy says. Else its address: http://host:port or socks5://host:port.",
        applies="sync",
    ),
    "youtube.cookies_file": dict(
        label="Cookies file",
        kind="text",
        help="The cookies.txt file (Netscape format), with Signed in with: a file. kept reads a copy; the file is "
        "never changed.",
        applies="sync",
    ),
}

MANIFEST = registry.register(
    registry.Manifest(
        name="youtube",
        title="YouTube videos",
        resources="web",
        contributes={
            "kept.card-parts": ("card-parts.js",),
            "kept.stages": (  # its own circle (the user, 2026-12-23: "youtube deserves it's own bubble", D202)
                registry.Stage(youtube.VideoStep.phase, "▶", "YouTube", 40, nudge="nudge-play", off=stage_off),
            ),
            "kept.chat-settings": (
                {
                    "youtube": dict(
                        label="YouTube videos",
                        kind="choice",
                        default="star",
                        short="YouTube",
                        choices={"star": "With ★", "on": "On", "off": "Off"},
                        help="Download the YouTube videos this chat links to (Settings, YouTube videos, when it is on). With "
                        "★: while the chat is ★ on the main page.",
                    )
                },
            ),
            "kept.settings": (
                registry.SettingsSection(
                    key="youtube", section=SECTION, declares=DECLARES, defaults=YouTubeSettings, parse=parse_settings
                ),
            ),
            "kept.health": (health,),
            "kept.dataflow": (
                registry.Dataflow(
                    accepts=youtube.VideoStep.accepts,
                    produces=youtube.VideoStep.produces + ("capture:youtube",),
                    consumes=("net:youtube.com",),
                ),
            ),
            "kept.steps": (_steps,),
            "kept.limits": ({"net:youtube.com": Limit(1, EVERY)},),
            "kept.models": (TOOLS,),
            "kept.doctor": (_cannot_run,),
        },
        # one video at a time, 30 s between two starts
        services={"card-parts": {youtube.CAPTURE: youtube.card_part}},
    )
)
