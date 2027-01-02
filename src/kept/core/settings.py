"""User settings, in layers (Q45, Q83): the defaults here < settings.toml beside the program (the repo, or the app's
folder) < settings.toml in the data folder's backup/ < the changes made in the settings page (`overlay_settings` in
the archive: the newest row per name wins, a NULL value puts the lower layers back). Every file may hold every
setting; [data] folder (where the data is) counts only in the program's. The files are only ever read by kept.
core/catalog.py describes each setting for the page and the command line (D158).

No secrets ever go here: those live in the secret store (vault.py).
"""

import json
import re
import sqlite3
import tomllib
from dataclasses import dataclass, field, fields
from typing import Any

from kept.core import config, registry

PROGRAM_FILE = config.program_settings_file()  # first: beside the program (Q83)
SETTINGS_FILE = config.shared_crucial_dir() / "settings.toml"  # then the data's; the page's changes on top (archive)


@dataclass(frozen=True)
class MediaSettings:
    # A file is kept inside SQLite only if it is at most this big AND not of an always-external type (D013).
    inline_max_bytes: int = 256 * 1024
    always_external_extensions: tuple[str, ...] = (
        ".mp4",
        ".m4v",
        ".mov",
        ".webm",
        ".mkv",
        ".avi",
        ".3gp",
        ".mpg",
        ".mpeg",
        ".wmv",
        ".flv",
    )
    always_external_mime_prefixes: tuple[str, ...] = ("video/",)
    # Stored files on another disk (D256): a folder (\\NAS\kept, D:\kept-files), "" for none; the files beside the
    # database move there one checked file at a time (steps/elsewhere.py); emptied, they move back
    elsewhere: str = ""
    elsewhere_files: str = "all"  # which move (Q308): "all", "bigger" (over elsewhere_bigger_mb), "videos"
    elsewhere_bigger_mb: int = 10
    elsewhere_downloads: str = "here"  # Q306: "here", moved later; "there", straight there while it answers
    elsewhere_max_mbps: int = 0  # the move's speed cap in MB a second, 0 for none
    # a file moves only once no step has work for it (text in pictures, transcripts, faces, vectors): a step reading it
    # on the other disk would read it over the network
    elsewhere_after_steps: bool = True
    # the check of a copy on the other disk itself (Q309): its SHA-256 worked out there over SSH; else read back
    ssh_client: str = ""  # the ssh program; "" for Windows' own (System32\OpenSSH\ssh.exe) when it is there
    ssh_host: str = ""  # as ~/.ssh/config names it (kept-nas); "" for no SSH check
    ssh_folder: str = ""  # the folder as the other machine sees it (/volume1/kept)


ELSEWHERE_FILES = ("all", "bigger", "videos")
ELSEWHERE_DOWNLOADS = ("here", "there")


def _one_of(value: object, allowed: tuple[str, ...], default: str) -> str:
    """A choice setting's value when it is one of `allowed`, else the default."""
    return str(value) if str(value) in allowed else default


@dataclass(frozen=True)
class LoggingSettings:
    level: str = "DEBUG"  # logs/kept.log
    console_level: str = "INFO"  # the terminal: progress and events (DEBUG shows every request)
    viewer_console_level: str = "DEBUG"  # the viewer's terminal: your actions, problems; "TRACE": every request
    payloads: bool = False  # also log full TDLib requests/answers/updates (secrets masked, content included)
    tdlib_verbosity: int = 2  # logs/tdlib.log: 1 errors, 2 warnings, 3 info, 4+ debug (very large)
    max_file_mb: int = 20  # logs/kept.log starts a new file at this size; 0: never (one growing file)
    keep_files: int = 5  # older files kept: kept.log.1 … .N


@dataclass(frozen=True)
class ThrottleSettings:
    telegram_requests_per_second: float = 1.0  # our own requests (history pages, getMessage, downloads started)
    history_batch_size: int = 50  # messages per getChatHistory page (Telegram's maximum is 100)
    pause_between_batches_seconds: float = 1.0  # extra pause after each history page
    max_flood_wait_seconds: int = 600  # Telegram says "retry after N": wait if N <= this, else stop and report
    parallel_downloads: int = 1  # files downloading at once (only 1 is implemented so far: TODO)
    download_bytes_per_second: int = 1 << 20  # average download speed cap (0 = unlimited)
    download_chunk_bytes: int = 1 << 20  # files are fetched in parts of this size to hold the cap
    pause_between_files_seconds: float = 1.0
    max_download_bytes_per_run: int = 0  # stop downloading after this much in one run (0 = no limit)
    min_free_gb: int = 50  # downloads wait while the data folder's disk has less free (core/space.py, Q294; 0: none)
    web_min_delay_seconds: float = 3.0  # between two requests to the same outside site (FxTwitter, pages)


@dataclass(frozen=True)
class StyleRule:
    """A rule of the user's own look (Q317, Q318): CSS for whatever a selector finds on the pages, a card's part
    mostly (a link preview, a site's previews, a module's part)."""

    name: str  # what it is for, in the user's words
    selector: str  # a CSS selector: `.link-preview[data-site="Example"] .lp-media`
    css: str  # its declarations; nested rules with & allowed
    on: bool = True


@dataclass(frozen=True)
class MirrorRule:
    """A link pattern and the mirror ("preview generator") to ask Telegram about instead."""

    name: str  # shown in the viewer, e.g. "FixupX"
    match: str  # regular expression with named groups, matched from the start of the URL
    mirror: str  # template filled with the named groups, e.g. "https://fixupx.com/{user}/status/{id}"
    refresh_original: bool = False  # also capture Telegram's current preview of the original link


DEFAULT_MIRRORS = (
    # x.com and the other front-ends and previewers of a post (not fxtwitter/fixupx: that is FixupX already)
    MirrorRule(
        "FixupX",
        r"https?://(?:www\.|mobile\.)?(?:(?:x|twitter|vxtwitter|fixvx|twittpr|xcancel)\.com|nitter\.net)"
        r"/(?P<user>[A-Za-z0-9_]{1,30})/status/(?P<id>\d+)",
        "https://fixupx.com/{user}/status/{id}",
        refresh_original=True,
    ),
    # Instagram posts and reels (Q97, Q101, D086): Instagram does not answer Telegram; uuinstagram.com (InstaFix)
    # gives the video or the full picture with the title and caption (vxinstagram gave Telegram nothing, 2026-12-16).
    # Instagram links only; the query (a share tag) dropped.
    MirrorRule(
        "InstaFix",
        r"https?://(?:www\.|m\.)?(?:instagram|ddinstagram|kkinstagram)\.com"
        r"/(?P<path>(?:[A-Za-z0-9_.]{1,30}/)?(?:p|reels?|tv)/[A-Za-z0-9_-]+)",
        "https://uuinstagram.com/{path}/",
    ),
    # Thread Reader pages unroll an X thread (D097): Telegram's preview of one holds only the start of its first post.
    # The post itself, by its number on FixupX (it answers /i/status/<id>, checked 2026-12-16); the whole thread
    # comes from FxEmbed's API (x_threads: threads.post_id reads the number from the page's address too).
    MirrorRule(
        "Thread Reader to X",
        r"https?://(?:www\.)?threadreaderapp\.com/thread/(?P<id>\d{2,20})",
        "https://fixupx.com/i/status/{id}",
    ),
    # The Thread Reader page itself, whole, as an Instant View built with our own template on Telegram's platform
    # (D098, resources/instant-view): it keeps the thread after the author deletes the posts on X.
    MirrorRule(
        "Thread Reader Instant View",
        r"https?://(?:www\.)?threadreaderapp\.com/thread/(?P<id>\d{2,20})",
        "https://t.me/iv?url=https%3A%2F%2Fthreadreaderapp.com%2Fthread%2F{id}.html&rhash=18b43263d5276e",
    ),
)

_INSTAGRAM_POST = r"/(?P<path>(?:[A-Za-z0-9_.]{1,30}/)?(?:p|reels?|tv)/[A-Za-z0-9_-]+)"
_INSTAGRAM = r"https?://(?:www\.|m\.)?(?:instagram|ddinstagram|kkinstagram)\.com" + _INSTAGRAM_POST


@dataclass(frozen=True)
class KnownMirror:
    """A mirror service as the settings page lists it: what Telegram's preview of it gives, and when that was seen
    (specs 60-research/10-TELEGRAM-API). `works` False: listed so nobody tries it again, never offered to add."""

    rule: MirrorRule
    site: str  # the links it is for: "Instagram"
    gives: str  # what Telegram's preview of it carries
    works: bool | None  # True: checked and works; False: checked, nothing; None: not tried yet
    checked: str = ""  # the day it was tried ("" when never)


KNOWN_MIRRORS = (
    KnownMirror(
        DEFAULT_MIRRORS[0],
        "X (Twitter)",
        "the post's video or pictures and its text (FxEmbed); translation tabs",
        True,
        "2026-12-14",
    ),
    KnownMirror(
        MirrorRule(
            "FixupX direct",
            r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com"
            r"/(?P<user>[A-Za-z0-9_]{1,30})/status/(?P<id>\d+)",
            "https://d.fixupx.com/{user}/status/{id}",
        ),
        "X (Twitter)",
        "the media file itself instead of an embed page (its quality is not documented)",
        None,
    ),
    KnownMirror(
        DEFAULT_MIRRORS[1],
        "Instagram",
        "the reel's video, or the post's full picture, with the title and caption",
        True,
        "2026-12-16",
    ),
    KnownMirror(
        DEFAULT_MIRRORS[2],
        "Thread Reader (X threads)",
        "the thread's first post with its pictures or video (FixupX); the whole thread comes from FxEmbed's API",
        True,
        "2026-12-16",
    ),
    KnownMirror(
        DEFAULT_MIRRORS[3],
        "Thread Reader (X threads)",
        "the Thread Reader page whole as an Instant View "
        "(our template): every post with its pictures and videos, kept after the author deletes them",
        True,
        "2026-12-16",
    ),
    KnownMirror(
        MirrorRule("kkinstagram", _INSTAGRAM, "https://kkinstagram.com/{path}/"),
        "Instagram",
        "the same video, or the picture; no text",
        True,
        "2026-12-16",
    ),
    KnownMirror(
        MirrorRule("vxinstagram", _INSTAGRAM, "https://vxinstagram.com/{path}/"),
        "Instagram",
        "nothing: Telegram answers Not Found",
        False,
        "2026-12-16",
    ),
    KnownMirror(
        MirrorRule("instagramez", _INSTAGRAM, "https://instagramez.com/{path}/"),
        "Instagram",
        "nothing: Telegram answers Not Found",
        False,
        "2026-12-16",
    ),
    KnownMirror(
        MirrorRule("ddinstagram", _INSTAGRAM, "https://ddinstagram.com/{path}/"),
        "Instagram",
        "nothing: the site does not answer (Telegram gives up after two minutes)",
        False,
        "2026-12-16",
    ),
    KnownMirror(
        MirrorRule(
            "vxtiktok", r"https?://(?:www\.)?tiktok\.com/(?P<path>@[^/]+/video/\d+)", "https://vxtiktok.com/{path}"
        ),
        "TikTok",
        "the video, by its description",
        None,
    ),
    KnownMirror(
        MirrorRule("rxddit", r"https?://(?:www\.|old\.)?reddit\.com/(?P<path>r/[^?#]+)", "https://rxddit.com/{path}"),
        "Reddit",
        "the post's media and text, by its description",
        None,
    ),
    KnownMirror(
        MirrorRule(
            "FxBsky", r"https?://bsky\.app/(?P<path>profile/[^/]+/post/[A-Za-z0-9]+)", "https://fxbsky.app/{path}"
        ),
        "Bluesky",
        "the post's media and text, by its description",
        None,
    ),
)


@dataclass(frozen=True)
class Translation:
    """FxEmbed translates a post when a two-letter language code ends its URL (fixupx.com/…/status/1/ru)."""

    language: str  # ISO 639-1, e.g. "ru"
    label: str  # the tab's name in the viewer, e.g. "🇷🇺 Russian"


DEFAULT_TRANSLATIONS = (Translation("ru", "🇷🇺 Russian"),)


@dataclass(frozen=True)
class ProxySettings:
    """Proxies (proxy.py, D058). A password or an MTProto secret lives in the vault, never here."""

    telegram: str = "none"  # none (direct) | socks5 | http (CONNECT) | mtproto
    telegram_host: str = ""
    telegram_port: int = 0
    telegram_user: str = ""  # SOCKS5 / HTTP login name, if the proxy wants one
    # our requests to outside sites: none (direct) | system (Windows / HTTPS_PROXY) | http. Direct unless set here
    # (D203, the user: "i assumed it should not if not configured explicitly"): HTTPS_PROXY was followed unasked
    web: str = "none"
    web_url: str = ""  # web = http: e.g. http://127.0.0.1:8118


@dataclass(frozen=True)
class LinkSettings:
    mirrors: tuple[MirrorRule, ...] = DEFAULT_MIRRORS
    translations: tuple[Translation, ...] = DEFAULT_TRANSLATIONS
    # Also ask Telegram about links whose preview Telegram does not show (in a photo or video caption, or turned off
    # by the sender): once per link, an answer of none is not asked again (Q39)
    hidden_previews: bool = True
    transcripts: bool = True  # ask Telegram (Premium) to transcribe voice and round-video messages, once each
    stories: bool = True  # load the stories shared into a chat (getStory), once each
    # X threads through FxEmbed's API (threads.py): the one direct request to an outside site; once per post
    x_threads: bool = True  # spaced by throttle.web_min_delay_seconds; a busy answer ends them for the run
    # Liked X posts previewed through FxEmbed's API, their files from X's file servers (D138: sources/x/previews.py)
    x_previews: bool = True
    x_files_via_fxembed: bool = False  # also FxEmbed's copy of a file X's servers refuse (Q157)
    # Sites whose pages are articles kept whole (D117): every link to one gets its Instant View (text, pictures,
    # videos), whatever the message shows; telegra.ph is Telegram's own, so asking tells no one else
    articles: tuple[str, ...] = ("telegra.ph",)
    # How deep links are followed (D255): "message", what the message links; "previews", also the links in its link
    # previews' descriptions. Never deeper: each fetched page or video names more
    follow: str = "message"


FOLLOW = ("message", "previews")


@dataclass(frozen=True)
class DuplicateSettings:
    picture_join_distance: int = 2  # bits of 64: pictures this close join as copies (0: identical previews)
    picture_similar_distance: int = 6  # up to this: marked "similar picture?" for a look, not joined
    picture_aspect_tolerance: float = 0.05  # copies must have the same shape, within this share
    forwards_within_minutes: int = 5  # forwards one by one from one source join this close (D107); 0: never
    forwards_at_original: bool = True  # a forward stands at its original's time (D165, Q175)
    forwards_max_days: int = 0  # ... when forwarded at most this many days after it; 0: no limit (Q176)
    # a reply joins the message it answers only when that is far back (Q321 "a"): this many minutes, or this many
    # messages between them; a reply close by stays in its place, its "reply to" a link (0 and 0: every reply joins)
    reply_join_minutes: int = 60
    reply_join_messages: int = 20


LOOPBACK = re.compile(r"^(127\.\d{1,3}\.\d{1,3}\.\d{1,3}|::1|localhost)$")


@dataclass(frozen=True)
class ViewerSettings:
    """How the viewer is reached (Q83). On this PC only until it has a login (50-DEPLOYMENT)."""

    host: str = "127.0.0.1"  # the address it listens on: a loopback one
    port: int = 8765
    name: str = "localhost"  # the address the browser opens (passkeys need a name, not a number: D070)
    read_memory_mb: int = 2048  # reading the archive: each database file mapped up to this much (D166)
    styles: tuple[StyleRule, ...] = ()  # the user's own look (Q317): applied after kept's on every page

    def url(self) -> str:
        return f"http://{self.name}:{self.port}"


@dataclass(frozen=True)
class SyncSettings:
    """How much of a chat a sync reads (D079)."""

    reread_days: int = 7  # incremental: the last days read again (edits, deletions) below what was read before


@dataclass(frozen=True)
class SecretsSettings:
    """The secret store (D063, D146)."""

    forget_after_hours: int = 24  # unused this long, it forgets its key (locks); 0: only kept stopping or Lock does


@dataclass(frozen=True)
class BackgroundSettings:
    """What kept does by itself while serve runs and nothing else does (D106): the archive mends itself over time."""

    enabled: bool = True
    after_idle_minutes: int = 5  # starts once no job has run for this long
    again_minutes: int = 1  # "can it run?": after a background run of its own, the next this long after
    downloads: bool = True  # files to download and history to read: an incremental sync of the chats having them
    links: bool = True  # links never asked about
    offline: bool = True  # text in pictures, transcripts, the search index
    sync_every_hours: int = 1  # new messages: each chat no sync has checked for this long, even beside another job
    # once Telegram is free (D193); 0: never (D134)
    card_turn_minutes: int = 60  # a model keeps the graphics card this long while it has work, if another waits (D194)
    tracks_together: bool = True  # messages, links and files at once in one session; off: one after another (D195)
    power: str = "full"  # "low": the high-power parts (pictures, transcripts, the search index) wait (D132)
    own_jobs: bool = True  # the jobs the user starts follow the power level too (Q154)


@dataclass(frozen=True, init=False)
class Settings:
    """The settings in force: the core's own sections as fields, and each module's own section in `sections`, parsed
    by the module (D101: it publishes its settings), read as an attribute all the same (`settings.ocr`).
    `Settings(ocr=...)` sets a module's section as it would a field."""

    media: MediaSettings = field(default_factory=MediaSettings)
    logging: LoggingSettings = field(default_factory=LoggingSettings)
    throttle: ThrottleSettings = field(default_factory=ThrottleSettings)
    links: LinkSettings = field(default_factory=LinkSettings)
    duplicates: DuplicateSettings = field(default_factory=DuplicateSettings)
    proxy: ProxySettings = field(default_factory=ProxySettings)
    viewer: ViewerSettings = field(default_factory=ViewerSettings)
    sync: SyncSettings = field(default_factory=SyncSettings)
    background: BackgroundSettings = field(default_factory=BackgroundSettings)
    secrets: SecretsSettings = field(default_factory=SecretsSettings)
    sections: dict[str, Any] = field(default_factory=dict)

    def __init__(self, sections: dict[str, Any] | None = None, **given: Any) -> None:
        for f in fields(self):
            if f.name == "sections":
                continue
            if f.name in given:
                object.__setattr__(self, f.name, given.pop(f.name))
                continue
            if not callable(f.default_factory):  # dataclasses' MISSING: every core section above has a factory
                raise TypeError(f"the settings section {f.name} has no default")
            object.__setattr__(self, f.name, f.default_factory())
        own = module_defaults()
        own.update(sections or {})
        unknown = set(given) - set(own)
        if unknown:
            raise TypeError(f"no such section: {', '.join(sorted(unknown))}")
        own.update(given)
        object.__setattr__(self, "sections", own)

    def __getattr__(self, name: str) -> Any:  # a module's section
        own = self.__dict__.get("sections") or {}
        if name in own:
            return own[name]
        raise AttributeError(f"no settings section {name!r}")

    __hash__ = object.__hash__

    def with_section(self, name: str, value: Any) -> "Settings":
        """A copy with one section replaced (a field of the core's, or a module's)."""
        core_values = {f.name: getattr(self, f.name) for f in fields(self) if f.name != "sections"}
        if name in core_values:
            return Settings(sections=dict(self.sections), **{**core_values, name: value})
        return Settings(sections={**self.sections, name: value}, **core_values)


# its point (D101, D218): each module's section of the settings
SECTIONS = registry.declare(registry.Point("kept.settings", registry.SettingsSection))


def module_defaults() -> dict[str, Any]:
    """Each registered module's section with its defaults (D101)."""
    return {s.key: s.defaults() for s in registry.contributions(SECTIONS) if s.defaults is not None}


def module_sections(data: dict[str, Any]) -> dict[str, Any]:
    """Each registered module's section parsed by the module from its table of the layered values."""
    return {s.key: s.parse(data.get(s.key, {})) for s in registry.contributions(SECTIONS) if s.parse is not None}


def file_layers() -> list[tuple[str, dict[str, Any]]]:
    """(which file, its values) of the chain, first to last: the program folder's settings.toml, then the data
    folder's (Q83). A file that is absent is left out; both are optional."""
    layers = []
    for label, path in (("program", PROGRAM_FILE), ("data", SETTINGS_FILE)):
        if path.exists():
            layers.append((label, tomllib.loads(path.read_text(encoding="utf-8"))))
    return layers


def file_values() -> dict[str, Any]:
    """The files' values, the data folder's over the program's ([data] is the program's alone: it names the other)."""
    values: dict[str, Any] = {}
    for _, layer in file_layers():
        for section, entries in layer.items():  # a later file's value replaces an earlier one, key by key
            if isinstance(entries, dict) and isinstance(values.get(section), dict):
                values[section] = {**values[section], **entries}
            else:
                values[section] = dict(entries) if isinstance(entries, dict) else entries
    values.pop("data", None)  # where the data is: read by config from the program's file alone, before anything else
    return values


def page_changes(db: sqlite3.Connection | None = None) -> dict[str, tuple[Any, str]]:
    """'section.field' -> (value, when set) of the settings page's changes in force (the newest row per name, unless
    it put the lower layers back). Read from the archive; {} without one (or before the migration)."""
    own = db is None
    if own:
        path = config.crucial_dir() / "archive.sqlite"
        if not path.exists():
            return {}
        try:
            db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        except sqlite3.Error:
            return {}
    try:
        rows = db.execute(
            "SELECT name, value, set_at FROM overlay_settings o WHERE id = (SELECT max(id) FROM "
            "overlay_settings x WHERE x.name = o.name)"
        ).fetchall()
    except sqlite3.Error:  # an archive from before the settings page
        rows = []
    finally:
        if own:
            db.close()
    return {name: (json.loads(value), at) for name, value, at in rows if value is not None}


def merged(data: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """The file's values with the page's changes laid over them ('section.field' -> value)."""
    out = {section: dict(values) if isinstance(values, dict) else values for section, values in data.items()}
    for name, value in changes.items():
        section, _, key = name.partition(".")
        out.setdefault(section, {})[key] = value
    return out


def load(with_page: bool = True) -> Settings:
    """The settings in force: defaults < settings.toml < the settings page's changes."""
    data = file_values()
    if with_page:
        data = merged(data, {name: value for name, (value, _) in page_changes().items()})
    return parse(data)


def parse(data: dict[str, Any]) -> Settings:
    """Settings from layered raw values (a missing value: its default). Raises ValueError, TypeError or KeyError for a
    value of the wrong shape: the settings page validates a change by parsing it."""
    if not data:
        return Settings()
    media, logs, throttle = data.get("media", {}), data.get("logging", {}), data.get("throttle", {})
    defaults, log_defaults, throttle_defaults = MediaSettings(), LoggingSettings(), ThrottleSettings()
    return Settings(
        sections=module_sections(data),
        media=MediaSettings(
            inline_max_bytes=int(media.get("inline_max_bytes", defaults.inline_max_bytes)),
            always_external_extensions=tuple(
                e.lower() for e in media.get("always_external_extensions", defaults.always_external_extensions)
            ),
            always_external_mime_prefixes=tuple(
                m.lower() for m in media.get("always_external_mime_prefixes", defaults.always_external_mime_prefixes)
            ),
            elsewhere=str(media.get("elsewhere", defaults.elsewhere)).strip().rstrip("\\/"),
            elsewhere_files=_one_of(media.get("elsewhere_files"), ELSEWHERE_FILES, defaults.elsewhere_files),
            elsewhere_bigger_mb=max(0, int(media.get("elsewhere_bigger_mb", defaults.elsewhere_bigger_mb))),
            elsewhere_downloads=_one_of(
                media.get("elsewhere_downloads"), ELSEWHERE_DOWNLOADS, defaults.elsewhere_downloads
            ),
            elsewhere_max_mbps=max(0, int(media.get("elsewhere_max_mbps", defaults.elsewhere_max_mbps))),
            elsewhere_after_steps=bool(media.get("elsewhere_after_steps", defaults.elsewhere_after_steps)),
            ssh_client=str(media.get("ssh_client", defaults.ssh_client)).strip(),
            ssh_host=str(media.get("ssh_host", defaults.ssh_host)).strip(),
            ssh_folder=str(media.get("ssh_folder", defaults.ssh_folder)).strip().rstrip("/"),
        ),
        logging=LoggingSettings(
            level=str(logs.get("level", log_defaults.level)),
            console_level=str(logs.get("console_level", log_defaults.console_level)),
            viewer_console_level=str(logs.get("viewer_console_level", log_defaults.viewer_console_level)),
            payloads=bool(logs.get("payloads", log_defaults.payloads)),
            tdlib_verbosity=int(logs.get("tdlib_verbosity", log_defaults.tdlib_verbosity)),
            max_file_mb=max(0, int(logs.get("max_file_mb", log_defaults.max_file_mb))),
            keep_files=max(0, int(logs.get("keep_files", log_defaults.keep_files))),
        ),
        links=LinkSettings(
            mirrors=tuple(
                MirrorRule(str(r["name"]), str(r["match"]), str(r["mirror"]), bool(r.get("refresh_original", False)))
                for r in data["links"]["mirrors"]
            )
            if "mirrors" in data.get("links", {})
            else DEFAULT_MIRRORS,
            translations=tuple(
                Translation(str(t["language"]).lower(), str(t.get("label") or t["language"]))
                for t in data["links"]["translations"]
            )
            if "translations" in data.get("links", {})
            else DEFAULT_TRANSLATIONS,
            articles=tuple(str(site).strip().lower() for site in data["links"]["articles"] if str(site).strip())
            if "articles" in data.get("links", {})
            else LinkSettings.articles,
            follow=str(data.get("links", {}).get("follow", LinkSettings.follow))
            if str(data.get("links", {}).get("follow", LinkSettings.follow)) in FOLLOW
            else LinkSettings.follow,
            **{
                name: bool(data.get("links", {}).get(name, getattr(LinkSettings(), name)))
                for name in (
                    "hidden_previews",
                    "transcripts",
                    "stories",
                    "x_threads",
                    "x_previews",
                    "x_files_via_fxembed",
                )
            },
        ),
        throttle=ThrottleSettings(
            **{
                name: type(getattr(throttle_defaults, name))(throttle.get(name, getattr(throttle_defaults, name)))
                for name in ThrottleSettings.__dataclass_fields__
            }
        ),
        duplicates=DuplicateSettings(
            **{
                name: type(getattr(DuplicateSettings(), name))(
                    data.get("duplicates", {}).get(name, getattr(DuplicateSettings(), name))
                )
                for name in DuplicateSettings.__dataclass_fields__
            }
        ),
        proxy=_proxy(data.get("proxy", {})),
        viewer=_viewer(data.get("viewer", {})),
        sync=SyncSettings(reread_days=max(0, int(data.get("sync", {}).get("reread_days", SyncSettings.reread_days)))),
        background=_background(data.get("background", {})),
        secrets=SecretsSettings(
            forget_after_hours=max(
                0, int(data.get("secrets", {}).get("forget_after_hours", SecretsSettings.forget_after_hours))
            )
        ),
    )


def _background(values: dict[str, Any]) -> BackgroundSettings:
    defaults = BackgroundSettings()
    found: dict[str, Any] = {}
    for name in BackgroundSettings.__dataclass_fields__:
        value, default = values.get(name, getattr(defaults, name)), getattr(defaults, name)
        if isinstance(default, bool) and not isinstance(value, bool):
            raise ValueError(f"background.{name} must be true or false")
        if isinstance(default, str):
            if value not in ("low", "full"):
                raise ValueError(f"background.{name} must be low or full")
            found[name] = value
            continue
        found[name] = value if isinstance(default, bool) else max(0, int(value))
    return BackgroundSettings(**found)


def _proxy(values: dict[str, Any]) -> ProxySettings:
    defaults = ProxySettings()
    found = ProxySettings(
        **{
            name: type(getattr(defaults, name))(values.get(name, getattr(defaults, name)))
            for name in ProxySettings.__dataclass_fields__
        }
    )
    if found.telegram not in ("none", "socks5", "http", "mtproto"):
        raise ValueError(f"unknown Telegram proxy kind {found.telegram!r}")
    if found.web not in ("system", "none", "http"):
        raise ValueError(f"unknown web proxy kind {found.web!r}")
    return found


def _viewer(values: dict[str, Any]) -> ViewerSettings:
    defaults = ViewerSettings()
    found = ViewerSettings(
        **{
            name: type(getattr(defaults, name))(values.get(name, getattr(defaults, name)))
            for name in ViewerSettings.__dataclass_fields__
            if name != "styles"
        },
        styles=tuple(
            StyleRule(str(r["name"]), str(r["selector"]), str(r["css"]), bool(r.get("on", True)))
            for r in values.get("styles", ())
        ),
    )
    if not LOOPBACK.match(found.host):
        raise ValueError(
            f"the viewer listens on this PC only (127.0.0.1, ::1): {found.host!r} would show the archive "
            f"to the network, and the viewer has no login yet"
        )
    if not 1 <= found.port <= 65535:
        raise ValueError(f"port {found.port} is not 1 to 65535")
    if not re.fullmatch(r"[A-Za-z0-9.-]+", found.name):
        raise ValueError(f"{found.name!r} is not a host name")
    return found
