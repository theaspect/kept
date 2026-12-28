"""The pictures' items in the archive (D231): their chat and ids, and how the core reads them (the item, the card's
body, the search words), from the raw record the import keeps.

A raw picture: {"@source": "pictures", "kind": "photo" | "video", "chat_id", "id", "date" (its place on the timeline:
taken, else added), "sha256", "files": [{"key", "type", "width", "height"}], "paths": [{"path" (with the imported
folder's name: "Photos/Trips/2019/Italy/IMG_0412.jpg"), "folder" (under the imported folder: "Trips/2019/Italy"),
"name", "created", "modified", "size", "import"}], "added" (the earliest creation date of its files), "taken"
(folder.taken: at, wall, precision, from, offset) or null, "said" (exif.of_file: camera, size, location)}.

One item per distinct content: the same bytes in two folders are one picture with both paths. Its id is its place
on the timeline in milliseconds × 1024 plus ten bits of its hash (below 2^53, which a browser's numbers hold), given
once: a later import that dates it otherwise keeps it.
"""

from datetime import datetime
from typing import Any

from kept.core.message_data import MediaUrl, where
from kept.sources.pictures import folder
from kept.store import items

# its chats' ids (D115, D217): a band of its own, below Telegram's and apart from X's
BAND = (-6_999_999_999_999_999, -6_000_000_000_000_000)
SITE = "Pictures"


def chat_id(source_no: int) -> int:
    return BAND[1] - source_no * 1000


def message_id(at: int, sha256: str) -> int:
    return at * 1000 * 1024 + int(sha256[:4], 16) % 1024


def key_of(sha256: str) -> str:
    """The picture's file in message_files (its unique id): the same bytes are one file."""
    return f"pictures:{sha256}"


def folders(raw: dict[str, Any]) -> list[str]:
    """The folders it was found in, under the imported folder ("Trips/2019/Italy"), each once."""
    return list(dict.fromkeys(p["folder"] for p in raw.get("paths") or [] if p.get("folder")))


def _day(at: int) -> str:
    moment = datetime.fromtimestamp(at)  # this PC's time, as every date shown
    return f"{moment.day} {moment:%B %Y}"


def _taken_line(raw: dict[str, Any]) -> str:
    taken = raw.get("taken")
    if not taken:
        return "No date taken: shown on the day it was added"
    moment = datetime.fromtimestamp(int(taken["at"]))
    source = {
        "camera": "the camera's date",
        "video": "the video's own date",
        "name": "from the file's name",
        "folder": "from the folder's name",
    }.get(taken.get("from"), "")
    precision = taken.get("precision")
    if precision == "year":
        return f"Taken in {moment.year}, {source}"
    if precision == "month":
        return f"Taken in {moment:%B %Y}, {source}"
    if precision == "day":
        return f"Taken on {_day(int(taken['at']))}, {source} (no time)"
    return f"Taken: {source}" + (f", at UTC{taken['offset']}" if taken.get("offset") else "")


def caption(raw: dict[str, Any]) -> str:
    """What the card says under the picture: where it was, when it was taken and added, the camera."""
    said = raw.get("said") or {}
    lines = [f"📁 {p['path']}" for p in raw.get("paths") or []]
    lines.append(_taken_line(raw))
    if raw.get("added"):
        lines.append(f"Added on {_day(int(raw['added']))} (the file's creation date)")
    camera = " ".join(dict.fromkeys(str(said.get(k) or "").strip() for k in ("make", "model") if said.get(k)))
    if camera:
        lines.append(f"Camera: {camera}" + (", has location" if said.get("gps") else ""))
    elif said.get("gps"):
        lines.append("Has location")
    return "\n".join(lines)


# ---------------------------------------------------------------- what the core asks of an item


def item_of(raw: dict[str, Any]) -> items.Item:
    return items.Item(
        chat=int(raw.get("chat_id") or 0),
        id=int(raw.get("id") or 0),
        time=int(raw.get("date") or 0),
        edited=0,
        kind=raw.get("kind") or "photo",
        text="",  # a picture has no text of its own: its words are its folders' and name's (index_text)
        tags=tuple(f"folder:{f}" for f in folders(raw)),
    )


def body(raw: dict[str, Any], media_url: MediaUrl) -> dict[str, Any]:
    """The card's body (message_data's format): the picture, then where it came from and its dates."""
    files = [
        {
            "type": f.get("type") or "photo",
            **where(media_url(f.get("key") or "")),
            **({"width": f["width"], "height": f["height"]} if f.get("width") and f.get("height") else {}),
            **(
                {"name": (raw.get("paths") or [{}])[0].get("name") or "document"} if f.get("type") == "document" else {}
            ),
        }
        for f in raw.get("files") or []
    ]
    found: dict[str, Any] = {
        "kind": (raw.get("kind") or "photo").capitalize(),
        "text": {"text": caption(raw), "entities": []},
    }
    if files:
        found["file"] = files[0]
    return found


def index_text(raw: dict[str, Any]) -> tuple[str, str]:
    """Its searchable words: its folders' names (not a camera's), its files' names (not one a camera made up)."""
    words: list[str] = []
    for path in raw.get("paths") or []:
        words += folder.folder_words(str(path.get("folder") or "").split("/"))
        words.append(folder.name_words(str(path.get("name") or "")))
    said = raw.get("said") or {}
    words += [str(said[k]) for k in ("make", "model") if said.get(k)]
    return " ".join(dict.fromkeys(w for w in words if w)), ""


def version_change(this: dict[str, Any], before: dict[str, Any] | None) -> str:
    if before is None:
        return "as imported from a folder"
    if len(this.get("paths") or []) > len(before.get("paths") or []):
        return "found in another folder too"
    return "changed in a later import"


def links_of(raw: dict[str, Any]) -> list[str]:
    return []


def files_of(raw: dict[str, Any]) -> list:
    return []  # its files come with the import: nothing to download


def message_link(raw: dict[str, Any]) -> dict[str, str]:
    return {"number": "", "href": "", "site": SITE}  # a picture has no address anywhere else


def web_link(chat: int, message: int) -> str | None:
    return None


def file_role(role: str, mirror_name: str = "") -> str:
    return {"pictures.photo": "picture", "pictures.video": "video", "pictures.document": "document"}.get(
        role, role.removeprefix("pictures.")
    )
