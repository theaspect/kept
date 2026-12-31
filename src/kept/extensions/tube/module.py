"""Tube videos as a module of its own (D202, D232): its settings ([youtube], the name it had before it took other
sites: off until the user turns it on, as it fetches from the sites, possibly with the user's own cookies), its step
(the videos the archive links to on the listed sites, downloaded with yt-dlp), its downloads (yt-dlp, Deno, FFmpeg:
depbook, each pinned by SHA-256), its pace and its card part."""

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from kept.core import components, registry, space
from kept.core.limits import Limit
from kept.extensions.tube import tube
from kept.steps.models import File, Model

if TYPE_CHECKING:
    from kept.core.settings import Settings

log = logging.getLogger("kept.tube")

COOKIES = {"none": "None", "firefox": "Firefox's", "file": "A cookies.txt file"}


@dataclass(frozen=True)
class TubeSettings:
    """Tube videos (tube.py)."""

    enabled: bool = False  # nothing is fetched from the sites until the user turns it on
    sites: tuple[str, ...] = tube.SITES  # the sites whose videos are fetched (Q270: "b"), as hosts
    max_height: int = 720  # the quality cap (Q199: "720 is ok")
    # limits (Q304: "make limts configurable by default no limit"), 0 for none: a message linking more videos than
    # this has none fetched; a video longer than this many minutes is not fetched (asked again when the limit grows)
    max_per_message: int = 0
    max_minutes: int = 0
    cookies: str = "none"  # none | firefox | file (Q200: all three)
    cookies_file: str = ""  # a Netscape cookies.txt, with cookies "file"
    # its own proxy (Q203: "a"), for sites this PC reaches only through one while the rest of kept goes direct
    # (D203): "" follows Settings > Proxy; else its address, http://host:port or socks5://host:port
    proxy: str = ""


EVERY = 30.0  # seconds between two videos' starts, whichever site: each is asked at an unhurried pace (the limit)


def parse_settings(values: dict[str, Any]) -> TubeSettings:
    d = TubeSettings()
    cookies = str(values.get("cookies", d.cookies))
    sites = values.get("sites", d.sites)
    return TubeSettings(
        enabled=bool(values.get("enabled", d.enabled)),
        sites=tube.listed(sites.split(",") if isinstance(sites, str) else map(str, sites or ())) or d.sites,
        max_height=min(2160, max(144, int(values.get("max_height", d.max_height)))),
        max_per_message=max(0, int(values.get("max_per_message", d.max_per_message))),
        max_minutes=max(0, int(values.get("max_minutes", d.max_minutes))),
        cookies=cookies if cookies in COOKIES else d.cookies,
        cookies_file=str(values.get("cookies_file", d.cookies_file)),
        proxy=str(values.get("proxy", d.proxy)).strip(),
    )


YTDLP = "yt-dlp-2026.12.06/yt-dlp.exe"
DENO = "deno-2.9.9/deno.exe"
FFMPEG = "ffmpeg-9.0.2/ffmpeg.exe"
TOOLS = Model(
    "tube",
    "Tube videos: yt-dlp, Deno and FFmpeg",
    "downloading the videos the archive links to (YouTube, Rutube and the other listed sites)",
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
        "Tube videos is on" if getattr(settings, "youtube", None) and settings.youtube.enabled else ""
    ),
)


def tools() -> tube.Tools | None:
    """The downloaded programs, or None while one is missing."""
    paths = [f.path() for f in TOOLS.files]
    if not all(p.is_file() for p in paths):
        return None
    return tube.Tools(*paths)


def _cookies_problem(rules: TubeSettings) -> str:
    if rules.cookies == "file" and not rules.cookies_file:
        return "cookies from a file, but no file is named (Settings, Tube videos)"
    if rules.cookies == "file":
        from pathlib import Path

        if not Path(rules.cookies_file).is_file():
            return f"the cookies file {rules.cookies_file} is not there"
    return ""


def _steps(settings: "Settings", chat_id: int | None = None, label: str = "") -> list[tube.VideoStep]:
    rules = settings.youtube
    if not rules.enabled:
        return []
    found = tools()
    if found is None:
        log.warning("Tube videos cannot run here: its downloads are missing (Settings > Data and models)")
        return []
    if problem := _cookies_problem(rules):
        log.warning("Tube videos cannot run here: %s", problem)
        return []
    return [
        tube.VideoStep(
            found,
            rules,
            chat_id,
            proxy=through(settings),
            room=lambda: space.room(settings),
            follow=settings.links.follow,
        )
    ]


def through(settings: "Settings") -> str | None:
    """yt-dlp's --proxy: the module's own when set, else as kept's other web requests go."""
    return settings.youtube.proxy or tube.proxy_of(settings.proxy)


# What it needs to run (D239): told once, read by its circle and the Doctor
CONDITIONS = (
    components.Condition(
        "tube.enabled", components.SETTING,
        lambda settings, chosen: "" if settings.youtube.enabled else "off: Settings, Tube videos turns it on",
    ),
    components.Condition(
        "tube.downloads", components.HERE,
        lambda settings, chosen: "" if tools() is not None else "its downloads are missing (Settings, Data and models)",
    ),
    components.Condition(
        "tube.chat", components.CHAT,
        lambda settings, chosen: "off in this chat's settings" if chosen and chosen.get("youtube") == "off" else "",
    ),
    components.Condition("tube.cookies", components.HERE, lambda settings, chosen: _cookies_problem(settings.youtube)),
    components.Condition("tube.space", components.HERE, lambda settings, chosen: space.short_of(0, settings)),  # Q294
)  # fmt: skip
COMPONENT = components.Component(
    "tube",
    "Tube videos",
    conditions=tuple(c.id for c in CONDITIONS),
    step=tube.VideoStep.name,
    what=tube.VideoStep.doctor,
    unit="video",
)
# its circle on the run's strip, crossed out with why while it cannot run (the user, 2026-12-23: "don't see youtube":
# a stage that is off was left out, so the feature did not seem to exist; D212)
stage_off = components.off("tube")


def health(current: "Settings") -> list[dict[str, Any]]:
    """This PC, for Tube videos: the downloads and the cookies."""
    rules = current.youtube
    if not rules.enabled:
        return [{"what": "Tube videos", "state": "off", "detail": "off: Settings > Tube videos turns it on"}]
    if tools() is None:
        return [{"what": "Tube videos", "state": "warn", "detail": "yt-dlp, Deno and FFmpeg not downloaded yet "
                 "(Settings, Data and models)"}]  # fmt: skip
    if problem := _cookies_problem(rules):
        return [{"what": "Tube videos", "state": "warn", "detail": problem}]
    said = {"none": "without cookies", "firefox": "with Firefox's cookies", "file": "with the cookies file"}
    via = through(current)
    route = "direct" if via == "" else "through this PC's proxy" if via is None else f"through {via}"
    return [{"what": "Tube videos", "state": "ok", "detail": f"yt-dlp, {', '.join(rules.sites)}, up to "
             f"{rules.max_height}p, {said[rules.cookies]}, {route}"}]  # fmt: skip


SECTION = (
    "▶️",
    "Tube videos",
    "The videos your chats link to on YouTube, Rutube and the other sites you list, downloaded with yt-dlp when "
    "Telegram gave no file: kept with their message, played on the card, read and searched like any video.",
    True,
)
DECLARES = {
    "youtube.enabled": dict(
        label="Download linked videos",
        kind="bool",
        help="Each video a chat links to on one of the sites below, and Telegram gave no file for, is downloaded "
        "once and kept with every message linking it. Which chats: each chat's own setting, at first the ★ chats. "
        "Needs yt-dlp, Deno and FFmpeg (Data and models, 230 MB).",
        applies="sync",
    ),
    "youtube.sites": dict(
        label="Sites",
        kind="list",
        placeholder="youtube.com, rutube.ru",
        help="The sites whose videos are downloaded, by address: youtube.com (youtu.be too), rutube.ru, or any other "
        "site yt-dlp can download from. A link to a channel or a playlist is left out.",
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
    "youtube.max_per_message": dict(
        label="Videos a message may have",
        kind="int",
        min=0,
        max=1000,
        help="A message linking more videos than this has none of them downloaded (a list of links is rarely a list "
        "of things to keep). 0: no limit.",
        applies="sync",
    ),
    "youtube.max_minutes": dict(
        label="Longest video",
        kind="int",
        min=0,
        max=100000,
        unit="min",
        help="A longer video is not downloaded; yt-dlp reads its length first, so nothing is fetched to find out. A "
        "video left out is downloaded once the limit allows it. 0: no limit.",
        applies="sync",
    ),
    "youtube.cookies": dict(
        label="Signed in with",
        kind="choice",
        choices=COOKIES,
        help="None: as anyone, for public videos. Firefox's: your sessions in Firefox (Chrome and Edge "
        "cannot be read on Windows), for every listed site. A file: a cookies.txt you exported, best from a "
        "private window. Videos "
        "you can see only when signed in (age-restricted, members only) need one; many downloads under your "
        "account may get it asked to prove it is not a bot.",
        applies="sync",
    ),
    "youtube.proxy": dict(
        label="Through a proxy of its own",
        kind="text",
        placeholder="http://127.0.0.1:8118",
        help="For sites this PC reaches only through a proxy, while the rest of kept goes direct. Empty: as "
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
    registry.Plugin(
        name="tube",
        title="Tube videos",
        resources="web",
        contributes={
            "kept.card-parts": ("card-parts.js",),
            "kept.stages": (  # its own circle ("youtube deserves it's own bubble", D202; "rename youtube bubble just
                # to tube", D232)
                registry.Stage(
                    tube.VideoStep.phase,
                    "▶",
                    "Tube",
                    40,
                    nudge="nudge-play",
                    off=stage_off,
                    held=components.held("tube"),
                ),
            ),
            "kept.chat-settings": (
                {
                    "youtube": dict(
                        label="Tube videos",
                        kind="choice",
                        default="star",
                        short="Tube",
                        choices={"star": "With ★", "on": "On", "off": "Off"},
                        help="Download the videos this chat links to on the listed sites (Settings, Tube videos, when "
                        "it is on). With ★: while the chat is ★ on the main page.",
                    )
                },
            ),
            "kept.settings": (
                registry.SettingsSection(
                    key="youtube", section=SECTION, declares=DECLARES, defaults=TubeSettings, parse=parse_settings
                ),
            ),
            "kept.health": (health,),
            "kept.dataflow": (
                registry.Dataflow(
                    accepts=tube.VideoStep.accepts,
                    produces=tube.VideoStep.produces + (f"capture:{tube.CAPTURE}", f"capture:{tube.TUBE}"),
                    consumes=tube.VideoStep.uses,
                ),
            ),
            "kept.steps": (_steps,),
            "kept.limits": ({"net:tube": Limit(1, EVERY)},),
            "kept.models": (TOOLS,),
            "kept.components": (COMPONENT,),
        },
        # one video at a time, 30 s between two starts
        services={
            "card-parts": registry.Service({tube.CAPTURE: tube.card_part, tube.TUBE: tube.card_part}),
            "page-of-link": registry.Service(tube.page_of_link),  # a YouTube link's canonical page (D252)
            components.SERVICE: tuple(components.condition(c) for c in CONDITIONS),
        },
    )
)
