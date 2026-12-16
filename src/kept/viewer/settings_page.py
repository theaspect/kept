"""The settings page (Q45, Q46): every setting, described once, editable in the viewer.

Each setting is declared once in SETTINGS: its label, help, kind of control, range or choices, and when a change
takes effect. Defaults come from the settings dataclasses (settings.py); a test checks every dataclass field has its
declaration here. A change made in the page is validated by parsing it with every other value (settings.parse) and
kept in `overlay_settings` (the archive): settings.toml is optional and never written.
"""

import json
import sqlite3
from dataclasses import asdict, fields
from datetime import datetime, timezone
from typing import Any

from kept.core import config, settings as settings_file, units
from kept.sources.telegram import links

# ---- the declarations ----

SECTIONS = {  # key: (icon, title, what it is about, advanced: folded by default)
    "transcripts": ("🗣", "Transcripts", "What is said in videos and voice messages: X's own captions, Telegram's "
                    "transcripts, Whisper on this PC.", False),
    "ocr": ("📝", "Text in pictures", "Reading the text in stored pictures, so it can be searched.", False),
    "links": ("🔗", "Links", "What is asked about the links in messages: previews, mirrors, translations, threads, "
              "stories.", False),
    "duplicates": ("🧩", "Copies and similar pictures", "When two messages count as the same thing.", False),
    "sync": ("🔄", "Sync", "How much of each chat a sync reads: only what is new (incremental), or the whole history "
             "(full: the Sync job's Full, sync --full, or a chat set to full in its own settings).", False),
    "media": ("🗄", "Media storage", "Where downloaded files are kept: inside the archive or as files beside it.", False),
    "search": ("🔎", "Search by meaning", "Vectors of every text (messages, text in pictures and videos, transcripts), "
               "made on this PC, merged with the search by words.", False),
    "mcp": ("🤖", "AI assistants (MCP)", "Lets an AI assistant (Claude Code, Claude Desktop) search and read the archive "
            "through Kept's MCP server. What it reads goes to the assistant's provider: only the chats you share "
            "(each chat's own switch, in its header) are visible.", False),
    "proxy": ("🛡", "Proxy", "How the sync reaches Telegram and other sites: directly, or through a proxy. A password "
              "or an MTProto secret is kept in the vault: kept telegram proxy-secret.", False),
    "throttle": ("🐢", "Pace and limits", "How fast the sync talks to Telegram and other sites. Telegram limits, and "
                 "may flag, accounts that read too fast: raise these with care.", True),
    "logging": ("📜", "Logging", "What goes into logs/kept.log and the terminal.", True),
    "viewer": ("🖥", "Viewer", "Where the viewer is reached. On this PC only, until it has a login.", True),
}

FILE_NAMES = {"program": "the program's settings.toml", "data": "the data's settings.toml"}

LOG_LEVELS = ["TRACE", "DEBUG", "INFO", "WARNING", "ERROR"]
MB = 1 << 20

# 'section.field': label, help, kind, and per kind: choices, min, max, unit, scale; applies: sync | now | restart
SETTINGS: dict[str, dict[str, Any]] = {
    # transcripts
    "transcripts.sources": dict(
        label="Video transcripts, in order", kind="order", options={
            "x": ("X captions", "the captions X shows on a linked post's video (asks X's video server, once per post)"),
            "fxembed": ("FxEmbed captions", "X's captions as FxEmbed lists them: two fewer requests to X per video"),
            "whisper": ("Whisper", "speech-to-text on this PC, for every other video")},
        help="Tried from the top; drag to reorder, switch a source off to skip it.", applies="sync"),
    "transcripts.voice_sources": dict(
        label="Voice messages, in order", kind="order", options={
            "telegram": ("Telegram", "Telegram's own transcript (Premium, or the weekly free tries)"),
            "whisper": ("Whisper", "speech-to-text on this PC, for the ones Telegram refused")},
        help="Without Telegram, Whisper hears every voice message.", applies="sync"),
    "transcripts.whisper_backend": dict(
        label="Whisper runs on", kind="choice", choices={"vulkan": "GPU (Vulkan)", "cpu": "CPU"},
        help="The GPU is about ten times faster here; a missing GPU build falls back to the CPU one.", applies="sync"),
    "transcripts.whisper_gpu_device": dict(
        label="GPU", kind="gpu", help="Which graphics card Whisper uses. Automatic picks the first dedicated card "
        "(the built-in Intel one is slower than the CPU).", applies="sync"),
    "transcripts.whisper_batch": dict(
        label="Files per run", kind="int", min=1, max=64, unit="files",
        help="Whisper loads its model once per run: bigger batches spend less time loading.", applies="sync"),
    "transcripts.whisper_workers": dict(
        label="Runs at once", kind="int", min=1, max=4, unit="runs",
        help="Several runs share the threads; helps with many short clips on the CPU.", applies="sync"),
    "transcripts.whisper_threads": dict(
        label="CPU threads", kind="int", min=0, max=64, unit="threads", help="0: the CPU's cores minus two.",
        applies="sync"),
    "transcripts.whisper_priority": dict(
        label="Priority", kind="choice", choices={"below_normal": "Below normal", "idle": "Only when idle",
                                                   "normal": "Normal"},
        help="How much Whisper yields to whatever else the PC is doing.", applies="sync"),
    "transcripts.max_minutes": dict(
        label="Longest video heard", kind="int", min=1, max=600, unit="minutes", help="Longer videos are skipped.",
        applies="sync"),
    "transcripts.whisper_model": dict(
        label="Model file", kind="text", advanced=True, help="From the project folder (ALLOWLIST.md lists the "
        "approved one).", applies="sync"),
    "transcripts.whisper_cli": dict(
        label="whisper-cli path", kind="text", advanced=True, help="Empty: picked by \"Whisper runs on\".",
        applies="sync"),
    # ocr
    "ocr.engines": dict(
        label="Engines, in order", kind="order", options={
            "vision-4b": ("Qwen3.5-4B (vision model)", "reads text and describes the picture; better, about 5 s a "
                          "picture on a 4 GB GPU"),
            "vision-0.8b": ("Qwen3.5-0.8B (vision model)", "the same, faster (about 1 s), less careful"),
            "windows": ("Windows OCR", "Windows' own, instant, weaker on screenshots and memes; reads only the "
                        "installed languages")},
        help="The first one switched on that can run here reads the pictures; Test reads three of your pictures "
             "with it, here. A change reads the pictures again with the new engine (each engine's results are kept).",
        applies="sync"),
    "ocr.languages": dict(
        label="Languages", kind="list", placeholder="ru, en-US",
        help="Each reads the picture; the reading with the most letters in plausible words wins.", applies="sync"),
    "ocr.vision_text_prompt": dict(
        label="Vision models: the question for the text", kind="prompt", rows=4,
        help="What Qwen3.5 is asked about each picture's text; its answer is forced into {\"text\": ...}. A change "
             "reads the pictures again with the new wording; save, then Test an engine above to see it.",
        applies="sync"),
    "ocr.vision_description_prompt": dict(
        label="Vision models: the question for the description", kind="prompt", rows=2,
        help="Asked separately, so a loop in one answer never costs the other; forced into {\"description\": ...}.",
        applies="sync"),
    "ocr.video_frames": dict(
        label="Video frames read", kind="int", min=0, max=60, unit="frames",
        help="A caption often sits on a video: its first frame is read, then one every so often (below), up to this "
             "many; only texts that differ are kept. 0: videos are not read.", applies="sync"),
    "ocr.video_every_seconds": dict(
        label="A frame every", kind="int", min=0, max=600, unit="seconds",
        help="0: only the first frame. A change reads the videos again.", applies="sync"),
    # viewer (Q83)
    "viewer.host": dict(label="Listens on", kind="text", placeholder="127.0.0.1", applies="restart",
                        help="A loopback address only (127.0.0.1, ::1): the viewer has no login yet."),
    "viewer.port": dict(label="Port", kind="int", min=1, max=65535, applies="restart",
                        help="Another port when 8765 is taken; serve --port overrides it for one run."),
    "viewer.name": dict(label="Opened as", kind="text", placeholder="localhost", applies="restart",
                        help="The address the browser opens. A name, not a number: passkeys need one. Any name that "
                             "points at this PC (e.g. kept.localhost) works."),
    # search
    "search.meaning": dict(label="Search by meaning", kind="bool",
                           help="Make the search index after each sync, and merge its matches into searches. Needs "
                                "llama.cpp, the model and vec1 (\"This PC\" says what is missing).", applies="sync"),
    "search.embedding_model": dict(
        label="Model", kind="choice", choices={"4b": "Qwen3-Embedding 4B (better, 2.5 GB)",
                                               "0.6b": "Qwen3-Embedding 0.6B (faster, 0.6 GB)"},
        help="A different model makes the whole index again.", applies="sync"),
    "search.embedding_device": dict(label="Index on", kind="choice", choices={"gpu": "the GPU", "cpu": "the CPU"},
                                    help="Searches themselves use the CPU for their one short text.", applies="sync"),
    "search.embedding_mode": dict(
        label="Model runs", kind="choice", advanced=True,
        choices={"load": "inside the viewer (fastest searches)", "cli": "a process per batch",
                 "server": "llama-server on this PC"},
        help="Only \"a process per batch\" is built so far; the others fall back to it.", applies="sync"),
    # mcp
    "mcp.enabled": dict(label="Share with AI assistants", kind="bool",
                        help="Off: the server answers every request with a refusal. On: the chats you share are "
                             "searchable and readable by the assistant, and leave this PC for its provider.",
                        applies="now"),
    "mcp.pictures": dict(label="Pictures too", kind="bool",
                         help="Let the assistant ask for a stored picture of a shared chat; otherwise text only "
                              "(text read in pictures included).", applies="now"),
    "mcp.changes": dict(label="Allow changes", kind="bool",
                        help="Let the assistant add or remove your own tags and join or split blocks (kept apart from "
                             "what Telegram sent, undoable).", applies="now"),
    "mcp.max_results": dict(label="Messages per answer", kind="int", min=1, max=200, unit="messages", advanced=True,
                            help="The most messages one search or page hands out.", applies="now"),
    # proxy
    "proxy.telegram": dict(
        label="Telegram through", kind="choice",
        choices={"none": "No proxy (direct)", "socks5": "SOCKS5", "http": "HTTP (CONNECT)", "mtproto": "MTProto proxy"},
        help="TDLib's own proxy, set before login: every connection to Telegram goes through it.", applies="sync"),
    "proxy.telegram_host": dict(label="Proxy host", kind="text", placeholder="127.0.0.1",
                                help="Name or address of the proxy.", applies="sync"),
    "proxy.telegram_port": dict(label="Proxy port", kind="int", min=0, max=65535, unit="",
                                help="e.g. 1080 for SOCKS5.", applies="sync"),
    "proxy.telegram_user": dict(label="Proxy user", kind="text", advanced=True,
                                help="Only if the proxy wants a login; its password goes to the vault "
                                     "(kept telegram proxy-secret).", applies="sync"),
    "proxy.web": dict(
        label="Other sites through", kind="choice",
        choices={"system": "Windows / HTTPS_PROXY setting", "none": "No proxy (direct)", "http": "This HTTP proxy"},
        help="FxEmbed, X's video server and other sites the sync asks; not Telegram.", applies="sync"),
    "proxy.web_url": dict(label="HTTP proxy for other sites", kind="text", placeholder="http://127.0.0.1:8118",
                          help="Used when \"Other sites through\" is \"This HTTP proxy\".", applies="sync"),
    # links
    "links.hidden_previews": dict(
        label="Previews Telegram does not show", kind="bool",
        help="Also ask about links in photo and video captions, and links whose preview was turned off; once each.",
        applies="sync"),
    "links.x_threads": dict(
        label="X threads", kind="bool", help="Ask FxEmbed's API whether an x.com post continues in the author's "
        "replies (FxEmbed learns which posts are archived).", applies="sync"),
    "links.stories": dict(label="Stories", kind="bool", help="Load stories shared into a chat, once each.",
                          applies="sync"),
    "links.transcripts": dict(label="Telegram's voice transcripts", kind="bool",
                              help="Ask Telegram (Premium) to transcribe voice and round-video messages, once each.",
                              applies="sync"),
    "links.translations": dict(
        label="Translation tabs", kind="translations",
        help="FxEmbed translates an x.com post when a two-letter language code ends its URL: one tab per language.",
        applies="sync"),
    "links.mirrors": dict(
        label="Mirrors", kind="mirrors",
        help="For a link matching the pattern, Telegram is also asked about the mirror URL (the named groups filled "
        "in): its preview becomes a tab.", applies="sync"),
    # sync (D079)
    "sync.reread_days": dict(
        label="Read again", kind="int", min=0, max=3650, unit="days",
        help="An incremental sync reads the new messages, then these last days again for edits and deletions, and "
             "stops where an earlier run had read. 0: only the new messages.", applies="sync"),
    # duplicates
    "duplicates.picture_join_distance": dict(
        label="Same picture within", kind="int", min=-1, max=16, unit="bits of 64",
        help="Pictures this close join as copies; 0: identical previews only; -1: never by the picture.",
        applies="now"),
    "duplicates.picture_similar_distance": dict(
        label="Similar picture within", kind="int", min=0, max=32, unit="bits of 64",
        help="Up to this: marked \"similar to #N?\" for a look, not joined.", applies="now"),
    "duplicates.picture_aspect_tolerance": dict(
        label="Shape tolerance", kind="float", min=0, max=0.5, step=0.01, unit="share",
        help="Copies must have the same shape within this share of their sides.", applies="now"),
    # media
    "media.inline_max_bytes": dict(
        label="Keep inside the archive up to", kind="bytes", min=0, max=256 * MB, unit="KB", scale=1024,
        help="Smaller files go inside SQLite, bigger ones beside it in output/media.", applies="sync"),
    "media.always_external_extensions": dict(
        label="Always as files: extensions", kind="list", advanced=True, placeholder=".mp4, .mov",
        help="Whatever their size.", applies="sync"),
    "media.always_external_mime_prefixes": dict(
        label="Always as files: types", kind="list", advanced=True, placeholder="video/",
        help="MIME types starting with these.", applies="sync"),
    # throttle
    "throttle.telegram_requests_per_second": dict(
        label="Telegram requests", kind="float", min=0.1, max=10, step=0.1, unit="per second",
        help="Our own requests: history pages, messages, downloads started.", applies="sync"),
    "throttle.history_batch_size": dict(label="History page", kind="int", min=1, max=100, unit="messages",
                                        help="Telegram's maximum is 100.", applies="sync"),
    "throttle.pause_between_batches_seconds": dict(label="Pause after a page", kind="float", min=0, max=60, step=0.5,
                                                   unit="seconds", help="", applies="sync"),
    "throttle.max_flood_wait_seconds": dict(
        label="Longest wait Telegram may ask", kind="int", min=0, max=86400, unit="seconds",
        help="Telegram says \"retry after N\": waited if N is at most this, else the run stops and says so.",
        applies="sync"),
    "throttle.parallel_downloads": dict(label="Files at once", kind="int", min=1, max=1, unit="files",
                                        help="Only one is implemented so far (TODO).", applies="sync"),
    "throttle.download_bytes_per_second": dict(
        label="Download speed cap", kind="bytes", min=0, max=1024 * MB, unit="MB/s", scale=MB,
        help="0: no cap. Telegram limits downloads too.", applies="sync"),
    "throttle.download_chunk_bytes": dict(label="Download part", kind="bytes", min=MB // 4, max=64 * MB, unit="MB",
                                          scale=MB, help="Files are fetched in parts of this size to hold the cap.",
                                          applies="sync"),
    "throttle.pause_between_files_seconds": dict(label="Pause between files", kind="float", min=0, max=60, step=0.5,
                                                 unit="seconds", help="", applies="sync"),
    "throttle.max_download_bytes_per_run": dict(
        label="Download budget per run", kind="bytes", min=0, max=1 << 40, unit="MB", scale=MB,
        help="The run stops downloading after this much; 0: no budget.", applies="sync"),
    "throttle.web_min_delay_seconds": dict(
        label="Between requests to one outside site", kind="float", min=0, max=120, step=0.5, unit="seconds",
        help="FxEmbed, X's video server.", applies="sync"),
    # logging
    "logging.level": dict(label="Log file", kind="choice", choices={l: l for l in LOG_LEVELS},
                          help="logs/kept.log.", applies="restart"),
    "logging.console_level": dict(label="Terminal", kind="choice", choices={l: l for l in LOG_LEVELS},
                                  help="Progress and events of sync and other commands.", applies="restart"),
    "logging.viewer_console_level": dict(label="Viewer's terminal", kind="choice",
                                         choices={l: l for l in LOG_LEVELS},
                                         help="TRACE also shows every page and file request.", applies="restart"),
    "logging.payloads": dict(label="Full TDLib payloads", kind="bool",
                             help="Logs message content too (secrets still masked). For debugging only.",
                             applies="restart"),
    "logging.tdlib_verbosity": dict(label="TDLib's own log", kind="int", min=0, max=5, unit="level",
                                    help="logs/tdlib.log: 1 errors, 2 warnings, 3 info, 4+ debug (very large).",
                                    applies="restart"),
    "logging.max_file_mb": dict(label="New log file at", kind="int", min=0, max=1024, unit="MB",
                                help="0: one growing file.", applies="restart"),
    "logging.keep_files": dict(label="Old log files kept", kind="int", min=0, max=100, unit="files", help="",
                               applies="restart"),
}

APPLIES = {"sync": "next sync", "now": "applies now", "restart": "after a restart"}


def dataclass_names() -> list[str]:
    """Every setting the code has, as 'section.field' (a test checks each is declared above)."""
    defaults = settings_file.Settings()
    return [f"{section.name}.{f.name}" for section in fields(defaults)
            for f in fields(getattr(defaults, section.name))]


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
            rules.append({"name": rule["name"].strip(), "match": rule["match"].strip(),
                          "mirror": rule["mirror"].strip(), "refresh_original": bool(rule.get("refresh_original"))})
        return rules
    if kind == "translations":
        if not isinstance(value, list) or not all(isinstance(t, dict) and len(str(t.get("language", "")).strip()) == 2
                                                  for t in value):
            raise Invalid("each translation needs a two-letter language code")
        return [{"language": t["language"].strip().lower(), "label": str(t.get("label") or t["language"]).strip()}
                for t in value]
    raise Invalid(f"unknown kind {kind}")


def change(db: sqlite3.Connection, name: str, value: Any, reset: bool = False,
           how: str = "settings page") -> dict[str, Any]:
    """Validate and keep one change made in the page (or put the lower layers back with reset). The caller commits.
    Returns the setting's new state for the page."""
    if name not in SETTINGS:
        raise Invalid(f"no setting {name!r}")
    if not reset:
        value = _check(name, value)
        others = {n: v for n, (v, _) in settings_file.page_changes(db).items()}
        try:  # every value together, as the program will read them
            settings_file.parse(settings_file.merged(settings_file.file_values(), {**others, name: value}))
        except (ValueError, TypeError, KeyError) as e:
            raise Invalid(str(e) or type(e).__name__) from None
    db.execute("INSERT INTO overlay_settings (name, value, set_at, how) VALUES (?, ?, ?, ?)",
               (name, None if reset else json.dumps(value, ensure_ascii=False),
                datetime.now(timezone.utc).isoformat(timespec="seconds"), how))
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
    return {"name": name, "value": value_of(current, name), "default": value_of(settings_file.Settings(), name),
            "source": source, "set_at": when, "in_file": in_file, "file": which}


# ---- the machine: what the settings depend on ----

def _built(what: str, path, script: str) -> dict[str, Any]:
    from kept.steps.ocr import PROJECT_CMD
    if path.exists():
        return {"what": what, "state": "ok", "detail": "built"}
    return {"what": what, "state": "warn", "detail": "not built yet", "where": PROJECT_CMD, "commands": [script]}


def health() -> list[dict[str, Any]]:
    """What is installed and found, for the page's health panel: what, state (ok|warn|off), detail, and for a
    problem with a known fix, `where` to run its `commands`."""
    from kept.steps import ocr, speech
    found = []
    bin_dir = config.BIN_DIR
    found.append(_built("Whisper on the GPU", bin_dir / "whisper-cli-vulkan.exe", "scripts\\build-whisper.cmd vulkan"))
    found.append(_built("Whisper on the CPU", bin_dir / "whisper-cli.exe", "scripts\\build-whisper.cmd"))
    current = settings_file.load()
    model = config.model_path(current.transcripts.whisper_model)
    found.append({"what": "Whisper model", "state": "ok" if model.exists() else "warn",
                  "detail": f"{model.name}, {units.size(model.stat().st_size)}" if model.exists() else
                  f"{model.name} missing: Download it under Data and models"})
    devices = speech.gpu_devices()
    chosen = current.transcripts.whisper_gpu_device
    if chosen < 0:
        chosen = speech.discrete_gpu()
    found.append({"what": "GPU", "state": "ok" if devices else "warn",
                  "detail": (devices[chosen]["name"] + " (used)") if 0 <= chosen < len(devices) else
                  ("none found by vulkaninfo" if not devices else "automatic: no dedicated card found")})
    found.append(_built("Sound from videos", bin_dir / "win_audio.dll", "scripts\\build-win-audio.cmd"))
    try:
        engine = ocr.WindowsEngine(current.ocr.languages)
        item = {"what": "Windows OCR", "state": "ok", "detail": "reads " + ", ".join(engine.languages)}
        if engine.missing:
            item.update(state="warn", detail=item["detail"] + "; not installed: " + ", ".join(engine.missing),
                        where=ocr.ADMIN_POWERSHELL, commands=list(ocr.install_commands(engine.missing)))
        found.append(item)
    except ocr.Unavailable as e:
        found.append({"what": "Windows OCR", "state": "warn", "detail": e.problem, "where": e.where,
                      "commands": list(e.commands)})
    except OSError as e:
        found.append({"what": "Windows OCR", "state": "warn", "detail": f"cannot load the helper: {e}"})
    found.append(_proxy_health(current.proxy))
    found.append(_search_health(current))
    found.append(_mcp_health(current.mcp))
    for label, file in (("program", settings_file.PROGRAM_FILE), ("data", settings_file.SETTINGS_FILE)):
        found.append({"what": FILE_NAMES[label], "state": "ok" if file.exists() else "off",
                      "detail": f"{file}: read under the page's changes" if file.exists() else
                      f"{file}: not present (optional)"})
    return found


def _search_health(current) -> dict[str, Any]:
    """Search by meaning: whether its pieces are here, and how much is indexed."""
    from kept.steps import vectors
    what = "Search by meaning"
    if not current.search.meaning:
        return {"what": what, "state": "off", "detail": "off"}
    missing = []
    if not vectors.VEC1_DLL.exists():
        missing.append(("vec1", "scripts\\build-vec1.cmd"))
    if not (vectors.LLAMA_BIN / "llama-embedding.exe").exists():
        missing.append(("llama.cpp", "scripts\\build-llama.cmd"))
    model = config.model_path(vectors.MODELS.get(current.search.embedding_model, current.search.embedding_model))
    if missing:
        return {"what": what, "state": "warn", "detail": "not built: " + ", ".join(m for m, _ in missing),
                "where": "a Command Prompt in the project folder", "commands": [c for _, c in missing]}
    if not model.exists():
        return {"what": what, "state": "warn", "detail": f"the model {model.name} is missing: Download it under Data and models (Settings)"}
    try:
        from kept.store import archive
        db = archive.connect_readonly()
        try:
            count = sum(vectors.stats(db).values())
        finally:
            db.close()
    except sqlite3.Error:
        count = 0
    return {"what": what, "state": "ok", "detail": f"{model.name}; {units.count(count, 'passage')} indexed"}


def _mcp_health(rules) -> dict[str, Any]:
    """The MCP server: on or off, how many chats are shared, and how to add it to Claude Code and Claude Desktop."""
    from kept.assistants import mcp
    try:
        from kept.store import archive
        db = archive.connect_readonly()
        try:
            shared = len(mcp.shared_chats(db))
        finally:
            db.close()
    except sqlite3.Error:
        shared = 0
    lines = mcp.setup_lines()
    state = "ok" if rules.enabled and shared else ("warn" if rules.enabled else "off")
    detail = (f"on, {shared} chat(s) shared" if rules.enabled else "off") + (
        "; share a chat with the switch in its header" if not shared else "")
    return {"what": "AI assistants (MCP)", "state": state, "detail": detail,
            "where": f"a terminal, for Claude Code; for Claude Desktop, add the JSON below to {lines['desktop_file']}",
            "commands": [lines["claude_code"], lines["claude_desktop"]]}


def _proxy_health(rules) -> dict[str, Any]:
    """Whether Telegram is reachable the way the settings say (a TCP connection to a Telegram data centre, through
    the proxy if one is set; no data sent). A proxy with a login is only checked for an answer: its password is in
    the vault, opened by the sync."""
    from kept.core import proxy
    what = "Telegram connection"
    try:
        if rules.telegram != "none" and rules.telegram_user:
            import socket
            with socket.create_connection((rules.telegram_host, rules.telegram_port), 5):
                return {"what": what, "state": "ok", "detail": f"{proxy.describe(rules)} answers (its login is "
                                                               f"checked by the sync)"}
        return {"what": what, "state": "ok", "detail": proxy.check_telegram(rules)}
    except (OSError, ValueError) as e:
        return {"what": what, "state": "warn", "detail": f"{proxy.describe(rules)}: {e}"}


def mirror_test(url: str) -> list[dict[str, str]]:
    """The mirror URLs the current rules make of a link (the page's tester)."""
    rules = settings_file.load().links.mirrors
    return [{"rule": rule.name, "mirror": mirror} for rule, mirror in links.mirrors_of(links.clean_url(url), rules)]


# ---- the page: <kept-settings> (60-FRONTEND step 3) draws it from catalog_json ----

def _choices(name: str, spec: dict[str, Any], value: Any, devices: list[dict[str, Any]]) -> list[list[Any]]:
    """A choice's or a GPU's options as [value, label] pairs; a GPU no longer found stays listed."""
    if spec["kind"] == "choice":
        return [[k, label] for k, label in spec["choices"].items()]
    items = [[-1, "Automatic: the first dedicated card"]] + [[i, f'{d["name"]} · {d["type"]}']
                                                              for i, d in enumerate(devices)]
    if value not in [i for i, _ in items]:
        items.append([value, f"device {value} (not found now)"])
    return items


def _described(db: sqlite3.Connection, name: str, spec: dict[str, Any], devices: list[dict[str, Any]]) -> dict[str, Any]:
    """One setting as the page draws it: its declaration, the text of its default, and its state now."""
    st = state(db, name)
    found = {"name": name, "label": spec["label"], "help": spec.get("help", ""), "kind": spec["kind"],
             "applies": spec["applies"], "advanced": bool(spec.get("advanced")),
             "default_text": _default_text(spec, st["default"]), "state": st}
    for key in ("placeholder", "rows", "unit", "scale", "min", "max", "step"):
        if key in spec:
            found[key] = spec[key]
    if spec["kind"] in ("choice", "gpu"):
        found["choices"] = _choices(name, spec, st["value"], devices)
    if spec["kind"] == "order":
        found["options"] = [[k, title, about] for k, (title, about) in spec["options"].items()]
    if spec["kind"] == "mirrors":
        found["known"] = known_mirrors()
    return found


def known_mirrors() -> list[dict[str, Any]]:
    """The mirror services Kept knows, for the page's catalog: each rule, what it gives, and whether it worked when
    last tried (D088)."""
    return [{"name": k.rule.name, "match": k.rule.match, "mirror": k.rule.mirror,
             "refresh_original": k.rule.refresh_original, "site": k.site, "gives": k.gives,
             "works": k.works, "checked": k.checked} for k in settings_file.KNOWN_MIRRORS]


def catalog_json(db: sqlite3.Connection) -> dict[str, Any]:
    """GET /api/settings: the sections and their settings (declaration, default, state), the files under the page's
    changes (Q83), and the words for when a change applies."""
    from kept.steps import speech
    devices = speech.gpu_devices()
    sections = []
    for key, (icon, title, about, advanced) in SECTIONS.items():
        sections.append({"key": key, "icon": icon, "title": title, "about": about, "advanced": advanced,
                         "settings": [_described(db, name, spec, devices) for name, spec in SETTINGS.items()
                                      if name.startswith(key + ".")]})
    files = [{"label": FILE_NAMES[label], "key": label, "path": str(file), "exists": file.exists()}
             for label, file in (("program", settings_file.PROGRAM_FILE), ("data", settings_file.SETTINGS_FILE))]
    return {"sections": sections, "files": files, "applies": APPLIES}


def page_html() -> str:
    """The body of /settings: the component; it reads /api/settings and the PC's health."""
    return ('<style>body:has(kept-settings) main { max-width:1140px; padding-right:16px; }</style>'
            '<kept-settings></kept-settings><script type="module" src="/static/components/settings.js"></script>')


def _with_unit(number: float, unit: str) -> str:
    """'1 file', '16 files', '0.05 share': a count's word in the singular for exactly one."""
    singular = {"files": "file", "runs": "run", "threads": "thread", "minutes": "minute", "seconds": "second",
                "messages": "message", "days": "day"}
    word = singular.get(unit, unit) if number == 1 else unit
    return f"{number:.12g} {word}".strip()


def _default_text(spec: dict[str, Any], default: Any) -> str:
    kind = spec["kind"]
    if kind == "bool":
        return "on" if default else "off"
    if kind == "choice":
        return spec["choices"].get(default, str(default))
    if kind == "gpu":
        return "automatic" if default == -1 else f"device {default}"
    if kind in ("int", "float", "bytes"):
        return _with_unit(default / spec.get("scale", 1), spec.get("unit", ""))
    if kind == "order":  # by their names, not their keys: "X captions, then Whisper"
        return ", then ".join(spec["options"][k][0] for k in default if k in spec["options"]) or "none"
    if kind == "list":
        return ", ".join(default) or "none"
    if kind in ("mirrors", "translations"):
        return f"{len(default)} built in"
    if kind == "prompt":
        return "the built-in question"
    return str(default) or "empty"
