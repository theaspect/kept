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

from . import config, links, settings as settings_file, units
from .render import esc

# ---- the declarations ----

SECTIONS = {  # key: (icon, title, what it is about, advanced: folded by default)
    "transcripts": ("🗣", "Transcripts", "What is said in videos and voice messages: X's own captions, Telegram's "
                    "transcripts, Whisper on this PC.", False),
    "ocr": ("📝", "Text in pictures", "Reading the text in stored pictures, so it can be searched.", False),
    "links": ("🔗", "Links", "What is asked about the links in messages: previews, mirrors, translations, threads, "
              "stories.", False),
    "duplicates": ("🧩", "Copies and similar pictures", "When two messages count as the same thing.", False),
    "media": ("🗄", "Media storage", "Where downloaded files are kept: inside the archive or as files beside it.", False),
    "search": ("🔎", "Search by meaning", "Vectors of every text (messages, text in pictures and videos, transcripts), "
               "made on this PC, merged with the search by words.", False),
    "mcp": ("🤖", "AI assistants (MCP)", "Lets an AI assistant (Claude Code, Claude Desktop) search and read the archive "
            "through Kept's MCP server. What it reads goes to the assistant's provider: only the chats you share "
            "(each chat's own switch, in its header) are visible.", False),
    "proxy": ("🛡", "Proxy", "How the sync reaches Telegram and other sites: directly, or through a proxy. A password "
              "or an MTProto secret is kept in the vault: kept proxy-secret.", False),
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
                                     "(kept proxy-secret).", applies="sync"),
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


def change(db: sqlite3.Connection, name: str, value: Any, reset: bool = False) -> dict[str, Any]:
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
    db.execute("INSERT INTO overlay_settings (name, value, set_at, how) VALUES (?, ?, ?, 'settings page')",
               (name, None if reset else json.dumps(value, ensure_ascii=False),
                datetime.now(timezone.utc).isoformat(timespec="seconds")))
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
    from .ocr import PROJECT_CMD
    if path.exists():
        return {"what": what, "state": "ok", "detail": "built"}
    return {"what": what, "state": "warn", "detail": "not built yet", "where": PROJECT_CMD, "commands": [script]}


def health() -> list[dict[str, Any]]:
    """What is installed and found, for the page's health panel: what, state (ok|warn|off), detail, and for a
    problem with a known fix, `where` to run its `commands`."""
    from . import ocr, speech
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
    from . import vectors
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
        from . import archive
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
    from . import mcp
    try:
        from . import archive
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
    from . import proxy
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


# ---- the page ----

def _control(name: str, spec: dict[str, Any], st: dict[str, Any], devices: list[dict[str, Any]]) -> str:
    kind, value, attr = spec["kind"], st["value"], f'data-name="{esc(name)}"'
    if kind == "bool":
        return (f'<label class="switch"><input type="checkbox" {attr} {"checked" if value else ""}>'
                f'<span class="knob"></span></label>')
    if kind == "choice":
        options = spec["choices"]
        if len(options) <= 3:
            return ('<div class="segmented" role="radiogroup" ' + attr + '>' + "".join(
                f'<button type="button" role="radio" data-value="{esc(k)}" aria-checked="{str(k == value).lower()}"'
                f'{" class=on" if k == value else ""}>{esc(label)}</button>' for k, label in options.items()) + '</div>')
        return (f'<select {attr}>' + "".join(f'<option value="{esc(k)}"{" selected" if k == value else ""}>'
                                             f'{esc(label)}</option>' for k, label in options.items()) + '</select>')
    if kind == "gpu":
        items = [(-1, "Automatic: the first dedicated card")] + [
            (i, f'{d["name"]} · {d["type"]}') for i, d in enumerate(devices)]
        if value not in [i for i, _ in items]:
            items.append((value, f"device {value} (not found now)"))
        return (f'<select {attr} data-type="int">' + "".join(
            f'<option value="{i}"{" selected" if i == value else ""}>{esc(label)}</option>' for i, label in items)
            + '</select>')
    if kind in ("int", "float", "bytes"):
        scale = spec.get("scale", 1)
        shown = value / scale if scale != 1 else value
        step = spec.get("step", "any" if kind == "bytes" else 1)
        return (f'<span class="number"><input type="number" {attr} data-scale="{scale}" data-type="{kind}" '
                f'value="{shown:.12g}" min="{spec.get("min", 0) / scale:.12g}" '
                f'max="{spec.get("max", 1e12) / scale:.12g}" step="{step}">'
                f'<span class="unit">{esc(spec.get("unit", ""))}</span></span>')
    if kind == "text":
        return f'<input type="text" class="wide" {attr} value="{esc(value)}" spellcheck="false">'
    if kind == "prompt":
        return f'<textarea class="wide prompt" {attr} rows="{spec.get("rows", 3)}" spellcheck="false">{esc(value)}</textarea>'
    if kind == "list":
        return (f'<input type="text" class="wide" {attr} data-type="list" value="{esc(", ".join(value))}" '
                f'placeholder="{esc(spec.get("placeholder", ""))}" spellcheck="false">')
    if kind == "order":  # modules in priority order: drag to reorder, switch off, Test (D068)
        chosen = list(value) + [k for k in spec["options"] if k not in value]
        return (f'<ol class="order" {attr}>' + "".join(
            f'<li draggable="true" data-value="{esc(k)}"><span class="grip">⠿</span>'
            f'<label class="switch small"><input type="checkbox" {"checked" if k in value else ""}>'
            f'<span class="knob"></span></label><span class="order-text"><b>{esc(spec["options"][k][0])}</b>'
            f'<span>{esc(spec["options"][k][1])}</span><span class="module-state" data-key="{esc(k)}"></span></span>'
            f'<button type="button" class="module-test" data-point="{esc(name)}" data-key="{esc(k)}" title="check that '
            f'it can run here (a module that asks a site asks it now)">Test</button></li>' for k in chosen) + '</ol>')
    if kind == "translations":
        rows = "".join(f'<div class="row-item"><input class="lang" value="{esc(t["language"])}" maxlength="2" '
                       f'placeholder="ru"><input class="label" value="{esc(t["label"])}" placeholder="🇷🇺 Russian">'
                       f'<button type="button" class="remove" title="remove">✕</button></div>' for t in value)
        return (f'<div class="list-editor" {attr} data-kind="translations"><div class="rows">{rows}</div>'
                f'<div class="list-actions"><button type="button" class="add">+ Add a language</button>'
                f'<button type="button" class="save primary">Save</button></div></div>')
    if kind == "mirrors":
        rows = "".join(
            f'<div class="rule"><div class="rule-top"><input class="rule-name" value="{esc(r["name"])}" '
            f'placeholder="Name"><label class="check"><input type="checkbox" class="refresh"'
            f'{" checked" if r.get("refresh_original") else ""}> also refresh the original</label>'
            f'<button type="button" class="remove" title="remove">✕</button></div>'
            f'<input class="rule-match mono" value="{esc(r["match"])}" placeholder="pattern with named groups" '
            f'spellcheck="false"><input class="rule-mirror mono" value="{esc(r["mirror"])}" '
            f'placeholder="https://mirror.example/{{user}}/status/{{id}}" spellcheck="false"></div>' for r in value)
        return (f'<div class="list-editor" {attr} data-kind="mirrors"><div class="rows">{rows}</div>'
                f'<div class="list-actions"><button type="button" class="add">+ Add a mirror</button>'
                f'<button type="button" class="save primary">Save</button></div>'
                f'<div class="tester"><input class="test-url" placeholder="Try a link: https://x.com/someone/status/1111" '
                f'spellcheck="false"><div class="test-result muted"></div></div></div>')
    return esc(value)


def _with_unit(number: float, unit: str) -> str:
    """'1 file', '16 files', '0.05 share': a count's word in the singular for exactly one."""
    singular = {"files": "file", "runs": "run", "threads": "thread", "minutes": "minute", "seconds": "second",
                "messages": "message"}
    word = singular.get(unit, unit) if number == 1 else unit
    return f"{number:.12g} {word}".strip()


def _source_badge(st: dict[str, Any]) -> str:
    if st["source"] == "page":
        return (f'<span class="source page" title="changed in this page on {esc(st["set_at"][:16].replace("T", " "))}'
                f' UTC">changed</span><button type="button" class="reset" title="drop this change: back to '
                f'{FILE_NAMES.get(st.get("file"), "settings.toml") if st["in_file"] else "the default"}">Reset</button>')
    if st["source"] == "file":
        where = FILE_NAMES.get(st.get("file"), "settings.toml")
        return f'<span class="source file" title="set in {esc(where)}">from {esc(where)}</span>'
    return ""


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


def page_html(db: sqlite3.Connection) -> str:
    """The body of /settings."""
    from . import speech
    devices = speech.gpu_devices()
    changed = settings_file.page_changes(db)
    cards, nav = [], []
    for section, (icon, title, about, advanced) in SECTIONS.items():
        rows, folded = [], []
        for name, spec in SETTINGS.items():
            if not name.startswith(section + "."):
                continue
            st = state(db, name)
            row = (f'<div class="setting{" changed" if st["source"] == "page" else ""}" id="s-{esc(name)}">'
                   f'<div class="about"><div class="label">{esc(spec["label"])}{_source_badge(st)}</div>'
                   f'<div class="help">{esc(spec.get("help", ""))}</div>'
                   f'<div class="meta"><span>default: {esc(_default_text(spec, st["default"]))}</span>'
                   f'<span class="applies {spec["applies"]}">{APPLIES[spec["applies"]]}</span></div></div>'
                   f'<div class="control">{_control(name, spec, st, devices)}<div class="error" hidden></div></div></div>')
            (folded if spec.get("advanced") else rows).append(row)
        if folded:
            rows.append(f'<details class="more"><summary>More: {len(folded)} rarely changed</summary>'
                        f'{"".join(folded)}</details>')
        count = sum(1 for n in changed if n.startswith(section + "."))
        badge = f'<span class="count" title="changed in this page">{count}</span>' if count else ""
        header = (f'<div class="card-head"><span class="icon">{icon}</span><div><h2>{esc(title)}{badge}</h2>'
                  f'<p>{esc(about)}</p></div></div>')
        if advanced:  # folded until opened (opened when it holds a change)
            cards.append(f'<details class="card advanced" id="{section}"{" open" if count else ""}><summary>{header}'
                         f'<span class="open-hint">Advanced · show</span></summary>{"".join(rows)}</details>')
        else:
            cards.append(f'<section class="card" id="{section}">{header}{"".join(rows)}</section>')
        nav.append(f'<a href="#{section}"><span>{icon}</span>{esc(title)}{badge}</a>')
    files = "".join(
        f'<span class="layer{" off" if not file.exists() else ""}" title="{esc(file)}">{esc(FILE_NAMES[label])}'
        f'{"" if file.exists() else " (none: optional)"}</span><span class="arrow">›</span>'
        for label, file in (("program", settings_file.PROGRAM_FILE), ("data", settings_file.SETTINGS_FILE)))
    layers = (f'<div class="layers"><span class="layer">Built-in defaults</span><span class="arrow">›</span>{files}'
              f'<span class="layer top">this page · {len(changed)} change{"s" if len(changed) != 1 else ""}</span></div>')
    return (f'<div class="settings-page"><nav class="settings-nav"><a href="#data"><span>🗂</span>Data and models</a>{"".join(nav)}</nav><div class="settings-main">'
            f'<div class="settings-head"><h1>Settings</h1><p class="muted">Changes save as you make them and are kept '
            f'in the archive; the settings files are never written. Each value says when it takes effect.</p>{layers}</div>'
            f'<section class="card health" id="health"><div class="card-head"><span class="icon">🩺</span><div><h2>This PC</h2>'
            f'<p>What the settings depend on.</p></div></div><div class="health-list" id="health-list">'
            f'<div class="muted">checking…</div></div></section>'
            f'<kept-data-folder id="data"></kept-data-folder>'
            f'<script type="module" src="/static/components/data-folder.js"></script>'
            f'{"".join(cards)}</div></div><div id="toast" class="toast" hidden></div>')


CSS = """
/* The viewer's main column is 760px with room for a chat's timeline rail; this page has no rail and needs more. */
body:has(.settings-page) main { max-width:1140px; padding-right:16px; }
.settings-page { display:grid; grid-template-columns:200px minmax(0, 1fr); gap:28px; max-width:1100px; margin:0 auto;
                 padding:8px 0 80px; }
.settings-main { container-type:inline-size; min-width:0; }  /* rows adapt to the cards' own width, not the window's */
@container (max-width: 640px) {
  .setting { grid-template-columns:1fr; gap:10px; } .control { align-items:stretch; }
  .control .error { text-align:left; } }
.settings-nav { position:sticky; top:calc(var(--header-height, 56px) + 16px); align-self:start; display:flex;
                flex-direction:column; gap:2px; }
.settings-nav a { display:flex; align-items:center; gap:10px; padding:7px 10px; border-radius:8px; color:var(--text);
                  text-decoration:none; font-size:14px; }
.settings-nav a:hover { background:var(--card); } .settings-nav a span:first-child { width:20px; text-align:center; }
.settings-head h1 { margin:4px 0 4px; font-size:28px; letter-spacing:-.01em; }
.layers { display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin:12px 0 18px; font-size:13px; }
.layer { padding:4px 10px; border-radius:999px; background:var(--card); border:1px solid var(--line); }
.layer.off { color:var(--muted); border-style:dashed; } .layer.top { border-color:var(--accent); color:var(--accent);
  font-weight:600; } .layers .arrow { color:var(--muted); }
.card { background:var(--card); border:1px solid var(--line); border-radius:16px; padding:6px 22px 10px;
        margin-bottom:18px; box-shadow:0 1px 2px rgba(0,0,0,.04), 0 6px 18px rgba(0,0,0,.04);
        scroll-margin-top:calc(var(--header-height, 56px) + 16px); }
.card-head { display:flex; gap:14px; align-items:flex-start; padding:14px 0 10px; }
.card-head .icon { font-size:24px; line-height:1; width:42px; height:42px; display:grid; place-items:center;
                     border-radius:12px; background:color-mix(in srgb, var(--accent) 12%, var(--card)); flex:none; }
.card h2 { margin:2px 0 2px; font-size:18px; display:flex; align-items:center; gap:8px; }
.card-head p { margin:0; color:var(--muted); font-size:13.5px; }
.count { font-size:11px; font-weight:700; background:var(--accent); color:var(--on-accent); border-radius:999px;
         padding:1px 7px; }
.card.advanced > summary { list-style:none; cursor:pointer; display:flex; align-items:center; justify-content:space-between; }
.card.advanced > summary::-webkit-details-marker { display:none; }
.open-hint { font-size:12px; color:var(--muted); border:1px solid var(--line); border-radius:999px; padding:3px 10px;
             white-space:nowrap; } .card.advanced[open] .open-hint { display:none; }
.setting { display:grid; grid-template-columns:minmax(0, 1fr) minmax(220px, 360px); gap:24px; padding:16px 0;
           border-top:1px solid var(--line); align-items:start; }
.setting.changed { box-shadow:inset 3px 0 0 var(--accent); padding-left:12px; margin-left:-12px; }
.setting .label { font-weight:600; font-size:14.5px; display:flex; flex-wrap:wrap; align-items:center; gap:8px; }
.setting .help { color:var(--muted); font-size:13px; margin-top:3px; line-height:1.45; }
.setting .meta { display:flex; flex-wrap:wrap; gap:10px; margin-top:6px; font-size:12px; color:var(--muted); }
.applies { border-radius:6px; padding:0 6px; background:var(--bg); } .applies.restart { color:var(--warn); }
.source { font-size:11px; font-weight:600; border-radius:999px; padding:1px 8px; }
.source.page { background:color-mix(in srgb, var(--accent) 14%, var(--card)); color:var(--accent); }
.source.file { background:var(--bg); color:var(--muted); }
.reset { font:inherit; font-size:12px; border:0; background:none; color:var(--muted); text-decoration:underline;
         cursor:pointer; padding:0; } .reset:hover { color:var(--danger); }
.control { display:flex; flex-direction:column; align-items:flex-end; gap:6px; min-width:0; }
.control .error { color:var(--danger); font-size:12.5px; text-align:right; }
.control input[type=text], .control input[type=number], .control select, .list-editor input {
  font:inherit; font-size:14px; color:var(--text); background:var(--bg); border:1px solid var(--line);
  border-radius:9px; padding:7px 10px; outline:none; transition:border-color .12s, box-shadow .12s; }
.control input:focus, .control select:focus, .list-editor input:focus {
  border-color:var(--accent); box-shadow:0 0 0 3px color-mix(in srgb, var(--accent) 20%, transparent); }
.control input.wide { width:100%; }
.control textarea.prompt { width:100%; box-sizing:border-box; resize:vertical; font:13px/1.45 inherit; padding:6px 8px;
  border:1px solid var(--line); border-radius:6px; background:var(--bg); color:var(--text); } .mono { font-family:Consolas, ui-monospace, monospace !important; font-size:12.5px !important; }
.number { display:inline-flex; align-items:center; gap:8px; } .number input { width:110px; text-align:right; }
.unit { color:var(--muted); font-size:13px; min-width:56px; }
.switch { position:relative; display:inline-block; width:44px; height:26px; flex:none; }
.switch input { opacity:0; width:0; height:0; position:absolute; }
.switch .knob { position:absolute; inset:0; border-radius:999px; background:var(--line); cursor:pointer;
                transition:background .15s; }
.switch .knob::after { content:""; position:absolute; top:3px; left:3px; width:20px; height:20px; border-radius:50%;
                       background:#fff; box-shadow:0 1px 3px rgba(0,0,0,.25); transition:transform .15s; }
.switch input:checked + .knob { background:var(--accent); }
.switch input:checked + .knob::after { transform:translateX(18px); }
.switch input:focus-visible + .knob { box-shadow:0 0 0 3px color-mix(in srgb, var(--accent) 30%, transparent); }
.switch.small { width:36px; height:22px; } .switch.small .knob::after { width:16px; height:16px; }
.switch.small input:checked + .knob::after { transform:translateX(14px); }
.segmented { display:inline-flex; background:var(--bg); border:1px solid var(--line); border-radius:10px; padding:3px; gap:2px; }
.segmented button { font:inherit; font-size:13px; border:0; background:none; color:var(--muted); padding:5px 12px;
                    border-radius:7px; cursor:pointer; white-space:nowrap; }
.segmented button.on { background:var(--card); color:var(--text); font-weight:600; box-shadow:0 1px 3px rgba(0,0,0,.12); }
.order { list-style:none; margin:0; padding:0; width:100%; display:flex; flex-direction:column; gap:6px; }
.order li { display:flex; align-items:center; gap:10px; padding:8px 10px; border:1px solid var(--line);
            border-radius:10px; background:var(--bg); font-size:13px; cursor:grab; }
.order li.dragging { opacity:.5; } .order li.over { border-color:var(--accent); }
.order .grip { color:var(--muted); } .order-text { color:var(--muted); display:flex; flex-direction:column; }
.order .module-test { margin-left:auto; flex:none; font:inherit; font-size:12px; border:1px solid var(--line);
  background:var(--card); color:var(--text); border-radius:8px; padding:3px 10px; cursor:pointer; }
.order .module-test:hover { border-color:var(--accent); }
.module-state { font-size:12px; } .module-state.ok { color:var(--ok); } .module-state.warn { color:var(--warn); }
.module-state code { display:block; white-space:pre-wrap; margin-top:2px; color:var(--text); }
.module-samples { display:grid; grid-template-columns:repeat(auto-fill, minmax(180px, 1fr)); gap:8px; margin-top:6px; }
.module-sample { border:1px solid var(--line); border-radius:8px; padding:6px; background:var(--bg); color:var(--text); }
.module-sample img { width:100%; max-height:160px; object-fit:contain; display:block; margin-bottom:4px; }
.module-sample pre { white-space:pre-wrap; font:12px/1.35 inherit; margin:0 0 4px; max-height:10em; overflow:auto; }
.order-text b { color:var(--text); font-size:13.5px; }
.list-editor { width:100%; display:flex; flex-direction:column; gap:8px; }
.list-editor .rows { display:flex; flex-direction:column; gap:8px; }
.row-item { display:flex; gap:8px; } .row-item .lang { width:56px; text-align:center; } .row-item .label { flex:1; min-width:0; }
.rule { display:flex; flex-direction:column; gap:6px; padding:10px; border:1px solid var(--line); border-radius:12px; min-width:0; }
/* an input keeps its built-in width (about 20 letters) unless min-width:0: it pushed the checkbox and ✕ out */
.rule-top { display:flex; gap:8px; align-items:center; min-width:0; } .rule-top .rule-name { flex:1; min-width:0; font-weight:600; }
.rule-top .check, .rule-top .remove, .row-item .remove { flex:none; }
.rule .rule-match, .rule .rule-mirror { width:100%; box-sizing:border-box; min-width:0; }
.check { font-size:12.5px; color:var(--muted); display:flex; gap:5px; align-items:center; white-space:nowrap; }
.remove { border:0; background:none; color:var(--muted); cursor:pointer; font-size:14px; padding:4px 6px; border-radius:6px; }
.remove:hover { color:var(--danger); background:var(--bg); }
.list-actions { display:flex; justify-content:space-between; gap:8px; }
.list-actions button, .settings-page button.primary { font:inherit; font-size:13px; border:1px solid var(--line);
  background:var(--card); color:var(--text); padding:6px 12px; border-radius:9px; cursor:pointer; }
.list-actions button.primary { background:var(--accent); color:var(--on-accent); border-color:var(--accent); font-weight:600; }
.tester { margin-top:4px; } .tester input { width:100%; } .test-result { font-size:12.5px; margin-top:6px; word-break:break-all; }
.health-list { display:grid; grid-template-columns:repeat(auto-fill, minmax(230px, 1fr)); gap:10px; padding:4px 0 12px; align-items:start; }
.health-item { display:flex; gap:10px; padding:10px 12px; border-radius:12px; background:var(--bg); align-items:flex-start; }
.health-item .dot { width:10px; height:10px; border-radius:50%; margin-top:5px; flex:none; }
.health-item.ok .dot { background:var(--ok); } .health-item.warn .dot { background:#e0a400; } .health-item.off .dot { background:var(--line); }
.health-text { flex:1; min-width:0; } .health-item .what { display:block; font-size:13.5px; }
.health-item .detail { display:block; font-size:12.5px; color:var(--muted); overflow-wrap:anywhere; }
.health-item .fix { margin-top:8px; font-size:12.5px; color:var(--muted); }
.health-item .fix pre { margin:4px 0 0; padding:8px 10px; border-radius:8px; background:var(--card); border:1px solid var(--line);
  color:var(--text); font-size:12px; white-space:pre-wrap; overflow-wrap:anywhere; user-select:all; }
.health-item .fix button { margin-top:6px; font:inherit; font-size:12px; padding:3px 10px; border-radius:8px;
  border:1px solid var(--line); background:var(--card); color:var(--text); cursor:pointer; }
.health-item:has(.fix) { grid-column:1 / -1; }
.more { border-top:1px solid var(--line); } .more > summary { cursor:pointer; padding:12px 0; color:var(--muted); font-size:13px; }
.toast { position:fixed; left:50%; bottom:calc(24px + env(safe-area-inset-bottom, 0px)); transform:translateX(-50%);
         background:var(--text); color:var(--bg); padding:9px 16px; border-radius:10px; font-size:13.5px;
         box-shadow:0 8px 24px rgba(0,0,0,.2); z-index:20; }
.toast.error { background:var(--danger); color:#fff; }
@media (max-width: 900px) { .settings-page { grid-template-columns:1fr; } .settings-nav { display:none; } }
"""

SCRIPT = r"""
(() => {
  const page = document.querySelector('.settings-page');
  if (!page) return;
  const token = document.querySelector('meta[name="kept-token"]').content;
  const toast = document.getElementById('toast');
  let toastTimer = 0;
  const say = (text, error) => {
    toast.textContent = text; toast.className = 'toast' + (error ? ' error' : ''); toast.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { toast.hidden = true; }, error ? 5000 : 2200);
  };
  const applies = {sync: 'applies to the next sync', now: 'applies now', restart: 'applies after a restart'};
  const send = async (name, body) => {
    const row = document.getElementById('s-' + name);
    const error = row && row.querySelector('.error');
    const response = await fetch('/api/settings', {method: 'POST', headers: {'Content-Type': 'application/json',
      'X-Token': token}, body: JSON.stringify({name, ...body})});
    const answer = await response.json();
    if (!response.ok) {
      if (error) { error.textContent = answer.error; error.hidden = false; }
      say(answer.error, true);
      return null;
    }
    if (error) error.hidden = true;
    say((body.reset ? 'Reset · ' : 'Saved · ') + applies[answer.applies]);
    return answer;
  };
  const reload = () => setTimeout(() => location.reload(), 600);  // badges, defaults, counts: drawn by the server
  const valueOf = el => {
    const type = el.dataset.type;
    if (el.type === 'checkbox') return el.checked;
    if (type === 'list') return el.value.split(',').map(s => s.trim()).filter(Boolean);
    if (type === 'int' && el.tagName === 'SELECT') return parseInt(el.value, 10);
    if (type === 'int' || type === 'bytes' || type === 'float') {
      const n = parseFloat(el.value) * parseFloat(el.dataset.scale || '1');
      return type === 'float' ? n : Math.round(n);
    }
    return el.value;
  };
  page.addEventListener('change', async e => {
    const el = e.target;
    if (el.closest('.order') || el.closest('.list-editor')) {
      if (el.closest('.order')) saveOrder(el.closest('.order'));
      return;
    }
    if (!el.dataset.name) return;
    if (await send(el.dataset.name, {value: valueOf(el)})) reload();
  });
  page.addEventListener('click', async e => {
    const seg = e.target.closest('.segmented button');
    if (seg) {
      const group = seg.parentElement;
      if (await send(group.dataset.name, {value: seg.dataset.value})) reload();
      return;
    }
    const reset = e.target.closest('.reset');
    if (reset) {
      const name = reset.closest('.setting').id.slice(2);
      if (await send(name, {reset: true})) reload();
      return;
    }
    const editor = e.target.closest('.list-editor');
    if (!editor) return;
    if (e.target.closest('.remove')) { e.target.closest('.row-item, .rule').remove(); return; }
    if (e.target.closest('.add')) {
      const rows = editor.querySelector('.rows');
      const template = rows.firstElementChild;
      const fresh = template ? template.cloneNode(true) : null;
      if (fresh) { fresh.querySelectorAll('input').forEach(i => { if (i.type === 'checkbox') i.checked = false; else i.value = ''; }); rows.append(fresh); fresh.querySelector('input').focus(); }
      return;
    }
    if (e.target.closest('.save')) {
      const value = editor.dataset.kind === 'translations'
        ? [...editor.querySelectorAll('.row-item')].map(r => ({language: r.querySelector('.lang').value.trim(), label: r.querySelector('.label').value.trim()}))
            .filter(t => t.language)
        : [...editor.querySelectorAll('.rule')].map(r => ({name: r.querySelector('.rule-name').value.trim(),
            match: r.querySelector('.rule-match').value.trim(), mirror: r.querySelector('.rule-mirror').value.trim(),
            refresh_original: r.querySelector('.refresh').checked})).filter(r => r.name || r.match || r.mirror);
      if (await send(editor.dataset.name, {value})) reload();
    }
  });
  // ordered sources: drag to reorder, switch to include
  const saveOrder = list => send(list.dataset.name, {value: [...list.querySelectorAll('li')]
    .filter(li => li.querySelector('input').checked).map(li => li.dataset.value)}).then(ok => ok && reload());
  let dragged = null;
  page.addEventListener('dragstart', e => { const li = e.target.closest('.order li'); if (!li) return;
    dragged = li; li.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; });
  page.addEventListener('dragover', e => { const li = e.target.closest('.order li');
    if (!li || !dragged || li.parentElement !== dragged.parentElement) return; e.preventDefault();
    const box = li.getBoundingClientRect(); li.parentElement.insertBefore(dragged, e.clientY < box.top + box.height / 2 ? li : li.nextSibling); });
  page.addEventListener('dragend', () => { if (!dragged) return; dragged.classList.remove('dragging');
    const list = dragged.parentElement; dragged = null; saveOrder(list); });
  // the mirror tester
  let testTimer = 0;
  page.addEventListener('input', e => {
    const input = e.target.closest('.test-url');
    if (!input) return;
    clearTimeout(testTimer);
    testTimer = setTimeout(async () => {
      const out = input.parentElement.querySelector('.test-result');
      if (!input.value.trim()) { out.textContent = ''; return; }
      const found = await (await fetch('/api/mirror-test?url=' + encodeURIComponent(input.value.trim()))).json();
      out.textContent = found.length ? found.map(f => f.rule + ': ' + f.mirror).join('\n') : 'No rule matches this link.';
    }, 250);
  });
  // the PC's health, asked after the page is drawn (vulkaninfo and the OCR check take a moment)
  fetch('/api/settings/health').then(r => r.json()).then(items => {
    const list = document.getElementById('health-list');
    list.replaceChildren(...items.map(item => {
      const box = document.createElement('div');
      box.className = 'health-item ' + item.state;
      // classes, not 'div span': the box is a div itself, so that matched the dot (the detail spilled out of it)
      box.innerHTML = '<span class="dot"></span><div class="health-text"><b class="what"></b>' +
                      '<span class="detail"></span></div>';
      box.querySelector('.what').textContent = item.what;
      box.querySelector('.detail').textContent = item.detail;
      if (item.commands && item.commands.length) {
        // the fix: which program, then the lines to paste into it
        const fix = document.createElement('div');
        fix.className = 'fix';
        fix.append('To fix it, run in ' + item.where + ':');
        const pre = document.createElement('pre');
        pre.textContent = item.commands.join('\n');
        const copy = document.createElement('button');
        copy.type = 'button';
        copy.textContent = 'Copy';
        copy.addEventListener('click', () => navigator.clipboard.writeText(pre.textContent).then(
          () => { copy.textContent = 'Copied'; setTimeout(() => copy.textContent = 'Copy', 1500); },
          () => { copy.textContent = 'Select the text and copy it'; }));
        fix.append(pre, copy);
        box.querySelector('.health-text').append(fix);
      }
      return box;
    }));
  });
})();

// Modules (D068): each one's check beside it; Test runs it now (one that asks a site asks it now).
(() => {
  const show = (li, data) => {
    const box = li.querySelector('.module-state');
    if (!box) return;
    box.className = 'module-state ' + (data.state || '');
    box.textContent = (data.state === 'ok' ? '\u2713 ' : data.state === 'warn' ? '\u26a0 ' : '') + (data.detail || '');
    for (const command of data.commands || []) {
      box.append(Object.assign(document.createElement('code'), {textContent: command}));
    }
    if (data.samples && data.samples.length) {  // an OCR engine's test: what it read in your pictures
      const grid = Object.assign(document.createElement('div'), {className: 'module-samples'});
      for (const sample of data.samples) {
        const card = Object.assign(document.createElement('div'), {className: 'module-sample'});
        card.append(Object.assign(document.createElement('img'), {src: sample.url, loading: 'lazy', alt: ''}),
          Object.assign(document.createElement('pre'), {textContent: sample.text || '(no text)'}),
          Object.assign(document.createElement('div'), {className: 'muted',
            textContent: (sample.description ? sample.description + ' · ' : '') + sample.seconds + ' s'
                         + (sample.cut ? ' · a loop was cut' : '')}));
        grid.append(card);
      }
      box.append(grid);
    }
  };
  const check = async (button, live) => {
    const li = button.closest('li');
    try {
      const url = `/api/modules/test?point=${encodeURIComponent(button.dataset.point)}&key=${encodeURIComponent(button.dataset.key)}${live ? '&live=1' : ''}`;
      show(li, await (await fetch(url)).json());
    } catch (err) { show(li, {state: 'warn', detail: 'the viewer did not answer'}); }
  };
  document.addEventListener('click', e => {
    const button = e.target.closest && e.target.closest('.module-test');
    if (!button) return;
    e.preventDefault();
    e.stopPropagation();
    button.textContent = 'Testing\u2026';
    check(button, true).finally(() => { button.textContent = 'Test'; });
  }, true);
  document.querySelectorAll('.module-test').forEach(b => check(b, false));  // local checks at once, no sites asked
})();
"""
