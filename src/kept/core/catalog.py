"""The settings' catalog and their layering (Q45, Q46; lean core item 17, D158): every setting, described once,
and how a change is checked and kept; what this PC's checks say. The settings page draws it (viewer/settings_page.py),
the command line changes it (`kept settings`), the background run and the setup guide keep their changes with it.

Each setting is declared once in SETTINGS: its label, help, kind of control, range or choices, and when a change
takes effect; a module declares its own (its manifest's `declares`, D101). Defaults come from the settings dataclasses
(settings.py); a test checks every dataclass field has its declaration. A change is validated by parsing it with
every other value (settings.parse) and kept in `overlay_settings` (the archive): settings.toml is optional and never
written.
"""

import json
import logging
import sqlite3
from dataclasses import asdict, fields
from datetime import UTC, datetime
from typing import Any

from kept.core import registry, urls
from kept.core import settings as settings_file

log = logging.getLogger("kept.catalog")

# ---- the declarations ----

SECTIONS = {  # key: (icon, title, what it is about, advanced: folded by default)
    "links": (
        "🔗",
        "Links",
        "What is asked about the links in messages: previews, mirrors, translations, threads, stories.",
        False,
    ),
    "duplicates": (
        "🧩",
        "Copies and similar pictures",
        "When two messages count as the same thing, and when neighbours join.",
        False,
    ),
    "background": (
        "🩹",
        "In the background",
        "What kept does by itself while it runs and nothing else does: the "
        "files still to download, the history still to read, links never asked about, text in pictures, "
        "transcripts, the search index; then a quick sync of each chat every few hours. At low priority: "
        "a job you start (a sync, say) makes it stop at once, and it comes back later. Telegram only while "
        "the secret store is unlocked: it never asks.",
        False,
    ),
    "sync": (
        "🔄",
        "Sync",
        "How much of each chat a sync reads: only what is new (incremental), or the whole history "
        "(full: the Sync job's Full, sync --full, or a chat set to full in its own settings).",
        False,
    ),
    "media": (
        "🗄",
        "Media storage",
        "Where downloaded files are kept: inside the archive or as files beside it.",
        False,
    ),
    "proxy": (
        "🛡",
        "Proxy",
        "How the sync reaches Telegram and other sites: directly, or through a proxy. A password "
        "or an MTProto secret is kept in the vault: kept telegram proxy-secret.",
        False,
    ),
    "throttle": (
        "🐢",
        "Pace and limits",
        "How fast the sync talks to Telegram and other sites. Telegram limits, and "
        "may flag, accounts that read too fast: raise these with care.",
        True,
    ),
    "logging": ("📜", "Logging", "What goes into logs/kept.log and the terminal.", True),
    "viewer": ("🖥", "Viewer", "Where the viewer is reached. On this PC only, until it has a login.", True),
    "secrets": (
        "🔐",
        "Secret store",
        "How long the secret store stays open after its last use. Locked, Telegram's "
        "syncs and the background run wait until you unlock it again.",
        False,
    ),
}


# its point (D101, D218): each module's checks for This PC, (settings) -> [{what, state, detail, fix}]
HEALTH = registry.declare(registry.Point("kept.health", object))


def _published() -> tuple[dict[str, tuple], dict[str, dict[str, Any]]]:
    """The sections and settings the modules publish (D101): their manifests, in the build's order."""
    sections, declared = {}, {}
    for section in registry.contributions(settings_file.SECTIONS):
        if section.section:
            sections[section.key] = section.section
        declared.update(section.declares)
    return sections, declared


FILE_NAMES = {"program": "the program's settings.toml", "data": "the data's settings.toml"}

LOG_LEVELS = ["TRACE", "DEBUG", "INFO", "WARNING", "ERROR"]
MB = 1 << 20

# The typical rules of the user's own look (Q317 "typical settings written in from the start"), to start from
STYLE_PRESETS: list[dict[str, str]] = [
    {
        "name": "Link previews: every video small too, beside the text",
        "selector": ".link-preview .lp-media.large",
        "css": "float: right;\nmargin: 2px 0 6px 10px;\n& .media { max-width: 96px; max-height: 96px; }",
    },
    {"name": "Link previews: no pictures", "selector": ".link-preview .lp-media", "css": "display: none;"},
    {
        "name": "The previews of one site: no pictures",
        "selector": '.link-preview[data-site="Example"] .lp-media',
        "css": "display: none;",
    },
    {
        "name": "A preview's description: at most three lines",
        "selector": ".link-preview .lp-desc",
        "css": "display: -webkit-box;\n-webkit-line-clamp: 3;\n-webkit-box-orient: vertical;\noverflow: hidden;",
    },
    {"name": "Linked posts: not shown", "selector": '[data-part="capture:post"]', "css": "display: none;"},
]
MAX_STYLE = 20_000  # characters of one rule's CSS

# 'section.field': label, help, kind, and per kind: choices, min, max, unit, scale; applies: sync | now | restart
# A module's setting of its own kind: check (db, value) -> the value kept, or Invalid; extra (db) -> what the page's
# editor needs beside the value (copies.py: the chats to pick from)
SETTINGS: dict[str, dict[str, Any]] = {
    # viewer (Q83)
    "viewer.host": dict(
        label="Listens on",
        kind="text",
        placeholder="127.0.0.1",
        applies="restart",
        help="A loopback address only (127.0.0.1, ::1): the viewer has no login yet.",
    ),
    "viewer.port": dict(
        label="Port",
        kind="int",
        min=1,
        max=65535,
        applies="restart",
        help="Another port when 8765 is taken; serve --port overrides it for one run.",
    ),
    "viewer.read_memory_mb": dict(
        label="Memory for reading the archive",
        kind="int",
        min=0,
        max=65536,
        unit="MB",
        applies="restart",
        help="Pages read the archive through connections kept open, each database file mapped into memory up to "
        "this much: what was read once is read again from memory (Windows' file cache, given up when another "
        "program needs it). 0: read from the files each time.",
    ),
    "viewer.name": dict(
        label="Opened as",
        kind="text",
        placeholder="localhost",
        applies="restart",
        help="The address the browser opens. A name, not a number: passkeys need one. Any name that "
        "points at this PC (e.g. kept.localhost) works.",
    ),
    "viewer.styles": dict(
        label="Your own look",
        kind="styles",
        applies="now",
        presets=STYLE_PRESETS,
        help="CSS of your own, each rule for what its selector finds: a card's link previews, the previews of one "
        "site, a module's part (each part of a card is [data-part=\"its kind\"]). Applied after kept's own on every "
        "page, at its next load; a wrong rule only changes the look. Add a typical one to start from.",
    ),
    # proxy
    "proxy.telegram": dict(
        label="Telegram through",
        kind="choice",
        choices={"none": "No proxy (direct)", "socks5": "SOCKS5", "http": "HTTP (CONNECT)", "mtproto": "MTProto proxy"},
        help="TDLib's own proxy, set before login: every connection to Telegram goes through it.",
        applies="sync",
    ),
    "proxy.telegram_host": dict(
        label="Proxy host", kind="text", placeholder="127.0.0.1", help="Name or address of the proxy.", applies="sync"
    ),
    "proxy.telegram_port": dict(
        label="Proxy port", kind="int", min=0, max=65535, unit="", help="e.g. 1080 for SOCKS5.", applies="sync"
    ),
    "proxy.telegram_user": dict(
        label="Proxy user",
        kind="text",
        advanced=True,
        help="Only if the proxy wants a login; its password goes to the vault (kept telegram proxy-secret).",
        applies="sync",
    ),
    "proxy.web": dict(
        label="Other sites through",
        kind="choice",
        choices={"none": "No proxy (direct)", "system": "This PC's (HTTPS_PROXY, Windows)", "http": "This HTTP proxy"},
        help="FxEmbed, X's video server, YouTube, the downloads and other sites kept asks; not Telegram. Direct "
        "unless you choose otherwise. This PC's: the HTTPS_PROXY variable when it is set, else Windows' proxy "
        "when it is on.",
        applies="sync",
    ),
    "proxy.web_url": dict(
        label="HTTP proxy for other sites",
        kind="text",
        placeholder="http://127.0.0.1:8118",
        help='Used when "Other sites through" is "This HTTP proxy".',
        applies="sync",
    ),
    # links
    "links.hidden_previews": dict(
        label="Previews Telegram does not show",
        kind="bool",
        help="Also ask about links in photo and video captions, and links whose preview was turned off; once each.",
        applies="sync",
    ),
    "links.articles": dict(
        label="Articles kept whole",
        kind="list",
        placeholder="telegra.ph",
        help="Sites whose pages are articles: every link to one gets its Instant View (the text, pictures and "
        "videos), even in a caption or with the preview turned off.",
        applies="sync",
    ),
    "links.x_threads": dict(
        label="X threads",
        kind="bool",
        help="Ask FxEmbed's API whether an x.com post continues in the author's "
        "replies (FxEmbed learns which posts are archived).",
        applies="sync",
    ),
    "links.x_previews": dict(
        label="Previews of liked X posts",
        kind="bool",
        help="Your X export holds a liked post as its text and link "
        "only: ask FxEmbed's API for its author, full text, pictures and videos, once each, slowly in the "
        "background, and download the files from X's file servers (D138).",
        applies="now",
    ),
    "links.x_files_via_fxembed": dict(
        label="Liked posts' files also through FxEmbed",
        kind="bool",
        help="When X's file servers refuse a picture "
        "or video, fetch FxEmbed's copy of it instead (FxEmbed then learns which file was asked for).",
        applies="now",
    ),
    "links.follow": dict(
        label="How deep links are followed",
        kind="choice",
        choices={"message": "What the message links", "previews": "Also the links in its link previews"},
        help="What kept fetches for a message (previews, articles, mirrors, linked videos): the links the message "
        "itself holds, or also those in the descriptions of its link previews (a video's description listing other "
        "videos). Never deeper: each page or video names more.",
        applies="sync",
    ),
    "links.stories": dict(
        label="Stories", kind="bool", help="Load stories shared into a chat, once each.", applies="sync"
    ),
    "links.transcripts": dict(
        label="Telegram's voice transcripts",
        kind="bool",
        help="Ask Telegram (Premium) to transcribe voice and round-video messages, once each.",
        applies="sync",
    ),
    "links.translations": dict(
        label="Translation tabs",
        kind="translations",
        help="FxEmbed translates an x.com post when a two-letter language code ends its URL: one tab per language, "
        "for the x.com links in messages and for your X posts and likes not in that language.",
        applies="sync",
    ),
    "links.mirrors": dict(
        label="Mirrors",
        kind="mirrors",
        help="For a link matching the pattern, Telegram is also asked about the mirror URL (the named groups filled "
        "in): its preview becomes a tab.",
        applies="sync",
    ),
    # sync (D079)
    "background.enabled": dict(
        label="Background work",
        kind="bool",
        help="On: kept works through what is missing by itself while nothing else runs, and "
        "queued jobs start in turn. Off: everything pauses: running jobs stop, saving "
        "their work, and wait in the queue with the rest until it is on again (Q151).",
        applies="now",
    ),
    "background.power": dict(
        label="Power",
        kind="choice",
        choices={"low": "Low power", "full": "Full power"},
        help="Full power: everything runs. Low power: reading Telegram and downloading go on, "
        "while reading pictures, transcribing and the search index (the graphics card, "
        "every core) wait for Full power; a job that is only those waits in the queue "
        "(D132).",
        applies="now",
    ),
    "background.own_jobs": dict(
        label="Jobs you start follow the power level",
        kind="bool",
        help="On: a job you start (the Jobs page, a chat's Sync, a terminal) keeps to Low "
        "power too. Off: your own jobs always run at full power.",
        applies="now",
    ),
    "background.after_idle_minutes": dict(
        label="Start after",
        kind="int",
        min=1,
        max=1440,
        unit="minutes idle",
        help="Once no job you started has run for this long.",
        applies="now",
    ),
    "background.again_minutes": dict(
        label="Look for work every",
        kind="int",
        min=1,
        max=1440,
        unit="minutes",
        help="How often kept checks whether it can run (nothing else running) and what "
        "is missing. Each look counts what the archive lacks (seconds of the "
        "processor, at low priority): raise it if that is too often.",
        applies="now",
    ),
    "background.downloads": dict(
        label="Files and history",
        kind="bool",
        help="An incremental sync of each chat with files to download or history to read "
        "(its files download while it reads).",
        applies="now",
    ),
    "background.links": dict(label="Links never asked about", kind="bool", help="Capture them.", applies="now"),
    "background.offline": dict(
        label="Offline steps",
        kind="bool",
        help="Text in pictures, transcripts, the search index (as their own settings allow).",
        applies="now",
    ),
    "background.sync_every_hours": dict(
        label="New messages: check each chat every",
        kind="int",
        min=0,
        max=24 * 31,
        unit="hours",
        help="An incremental sync of each archived chat no sync has checked for this "
        "long: new messages, edits, deletions. It starts even while another job runs, "
        "once that job is done reading Telegram. 0: never.",
        applies="now",
    ),
    "background.tracks_together": dict(
        label="Messages, links and files at once",
        kind="bool",
        help="On: the background run reads new messages, captures links and downloads "
        "files at the same time, each chat by one of them at a time; new messages are "
        "still read every hour. Off: one after another, every chat's messages, then "
        "links, then files.",
        applies="now",
    ),
    "background.card_turn_minutes": dict(
        label="Each model keeps the graphics card for",
        kind="int",
        min=1,
        max=24 * 60,
        unit="minutes",
        help="The card holds one model at a time, and loading another takes seconds. A "
        "model at work (reading pictures, the search index, transcripts) keeps it this "
        "long while others wait, then the next takes over; one that runs out of work "
        "hands it over at once.",
        applies="now",
    ),
    "secrets.forget_after_hours": dict(
        label="Locks itself after",
        kind="int",
        min=0,
        max=8760,
        unit="hours unused",
        help="Unused this long, the store forgets its key and locks; unlock it again from the tray, the 🔒 button or "
        "the menu. Long enough for a night of background work (24 hours). 0: it locks only when kept stops or "
        "you press Lock.",
        applies="now",
    ),
    "sync.reread_days": dict(
        label="Read again",
        kind="int",
        min=0,
        max=3650,
        unit="days",
        help="An incremental sync reads the new messages, then these last days again for edits and deletions, and "
        "stops where an earlier run had read. 0: only the new messages.",
        applies="sync",
    ),
    # duplicates
    "duplicates.picture_join_distance": dict(
        label="Same picture within",
        kind="int",
        min=-1,
        max=16,
        unit="bits of 64",
        help="Pictures this close join as copies; 0: identical previews only; -1: never by the picture.",
        applies="now",
    ),
    "duplicates.picture_similar_distance": dict(
        label="Similar picture within",
        kind="int",
        min=0,
        max=32,
        unit="bits of 64",
        help='Up to this: marked "similar to #N?" for a look, not joined.',
        applies="now",
    ),
    "duplicates.picture_aspect_tolerance": dict(
        label="Shape tolerance",
        kind="float",
        min=0,
        max=0.5,
        step=0.01,
        unit="share",
        help="Copies must have the same shape within this share of their sides.",
        applies="now",
    ),
    "duplicates.forwards_within_minutes": dict(
        label="Forwards one by one within",
        kind="int",
        min=0,
        max=1440,
        unit="minutes",
        help="Neighbouring forwards from the same source join when forwarded this close, and first posted this close. "
        "0: only forwards sent at once.",
        applies="now",
    ),
    "duplicates.reply_join_minutes": dict(
        label="A reply joins its message after",
        kind="int",
        min=0,
        max=100000,
        unit="minutes",
        help="A reply stands with the message it answers when that was sent this long before it, or the messages "
        'below apart; closer, it stays in its place in the conversation, its "reply to" a link. 0 with 0 messages: '
        "every reply joins.",
        applies="now",
    ),
    "duplicates.reply_join_messages": dict(
        label="... or after",
        kind="int",
        min=0,
        max=100000,
        unit="messages between them",
        help="A reply stands with the message it answers when this many messages are between them, or the minutes "
        "above have passed.",
        applies="now",
    ),
    "duplicates.forwards_at_original": dict(
        label="Forwards at their original's time",
        kind="bool",
        help="A forwarded message stands where its original was first posted: copies forwarded apart meet, and a "
        "batch reads in its original's order. Its card still says when it was forwarded. A chat can turn it off "
        "in its own settings.",
        applies="now",
    ),
    "duplicates.forwards_max_days": dict(
        label="Move a forward back at most",
        kind="int",
        min=0,
        max=36500,
        unit="days",
        help="A forward made longer than this after its original stays where it was forwarded. 0: no limit.",
        applies="now",
    ),
    # media
    "media.inline_max_bytes": dict(
        label="Keep inside the archive up to",
        kind="bytes",
        min=0,
        max=256 * MB,
        unit="KB",
        scale=1024,
        help="Smaller files go inside the archive (media.sqlite), bigger ones beside it in media\\files.",
        applies="sync",
    ),
    "media.always_external_extensions": dict(
        label="Always as files: extensions",
        kind="list",
        advanced=True,
        placeholder=".mp4, .mov",
        help="Whatever their size.",
        applies="sync",
    ),
    "media.always_external_mime_prefixes": dict(
        label="Always as files: types",
        kind="list",
        advanced=True,
        placeholder="video/",
        help="MIME types starting with these.",
        applies="sync",
    ),
    # media on another disk (D256)
    "media.elsewhere": dict(
        label="Stored files on another disk",
        kind="text",
        placeholder="\\\\nas\\kept",
        help="A folder on a NAS or another drive. The files stored beside the archive move there one at a time, each "
        "checked before this PC's copy goes; kept works on meanwhile, and while the folder is away (another network) "
        "it waits. Emptied, they move back. Data and models has the guide to setting it up.",
        applies="now",
    ),
    "media.elsewhere_files": dict(
        label="Which files move",
        kind="choice",
        choices={"all": "Every file beside the archive", "bigger": "Files over a size", "videos": "Videos only"},
        help="The small files inside the archive stay on this PC, readable anywhere.",
        applies="now",
    ),
    "media.elsewhere_bigger_mb": dict(
        label="Over this size",
        kind="int",
        min=0,
        max=100000,
        unit="MB",
        help='With "Files over a size": the smaller ones stay here.',
        applies="now",
    ),
    "media.elsewhere_downloads": dict(
        label="New downloads",
        kind="choice",
        choices={"here": "Land on this PC, moved later", "there": "Straight to the other disk while it answers"},
        help="Landing here, a download never waits for the network; the move takes it later.",
        applies="now",
    ),
    "media.elsewhere_after_steps": dict(
        label="Move a file once its steps are done",
        kind="bool",
        help="A file waits on this PC while a step still has work for it (text in pictures, transcripts, faces, "
        "search by meaning): a step reading it on the other disk reads it over the network, a video whole. Off: "
        "every file moves at once.",
        applies="now",
    ),
    "media.elsewhere_max_mbps": dict(
        label="Moving speed at most",
        kind="int",
        min=0,
        max=10000,
        unit="MB/s",
        advanced=True,
        help="So the move leaves room on a slow network. 0: no limit.",
        applies="now",
    ),
    "media.ssh_host": dict(
        label="Check copies on the other disk over SSH: host",
        kind="text",
        advanced=True,
        placeholder="kept-nas",
        help="The host as ~/.ssh/config names it: each copy's SHA-256 is worked out there and only the hash comes "
        "back. Empty: each copy is read back and checked here (slower on Wi-Fi).",
        applies="now",
    ),
    "media.ssh_folder": dict(
        label="The folder as the other disk sees it",
        kind="text",
        advanced=True,
        placeholder="/volume1/kept",
        help="The same folder, as the NAS names it over SSH.",
        applies="now",
    ),
    "media.ssh_client": dict(
        label="SSH program",
        kind="text",
        advanced=True,
        placeholder="C:\\Windows\\System32\\OpenSSH\\ssh.exe",
        help="Empty: the ssh that typing ssh starts, else Windows' own; any client does, they read the same "
        "~/.ssh. Name one here only to use another.",
        applies="now",
    ),
    # throttle
    "throttle.telegram_requests_per_second": dict(
        label="Telegram requests",
        kind="float",
        min=0.1,
        max=10,
        step=0.1,
        unit="per second",
        help="Our own requests: history pages, messages, downloads started.",
        applies="sync",
    ),
    "throttle.history_batch_size": dict(
        label="History page",
        kind="int",
        min=1,
        max=100,
        unit="messages",
        help="Telegram's maximum is 100.",
        applies="sync",
    ),
    "throttle.pause_between_batches_seconds": dict(
        label="Pause after a page", kind="float", min=0, max=60, step=0.5, unit="seconds", help="", applies="sync"
    ),
    "throttle.max_flood_wait_seconds": dict(
        label="Longest wait Telegram may ask",
        kind="int",
        min=0,
        max=86400,
        unit="seconds",
        help='Telegram says "retry after N": waited if N is at most this, else the run stops and says so.',
        applies="sync",
    ),
    "throttle.parallel_downloads": dict(
        label="Files at once",
        kind="int",
        min=1,
        max=1,
        unit="files",
        help="Only one is implemented so far (TODO).",
        applies="sync",
    ),
    "throttle.download_bytes_per_second": dict(
        label="Download speed cap",
        kind="bytes",
        min=0,
        max=1024 * MB,
        unit="MB/s",
        scale=MB,
        help="0: no cap. Telegram limits downloads too.",
        applies="sync",
    ),
    "throttle.download_chunk_bytes": dict(
        label="Download part",
        kind="bytes",
        min=MB // 4,
        max=64 * MB,
        unit="MB",
        scale=MB,
        help="Files are fetched in parts of this size to hold the cap.",
        applies="sync",
    ),
    "throttle.pause_between_files_seconds": dict(
        label="Pause between files", kind="float", min=0, max=60, step=0.5, unit="seconds", help="", applies="sync"
    ),
    "throttle.max_download_bytes_per_run": dict(
        label="Download budget per run",
        kind="bytes",
        min=0,
        max=1 << 40,
        unit="MB",
        scale=MB,
        help="The run stops downloading after this much; 0: no budget.",
        applies="sync",
    ),
    "throttle.min_free_gb": dict(
        label="Keep free on the data folder's disk",
        kind="int",
        min=0,
        max=10000,
        unit="GB",
        help="Telegram's files, X's pictures and videos, linked videos and models wait while less than this would be "
        "left free, and come once space is freed; 0: no floor.",
        applies="sync",
    ),
    "throttle.web_min_delay_seconds": dict(
        label="Between requests to one outside site",
        kind="float",
        min=0,
        max=120,
        step=0.5,
        unit="seconds",
        help="FxEmbed, X's video server.",
        applies="sync",
    ),
    # logging
    "logging.level": dict(
        label="Log file",
        kind="choice",
        choices={level: level for level in LOG_LEVELS},
        help="logs/kept.log.",
        applies="restart",
    ),
    "logging.console_level": dict(
        label="Terminal",
        kind="choice",
        choices={level: level for level in LOG_LEVELS},
        help="Progress and events of sync and other commands.",
        applies="restart",
    ),
    "logging.viewer_console_level": dict(
        label="Viewer's terminal",
        kind="choice",
        choices={level: level for level in LOG_LEVELS},
        help="TRACE also shows every page and file request.",
        applies="restart",
    ),
    "logging.payloads": dict(
        label="Full TDLib payloads",
        kind="bool",
        help="Logs message content too (secrets still masked). For debugging only.",
        applies="restart",
    ),
    "logging.tdlib_verbosity": dict(
        label="TDLib's own log",
        kind="int",
        min=0,
        max=5,
        unit="level",
        help="logs/tdlib.log: 1 errors, 2 warnings, 3 info, 4+ debug (very large).",
        applies="restart",
    ),
    "logging.max_file_mb": dict(
        label="New log file at", kind="int", min=0, max=1024, unit="MB", help="0: one growing file.", applies="restart"
    ),
    "logging.keep_files": dict(
        label="Old log files kept", kind="int", min=0, max=100, unit="files", help="", applies="restart"
    ),
}

APPLIES = {"sync": "next sync", "now": "applies now", "restart": "after a restart"}


_sections, _declared = _published()
SECTIONS = {**_sections, **SECTIONS}  # the modules' sections first (Transcripts, Text in pictures, Search...)
SETTINGS = {**_declared, **SETTINGS}


def dataclass_names() -> list[str]:
    """Every setting the code has, as 'section.field' (a test checks each is declared above)."""
    defaults = settings_file.Settings()
    sections = [s.name for s in fields(defaults) if s.name != "sections"] + list(defaults.sections)  # core, modules
    return [f"{section}.{f.name}" for section in sections for f in fields(getattr(defaults, section))]


def _plain(value: Any) -> Any:
    """A setting's value as JSON can hold it (tuples as lists, rules as dicts)."""
    if isinstance(value, tuple):
        return [_plain(v) for v in value]
    if hasattr(value, "__dataclass_fields__"):
        return asdict(value)
    return value


def value_of(current: settings_file.Settings, name: str) -> Any:
    section, _, key = name.partition(".")
    return _plain(getattr(getattr(current, section), key))


# ---- validating and keeping a change ----


class Invalid(ValueError):
    """A value the page cannot take, with the reason in words."""


def _check(name: str, value: Any) -> Any:
    """The value in the shape its declaration asks for, or Invalid."""
    spec = SETTINGS.get(name)
    if spec is None:
        raise Invalid(f"no setting {name!r}")
    kind = spec["kind"]
    if kind == "bool":
        if not isinstance(value, bool):
            raise Invalid("on or off")
        return value
    if kind in ("int", "bytes", "gpu"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
            raise Invalid("a whole number")
        value = int(value)
    if kind == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise Invalid("a number")
        value = float(value)
    if kind in ("int", "bytes", "float"):
        if "min" in spec and value < spec["min"] or "max" in spec and value > spec["max"]:
            scale = spec.get("scale", 1)
            raise Invalid(f"between {spec['min'] / scale:g} and {spec['max'] / scale:g} {spec.get('unit', '')}".strip())
        return value
    if kind == "gpu":
        if value < -1:
            raise Invalid("a device number, or automatic")
        return value
    if kind == "choice":
        if value not in spec["choices"]:
            raise Invalid("one of " + ", ".join(spec["choices"]))
        return value
    if kind == "text":
        if not isinstance(value, str):
            raise Invalid("text")
        return value.strip()
    if kind == "prompt":
        if not isinstance(value, str) or not value.strip():
            raise Invalid("a question (Reset brings back the built-in one)")
        return value.strip()
    if kind in ("list", "order"):
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            raise Invalid("a list of words")
        value = [v.strip() for v in value]
        if kind == "order" and any(v not in spec["options"] for v in value):
            raise Invalid("only " + ", ".join(spec["options"]))
        return list(dict.fromkeys(value))
    if kind == "mirrors":
        if not isinstance(value, list):
            raise Invalid("a list of rules")
        rules = []
        for rule in value:
            if not isinstance(rule, dict) or not all(str(rule.get(k, "")).strip() for k in ("name", "match", "mirror")):
                raise Invalid("each rule needs a name, a pattern and a mirror")
            import re

            try:
                re.compile(rule["match"])
            except re.error as e:
                raise Invalid(f"pattern of {rule['name']!r}: {e}") from None
            rules.append(
                {
                    "name": rule["name"].strip(),
                    "match": rule["match"].strip(),
                    "mirror": rule["mirror"].strip(),
                    "refresh_original": bool(rule.get("refresh_original")),
                }
            )
        return rules
    if kind == "styles":
        if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
            raise Invalid("a list of rules")
        rules = []
        for rule in value:
            name, selector, css = (str(rule.get(k) or "").strip() for k in ("name", "selector", "css"))
            if not selector or not css:
                raise Invalid(f"{name or 'a rule'}: a selector and its CSS")
            if len(css) > MAX_STYLE or "<" in selector + css:
                raise Invalid(f"{name or selector}: CSS of at most {MAX_STYLE:,} characters, with no <")
            if css.count("{") != css.count("}") or any(c in selector for c in "{};"):
                raise Invalid(f"{name or selector}: its braces do not pair")
            rules.append({"name": name or selector, "selector": selector, "css": css, "on": bool(rule.get("on", True))})
        return rules
    if kind == "translations":
        if not isinstance(value, list) or not all(
            isinstance(t, dict) and len(str(t.get("language", "")).strip()) == 2 for t in value
        ):
            raise Invalid("each translation needs a two-letter language code")
        return [
            {"language": t["language"].strip().lower(), "label": str(t.get("label") or t["language"]).strip()}
            for t in value
        ]
    raise Invalid(f"unknown kind {kind}")


def change(
    db: sqlite3.Connection, name: str, value: Any, reset: bool = False, how: str = "settings page"
) -> dict[str, Any]:
    """Validate and keep one change made in the page (or put the lower layers back with reset). The caller commits.
    Returns the setting's new state for the page."""
    if name not in SETTINGS:
        raise Invalid(f"no setting {name!r}")
    if not reset:
        check = SETTINGS[name].get("check")  # a module's own, with the archive: (db, value) -> value or Invalid
        value = check(db, value) if callable(check) else _check(name, value)
        others = {n: v for n, (v, _) in settings_file.page_changes(db).items()}
        try:  # every value together, as the program will read them
            settings_file.parse(settings_file.merged(settings_file.file_values(), {**others, name: value}))
        except (ValueError, TypeError, KeyError) as e:
            raise Invalid(str(e) or type(e).__name__) from None
    db.execute(
        "INSERT INTO overlay_settings (name, value, set_at, how) VALUES (?, ?, ?, ?)",
        (
            name,
            None if reset else json.dumps(value, ensure_ascii=False),
            datetime.now(UTC).isoformat(timespec="seconds"),
            how,
        ),
    )
    return state(db, name)


def state(db: sqlite3.Connection, name: str) -> dict[str, Any]:
    """A setting as the page shows it: the value in force, its default, the file's value, where it comes from."""
    changes = settings_file.page_changes(db)
    file_data = settings_file.file_values()
    current = settings_file.parse(settings_file.merged(file_data, {n: v for n, (v, _) in changes.items()}))
    section, _, key = name.partition(".")
    in_file = isinstance(file_data.get(section), dict) and key in file_data[section]
    which = ""  # the last file of the chain that sets it (Q83)
    for label, layer in settings_file.file_layers():
        if isinstance(layer.get(section), dict) and key in layer[section]:
            which = label
    if name in changes:
        source, when = "page", changes[name][1]
    elif in_file:
        source, when = "file", ""
    else:
        source, when = "default", ""
    return {
        "name": name,
        "value": value_of(current, name),
        "default": value_of(settings_file.Settings(), name),
        "source": source,
        "set_at": when,
        "in_file": in_file,
        "file": which,
    }


# ---- the machine: what the settings depend on ----


def health() -> list[dict[str, Any]]:
    """What is installed and found, for the page's health panel: what, state (ok|warn|off), detail, and for a
    problem with a known fix, `where` to run its `commands`."""
    from concurrent.futures import ThreadPoolExecutor

    current = settings_file.load()
    checks = [*registry.contributions(HEALTH), lambda rules: [_proxy_health(rules.proxy)]]

    def run(check: Any) -> list[dict[str, Any]]:  # one check's failure is its row, never the panel's (bug pattern 1)
        try:
            return check(current)
        except Exception as e:
            log.exception("health: a check failed")
            return [
                {"what": getattr(check, "__module__", "a check"), "state": "warn", "detail": f"the check failed: {e}"}
            ]

    # at once, in the build's order: the page waits for the slowest (the proxy's network answer, the vectors' count,
    # each about 0.3 s), not for their sum (87-SLOW-PLACES); every check's wait has its own end (5 s, 30 s)
    with ThreadPoolExecutor(max_workers=len(checks), thread_name_prefix="health") as pool:
        found = [row for rows in pool.map(run, checks) for row in rows]
    for label, file in (("program", settings_file.PROGRAM_FILE), ("data", settings_file.SETTINGS_FILE)):
        found.append(
            {
                "what": FILE_NAMES[label],
                "state": "ok" if file.exists() else "off",
                "detail": f"{file}: read under the page's changes"
                if file.exists()
                else f"{file}: not present (optional)",
            }
        )
    return found


def _proxy_health(rules: settings_file.ProxySettings) -> dict[str, Any]:
    """Whether Telegram is reachable the way the settings say (a TCP connection to a Telegram data centre, through
    the proxy if one is set; no data sent). A proxy with a login is only checked for an answer: its password is in
    the vault, opened by the sync."""
    from kept.core import proxy

    what = "Telegram connection"
    try:
        if rules.telegram != "none" and rules.telegram_user:
            import socket

            with socket.create_connection((rules.telegram_host, rules.telegram_port), 5):
                return {
                    "what": what,
                    "state": "ok",
                    "detail": f"{proxy.describe(rules)} answers (its login is checked by the sync)",
                }
        return {"what": what, "state": "ok", "detail": proxy.check_telegram(rules)}
    except (OSError, ValueError) as e:
        return {"what": what, "state": "warn", "detail": f"{proxy.describe(rules)}: {e}"}


def mirror_test(url: str) -> list[dict[str, str]]:
    """The mirror URLs the current rules make of a link (the page's tester)."""
    rules = settings_file.load().links.mirrors
    return [{"rule": rule.name, "mirror": mirror} for rule, mirror in urls.mirrors_of(urls.clean_url(url), rules)]


def known_mirrors() -> list[dict[str, Any]]:
    """The mirror services kept knows, for the page's catalog: each rule, what it gives, and whether it worked when
    last tried (D088)."""
    return [
        {
            "name": k.rule.name,
            "match": k.rule.match,
            "mirror": k.rule.mirror,
            "refresh_original": k.rule.refresh_original,
            "site": k.site,
            "gives": k.gives,
            "works": k.works,
            "checked": k.checked,
        }
        for k in settings_file.KNOWN_MIRRORS
    ]
