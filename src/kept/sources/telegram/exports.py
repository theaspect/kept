"""Telegram exports, read (D140): Telegram Desktop's chat export, JSON (`result.json`) or HTML (`messages*.html`), and
the daily notes Obsidian's Telegram plugin writes (Markdown with front matter naming the day's first and last message
id); each a folder or a .zip. Read in place, nothing written. Whatever the format, `Export.messages` gives one shape:
Telegram's message id where the format has it, the time, who sent it, the text with TDLib's entities (UTF-16
offsets), its files (paths inside the export), the message it answers, where it was forwarded from.

What a format lacks stays empty: HTML names people but gives no ids; the notes give no seconds, and a message's id
only when the day's count fills its id range."""

import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import IO, Any


class NotAnExport(Exception):
    """The path holds no Telegram export kept can read: the plain reason."""


@dataclass
class File:
    kind: str  # photo, video, animation, voice, round, audio, document, sticker
    path: str  # inside the export, "/"-separated
    width: int = 0
    height: int = 0
    duration: int = 0
    mime: str = ""
    name: str = ""  # a document's or a song's own name


@dataclass
class Message:
    id: int  # Telegram's message number (the server's); 0 when the export does not say
    date: int  # Unix time
    sender: str = ""  # the name shown
    sender_ref: str = ""  # "user123" or "channel123" (JSON only)
    text: str = ""
    entities: list[dict[str, Any]] = field(default_factory=list)  # TDLib textEntity objects
    files: list[File] = field(default_factory=list)
    reply_to: int = 0
    forward_name: str = ""
    forward_ref: str = ""
    forward_date: int = 0
    edited: int = 0
    note: str = ""  # what it held that kept cannot show as itself (a poll, a place, a file left out)
    day_first: int = 0  # the notes: the day's first message id, for a stand-in id (`id` 0)
    place: int = 0  # its place within that day


def u16(text: str) -> int:
    """Length in UTF-16 code units, as Telegram counts offsets."""
    return len(text.encode("utf-16-le")) // 2


def entity(offset: int, length: int, kind: str, **extra: Any) -> dict[str, Any]:
    return {
        "@type": "textEntity",
        "offset": offset,
        "length": length,
        "type": {"@type": f"textEntityType{kind}", **extra},
    }


# ---------------------------------------------------------------- where the files are: a folder or a .zip


class Files:
    """An export's files by their path inside it, from a folder or a .zip (its one top folder taken off)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.zip: zipfile.ZipFile | None = None
        self.infos: dict[str, zipfile.ZipInfo | Path]  # by path inside the export: a .zip's entries, or files
        if path.is_file() and path.suffix.lower() == ".zip":
            try:
                self.zip = zipfile.ZipFile(path)
            except zipfile.BadZipFile:
                raise NotAnExport(f"{path.name} is not a readable .zip") from None
            names = [n for n in self.zip.namelist() if not n.endswith("/")]
            tops = {n.split("/", 1)[0] for n in names}
            self.prefix = (tops.pop() + "/") if len(tops) == 1 and all("/" in n for n in names) else ""
            self.infos = {
                n[len(self.prefix) :]: info
                for info in self.zip.infolist()
                if not (n := info.filename).endswith("/") and n.startswith(self.prefix)
            }
        elif path.is_dir():
            self.root = path.resolve()
            self.infos = {p.relative_to(self.root).as_posix(): p for p in self.root.rglob("*") if p.is_file()}
        else:
            raise NotAnExport(f"{path} is neither a folder nor a .zip")

    def names(self) -> list[str]:
        return list(self.infos)

    def has(self, name: str) -> bool:
        return self._clean(name) in self.infos

    def size(self, name: str) -> int:
        info = self.infos.get(self._clean(name))
        if info is None:
            return 0
        if isinstance(info, zipfile.ZipInfo):
            return info.file_size
        return info.stat().st_size

    def open(self, name: str) -> IO[bytes]:
        clean = self._clean(name)
        if clean not in self.infos:  # only what the export lists: never a path outside it
            raise FileNotFoundError(name)
        info = self.infos[clean]
        if isinstance(info, Path):
            return open(info, "rb")
        if self.zip is None:
            raise ValueError(f"{name}: an entry of a .zip that is not open")  # entries come from self.zip alone
        return self.zip.open(info)

    def text(self, name: str) -> str:
        with self.open(name) as f:
            return f.read().decode("utf-8")

    @staticmethod
    def _clean(name: str) -> str:
        parts = [p for p in PurePosixPath(name.replace("\\", "/")).parts if p not in ("", ".")]
        return "/".join(parts)

    def close(self) -> None:
        if self.zip:
            self.zip.close()


# ---------------------------------------------------------------- JSON (result.json)

JSON_ENTITIES = {
    "bold": "Bold",
    "italic": "Italic",
    "code": "Code",
    "strikethrough": "Strikethrough",
    "underline": "Underline",
    "spoiler": "Spoiler",
    "link": "Url",
    "mention": "Mention",
    "hashtag": "Hashtag",
    "cashtag": "Cashtag",
    "bot_command": "BotCommand",
    "email": "EmailAddress",
    "phone": "PhoneNumber",
    "bank_card": "BankCardNumber",
    "blockquote": "BlockQuote",
}
JSON_KINDS = {
    "video_file": "video",
    "animation": "animation",
    "voice_message": "voice",
    "video_message": "round",
    "audio_file": "audio",
    "sticker": "sticker",
}
# a chat's kind in the export -> how TDLib numbers it
CHANNELS = ("public_supergroup", "private_supergroup", "public_channel", "private_channel")


def json_chat_id(kind: str, bare: int) -> int:
    if kind in CHANNELS:
        return -1000000000000 - bare
    if kind == "private_group":
        return -bare
    return bare


def _json_text(message: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    parts = message.get("text_entities")
    if parts is None:  # an old export: `text` alone, a string or a list of strings and {type, text}
        raw = message.get("text") or ""
        parts = [
            p if isinstance(p, dict) else {"type": "plain", "text": p}
            for p in (raw if isinstance(raw, list) else [raw])
        ]
    text, entities = "", []
    for part in parts:
        piece = part.get("text") or ""
        kind = part.get("type", "plain")
        start = u16(text)
        text += piece
        if not piece or kind in ("plain", "custom_emoji"):
            continue
        if kind == "text_link":
            entities.append(entity(start, u16(piece), "TextUrl", url=part.get("href") or ""))
        elif kind == "mention_name":
            entities.append(entity(start, u16(piece), "MentionName", user_id=int(part.get("user_id") or 0)))
        elif kind == "pre":
            entities.append(
                entity(start, u16(piece), "PreCode", language=part["language"])
                if part.get("language")
                else entity(start, u16(piece), "Pre")
            )
        elif kind in JSON_ENTITIES:
            entities.append(entity(start, u16(piece), JSON_ENTITIES[kind]))
    return text, entities


def _included(value: Any) -> bool:
    return isinstance(value, str) and bool(value) and not value.startswith("(File")


def _json_message(m: dict[str, Any]) -> Message:
    text, entities = _json_text(m)
    found = Message(
        id=int(m.get("id") or 0),
        date=int(m.get("date_unixtime") or 0),
        sender=m.get("from") or "",
        sender_ref=m.get("from_id") or "",
        text=text,
        entities=entities,
        reply_to=int(m.get("reply_to_message_id") or 0),
        forward_name=m.get("forwarded_from") or "",
        forward_ref=m.get("forwarded_from_id") or "",
        edited=int(m.get("edited_unixtime") or 0),
    )
    size = {"width": int(m.get("width") or 0), "height": int(m.get("height") or 0)}
    if _included(m.get("photo")):
        found.files.append(File("photo", m["photo"], width=size["width"], height=size["height"]))
    elif "photo" in m:
        found.note = "a photo the export left out"
    if _included(m.get("file")):
        kind = JSON_KINDS.get(m.get("media_type") or "", "document")
        name = m.get("file_name") or (m.get("title") and f"{m.get('performer') or ''} – {m['title']}".strip(" –")) or ""
        found.files.append(
            File(
                kind,
                m["file"],
                duration=int(m.get("duration_seconds") or 0),
                mime=m.get("mime_type") or "",
                name=name or PurePosixPath(m["file"]).name,
                **size,
            )
        )
    elif "file" in m:
        found.note = "a file the export left out"
    if poll := m.get("poll"):
        answers = "; ".join(a.get("text", "") for a in poll.get("answers") or [])
        found.note = f"a poll: {poll.get('question', '')} ({answers})"
    if place := m.get("location_information"):
        found.note = f"a place: {place.get('latitude')}, {place.get('longitude')}"
    if contact := m.get("contact_information"):
        found.note = (
            f"a contact: {contact.get('first_name', '')} {contact.get('last_name', '')} "
            f"{contact.get('phone_number', '')}".strip()
        )
    return found


# ---------------------------------------------------------------- HTML (messages.html, messages2.html, ...)

HTML_ENTITIES = {
    "strong": "Bold",
    "b": "Bold",
    "em": "Italic",
    "i": "Italic",
    "code": "Code",
    "s": "Strikethrough",
    "del": "Strikethrough",
    "u": "Underline",
    "blockquote": "BlockQuote",
    "pre": "Pre",
}
HTML_FILES = (
    ("photo_wrap", "photo"),
    ("video_file_wrap", "video"),
    ("animated_wrap", "animation"),
    ("sticker_wrap", "sticker"),
    ("media_voice_message", "voice"),
    ("media_video", "round"),
    ("media_audio_file", "audio"),
    ("media_file", "document"),
)
VOID = {"img", "br", "meta", "link", "input", "hr", "source", "wbr"}


def _html_time(title: str) -> int:
    """'16.09.2025 12:34:56 UTC+07:00' -> Unix time."""
    found = re.match(r"(\d\d\.\d\d\.\d{4} \d\d:\d\d:\d\d)(?: UTC([+-]\d\d:\d\d))?", title or "")
    if not found:
        return 0
    when = datetime.strptime(found.group(1) + (found.group(2) or "+00:00"), "%d.%m.%Y %H:%M:%S%z")
    return int(when.timestamp())


class _Page(HTMLParser):
    """One page of an HTML export: its messages, in order. A "joined" message (the same sender as the one before)
    names no sender: it takes the one before's."""

    def __init__(self, sender: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.messages: list[Message] = []
        self.title = ""
        self.stack: list[tuple[str, set[str]]] = []
        self.msg: Message | None = None
        self.depth = 0
        self.last_sender = sender
        self.grab: str | None = None  # "sender", "forward", "title", "duration", "file-name": plain text wanted
        self.grab_depth = 0
        self.grabbed = ""
        self.text_depth = 0  # inside div.text: formatted text
        self.open: list[tuple[str, int, dict[str, Any]]] = []  # formatting started: (kind, offset, extra)
        self.anchor: dict[str, str] | None = None
        self.file: File | None = None
        self.file_depth = 0

    # -- the stack of open elements
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        classes = set(a.get("class", "").split())
        if tag in VOID:
            self._void(tag, a, classes)
            return
        self.stack.append((tag, classes))
        depth = len(self.stack)
        if tag == "div" and "message" in classes and "default" in classes and a.get("id", "").startswith("message"):
            self.msg = Message(id=int(re.sub(r"\D", "", a["id"]) or 0), date=0, sender=self.last_sender)
            self.depth = depth
            return
        if tag == "div" and "text" in classes and "bold" in classes and self.msg is None and not self.title:
            self._start_grab("title", depth)
            return
        if self.msg is None:
            return
        if self.text_depth:
            self._format_start(self.msg, tag, a, classes)
            return
        if tag == "div" and {"date", "details"} <= classes and "pull_right" in classes and not self.msg.date:
            self.msg.date = _html_time(a.get("title", ""))
        elif tag == "span" and {"date", "details"} <= classes and self.grab == "forward":
            self.msg.forward_date = _html_time(a.get("title", ""))
            self._end_grab()
        elif tag == "div" and "from_name" in classes:
            self._start_grab("forward" if self._inside("forwarded") else "sender", depth)
        elif tag == "a" and "reply_to" in self._classes_above():
            if found := re.search(r"go_to_message(\d+)", a.get("href", "")):
                self.msg.reply_to = int(found.group(1))
        elif tag == "div" and "text" in classes and not self._inside("reply_to"):
            self.text_depth = depth
            if self.msg.text:
                self.msg.text += "\n"
        elif tag == "a" and (kind := next((k for c, k in HTML_FILES if c in classes), None)) and a.get("href"):
            self.file = File(kind, a["href"])
            self.file_depth = depth
            self.msg.files.append(self.file)
        elif self.file is not None and tag == "div" and "video_duration" in classes:
            self._start_grab("duration", depth)
        elif self.file is not None and tag == "div" and "title" in classes and self.file.kind in ("document", "audio"):
            self._start_grab("file-name", depth)
        elif tag == "div" and "media_poll" in classes:
            self.msg.note = "a poll"
        elif tag == "div" and "media_location" in classes:
            self.msg.note = "a place"
        elif tag == "div" and "media_contact" in classes:
            self.msg.note = "a contact"

    def _void(self, tag: str, a: dict[str, str], classes: set[str]) -> None:
        if self.msg is None:
            return
        if tag == "br" and self.text_depth:
            self.msg.text += "\n"
        elif tag == "img" and self.file is not None and (style := a.get("style", "")):
            w, h = re.search(r"width:\s*(\d+)", style), re.search(r"height:\s*(\d+)", style)
            if w and h:
                self.file.width, self.file.height = int(w.group(1)), int(h.group(1))

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID or not self.stack:
            return
        depth = len(self.stack)
        if self.grab and depth == self.grab_depth:
            self._end_grab()
        if self.text_depth and depth > self.text_depth:
            self._format_end(tag)
        if self.text_depth and depth == self.text_depth:
            self.text_depth = 0
        if self.file is not None and depth == self.file_depth:
            self.file = None
        if self.msg is not None and depth == self.depth:
            self._finish()
        self.stack.pop()

    def handle_data(self, data: str) -> None:
        if self.grab:
            self.grabbed += data
        elif self.text_depth and self.msg is not None:
            self.msg.text += re.sub(r"\s*\n\s*", "", data) if not data.strip() else data.replace("\n", "")

    # -- helpers
    def _inside(self, cls: str) -> bool:
        return any(cls in classes for _, classes in self.stack)

    def _classes_above(self) -> set[str]:
        return self.stack[-2][1] if len(self.stack) >= 2 else set()

    def _start_grab(self, what: str, depth: int) -> None:
        self.grab, self.grab_depth, self.grabbed = what, depth, ""

    def _end_grab(self) -> None:
        value = " ".join(self.grabbed.split())
        what, self.grab = self.grab, None
        if what == "title":
            self.title = value
        elif self.msg is None:
            return
        elif what == "sender":
            self.msg.sender = re.sub(r"\s+via @\w+$", "", value)
        elif what == "forward":
            self.msg.forward_name = re.sub(r"\s+via @\w+$", "", value)
        elif what == "duration" and self.file is not None:
            parts = [int(p) for p in value.split(":") if p.isdigit()]
            self.file.duration = sum(p * 60**i for i, p in enumerate(reversed(parts)))
        elif what == "file-name" and self.file is not None:
            self.file.name = value

    def _format_start(self, msg: Message, tag: str, a: dict[str, str], classes: set[str]) -> None:
        offset = u16(msg.text)
        if tag == "a":
            onclick = a.get("onclick", "")
            kind = (
                "Hashtag"
                if "ShowHashtag" in onclick
                else "Cashtag"
                if "ShowCashtag" in onclick
                else "BotCommand"
                if "SendBotCommand" in onclick
                else "a"
            )
            self.open.append((kind, offset, {"href": a.get("href", "")}))
        elif tag == "span" and "spoiler" in classes:
            self.open.append(("Spoiler", offset, {}))
        elif tag in HTML_ENTITIES:
            self.open.append((HTML_ENTITIES[tag], offset, {}))
        else:
            self.open.append(("", offset, {}))

    def _format_end(self, tag: str) -> None:
        msg = self.msg
        if not self.open or msg is None:  # formatting outside a message has nowhere to go
            return
        kind, offset, extra = self.open.pop()
        length = u16(msg.text) - offset
        if not kind or length <= 0:
            return
        if kind == "a":
            href = extra["href"]
            shown = msg.text[len(msg.text.encode("utf-16-le")) and 0 :]  # the anchor's text, below
            piece = _piece(msg.text, offset, length)
            if piece.startswith("@") and "t.me/" in href:
                msg.entities.append(entity(offset, length, "Mention"))
            elif href.startswith("mailto:"):
                msg.entities.append(entity(offset, length, "EmailAddress"))
            elif href.startswith("tel:"):
                msg.entities.append(entity(offset, length, "PhoneNumber"))
            elif href and (
                piece == href
                or "://" + piece.split("://")[-1] == href.split(":", 1)[-1][1:]
                or href.rstrip("/").endswith(piece.rstrip("/").split("://")[-1])
            ):
                msg.entities.append(entity(offset, length, "Url"))
            elif href:
                msg.entities.append(entity(offset, length, "TextUrl", url=href))
            del shown
            return
        msg.entities.append(entity(offset, length, kind))

    def _finish(self) -> None:
        m, self.msg = self.msg, None
        if m is None:
            return
        lead = len(m.text) - len(m.text.lstrip())
        if lead:
            cut = u16(m.text[:lead])
            m.entities = [{**e, "offset": e["offset"] - cut} for e in m.entities if e["offset"] >= cut]
        m.text = m.text.strip()
        end = u16(m.text)
        m.entities = [{**e, "length": min(e["length"], end - e["offset"])} for e in m.entities if e["offset"] < end]
        self.last_sender = m.sender
        self.messages.append(m)


def _piece(text: str, offset: int, length: int) -> str:
    units = text.encode("utf-16-le")
    return units[offset * 2 : (offset + length) * 2].decode("utf-16-le", errors="replace")


def _page_number(name: str) -> int:
    return int(re.sub(r"\D", "", PurePosixPath(name).stem) or 1)


# ---------------------------------------------------------------- Obsidian notes (Telegram plugin)

NOTE_HEAD = re.compile(r"^\*\*(?P<who>.+?)\*\*\s+\S\s+(?P<time>\d{1,2}:\d\d)\s*$", re.M)
FRONT = re.compile(r"\A---\n(?P<front>.*?)\n---\n", re.S)
EMBED = re.compile(r"!?\[\[([^\]|]+?)(?:\|[^\]]*)?\]\]")
MD_LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
KIND_OF_EXT = {
    ".jpg": "photo",
    ".jpeg": "photo",
    ".png": "photo",
    ".webp": "photo",
    ".mp4": "video",
    ".mov": "video",
    ".webm": "video",
    ".gif": "animation",
    ".ogg": "voice",
    ".oga": "voice",
    ".mp3": "audio",
    ".m4a": "audio",
    ".flac": "audio",
}


def _note_text(body: str) -> tuple[str, list[dict[str, Any]], list[str]]:
    """A note's message body: its text with links and bold as entities, and the files it embeds or links."""
    files = [m.group(1).strip() for m in EMBED.finditer(body)]
    body = EMBED.sub("", body)
    text, entities, at = "", [], 0
    for m in re.finditer(r"\[([^\]]*)\]\(([^)\s]+)\)|\*\*(.+?)\*\*", body):
        text += body[at : m.start()]
        start = u16(text)
        if m.group(3) is not None:
            text += m.group(3)
            entities.append(entity(start, u16(m.group(3)), "Bold"))
        else:
            shown, url = m.group(1), m.group(2)
            text += shown or url
            entities.append(
                entity(
                    start,
                    u16(shown or url),
                    "Url" if (shown or url) == url else "TextUrl",
                    **({} if (shown or url) == url else {"url": url}),
                )
            )
        at = m.end()
    text += body[at:]
    lead = len(text) - len(text.lstrip())
    cut = u16(text[:lead])
    text = text.strip()
    entities = [{**e, "offset": e["offset"] - cut} for e in entities if e["offset"] >= cut]
    return text, entities, files


def _notes(files: "Files") -> tuple[list[Message], str]:
    messages: list[Message] = []
    names = sorted(n for n in files.names() if n.lower().endswith(".md"))
    by_base = {PurePosixPath(n).name: n for n in files.names()}
    for name in names:
        raw = files.text(name).replace("\r\n", "\n")
        front = FRONT.match(raw)
        if not front:
            continue
        meta = dict(re.findall(r"^(\w+):\s*(.*?)\s*$", front.group("front"), re.M))
        if "first_message_id" not in meta or not re.match(r"\d{4}-\d\d-\d\d", meta.get("date", "")):
            continue
        first, last = int(meta["first_message_id"]), int(meta.get("last_message_id") or meta["first_message_id"])
        heads = list(NOTE_HEAD.finditer(raw, front.end()))
        exact = len(heads) == last - first + 1 == int(meta.get("message_count") or len(heads))
        for i, head in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(raw)
            body = re.sub(r"\n---\s*$", "", raw[head.end() : end].rstrip()).strip("\n")
            text, entities, linked = _note_text(body)
            hour, minute = (int(p) for p in head.group("time").split(":"))
            when = datetime.strptime(meta["date"][:10], "%Y-%m-%d").replace(hour=hour, minute=minute)
            m = Message(
                id=first + i if exact else 0,
                date=int(when.timestamp()),
                sender=head.group("who").strip(),
                text=text,
                entities=entities,
                day_first=first,
                place=i + 1,
            )
            for link in linked:
                path = link if files.has(link) else by_base.get(PurePosixPath(link).name, "")
                if path:
                    m.files.append(
                        File(
                            KIND_OF_EXT.get(PurePosixPath(path).suffix.lower(), "document"),
                            path,
                            name=PurePosixPath(path).name,
                        )
                    )
                else:
                    m.note = (m.note + "; " if m.note else "") + f"a file not in the notes' folder: {link}"
            messages.append(m)
    return messages, ""


# ---------------------------------------------------------------- the export


class Export:
    """One export, read: `format` (json, html, notes), `title` (the chat's name, "" when it does not say),
    `chat_id` (TDLib's id of the chat, JSON only), `messages` (in order), `service` (service lines skipped),
    `files` (its files). Use as a context manager."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.files = Files(self.path)
        self.title, self.chat_id, self.kind, self.service = "", None, "", 0
        names = self.files.names()
        try:
            if "result.json" in names:
                self.format = "json"
                self._json(json.loads(self.files.text("result.json")))
            elif pages := sorted((n for n in names if re.fullmatch(r"messages\d*\.html", n)), key=_page_number):
                self.format = "html"
                self._html(pages)
            elif any(n.lower().endswith(".md") for n in names):
                self.format = "notes"
                self.messages, _ = _notes(self.files)
                if not self.messages:
                    raise NotAnExport(
                        f"{self.path.name}: its Markdown notes are not the Telegram plugin's (no "
                        f"first_message_id in their front matter)"
                    )
            else:
                raise NotAnExport(f"{self.path.name} holds no result.json, messages.html or Telegram notes")
        except Exception:
            self.files.close()
            raise

    def _json(self, data: dict[str, Any]) -> None:
        if "messages" not in data:
            raise NotAnExport(
                f"{self.path.name}: result.json holds a whole account's export, not one chat's; "
                f"export one chat (its ⋮ menu → Export chat history)"
            )
        self.title = data.get("name") or ""
        self.kind = data.get("type") or ""
        if data.get("id"):
            self.chat_id = json_chat_id(self.kind, int(data["id"]))
        self.messages = []
        for m in data["messages"]:
            if m.get("type") != "message":
                self.service += 1
                continue
            self.messages.append(_json_message(m))

    def _html(self, pages: list[str]) -> None:
        self.messages, sender = [], ""
        for name in pages:
            page = _Page(sender)
            page.feed(self.files.text(name))
            page.close()
            self.title = self.title or page.title
            self.messages += page.messages
            sender = page.last_sender
            self.service += len(re.findall(r'class="message service"', self.files.text(name)))

    @property
    def made(self) -> str:
        """When the export was made: the date in its name (ChatExport_2026-04-29), else its newest message's day."""
        found = re.search(r"(\d{4}-\d\d-\d\d)", self.path.name)
        if found:
            return found.group(1)
        newest = max((m.date for m in self.messages), default=0)
        return datetime.fromtimestamp(newest).strftime("%Y-%m-%d") if newest else ""

    def file_paths(self) -> set[str]:
        return {f.path for m in self.messages for f in m.files}

    def summary(self) -> dict[str, Any]:
        """What it holds, for the dry run."""
        dates = [m.date for m in self.messages if m.date]
        paths = self.file_paths()
        present = [p for p in paths if self.files.has(p)]
        return {
            "format": self.format,
            "title": self.title,
            "kind": self.kind,
            "made": self.made,
            "messages": len(self.messages),
            "service": self.service,
            "with_ids": sum(1 for m in self.messages if m.id),
            "first": min(dates, default=0),
            "last": max(dates, default=0),
            "senders": len({m.sender for m in self.messages if m.sender}),
            "files": len(present),
            "files_missing": len(paths) - len(present),
            "bytes": sum(self.files.size(p) for p in present),
        }

    def __enter__(self) -> "Export":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.files.close()
