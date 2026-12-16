"""A message as data (D100): the body its card draws in the browser (<kept-message>) and `kept messages get` prints,
one format for the page, the command line and the assistants. Text keeps Telegram's formatting as entities (offsets
and lengths in UTF-16 code units, as JavaScript counts); a file is its address in the viewer (/media/<sha256>), or
why it is not there."""

import sqlite3
from dataclasses import dataclass
from typing import Any, Callable

FAILED, GONE = "failed:", "gone:"  # a file's "address" when its download failed, or Telegram no longer has it

MediaUrl = Callable[[str], str | None]  # a file's unique id -> its address, FAILED/GONE + why, or None



@dataclass(frozen=True)
class CardContext:
    """What a module's card part (D101: its `card-parts` service) is given besides its capture: the message's other
    captures, the address of a file by its unique id, Instant Views archived by address, the files shown already."""
    caps: list
    media_url: MediaUrl
    iv_by_url: dict[str, str]
    shown: set[str]

def file_urls(db: sqlite3.Connection, chat_id: int, message_ids: list[int]) -> dict[tuple[int, str], str]:
    """(message id, file unique id) -> its address when stored, else FAILED or GONE and the error."""
    if not message_ids:
        return {}
    marks = ",".join("?" * len(message_ids))
    found: dict[tuple[int, str], str] = {}
    for message_id, unique_id, sha, status, error in db.execute(
            f"SELECT message_id, unique_id, sha256, status, error FROM message_files WHERE chat_id = ? AND "
            f"message_id IN ({marks}) AND status IN ('stored', 'failed', 'gone')", (chat_id, *message_ids)):
        if status == "stored":
            found[(message_id, unique_id)] = f"/media/{sha}"
        else:
            found.setdefault((message_id, unique_id), (GONE if status == "gone" else FAILED)
                             + (error or "unknown error").removeprefix("TDLib error "))
    return found


def text(formatted: dict[str, Any] | None) -> dict[str, Any] | None:
    """Telegram's formattedText as {text, entities: [{offset, length, type (Bold, TextUrl...), url?, language?}]}."""
    if not formatted or not formatted.get("text"):
        return None
    entities = []
    for e in formatted.get("entities") or []:
        kind = e.get("type") or {}
        entity = {"offset": int(e.get("offset", 0)), "length": int(e.get("length", 0)),
                  "type": kind.get("@type", "").removeprefix("textEntityType")}
        entity.update({k: kind[k] for k in ("url", "language") if kind.get(k)})
        entities.append(entity)
    return {"text": formatted["text"], "entities": entities}


def _unique_id(file_obj: dict[str, Any] | None) -> str:
    return ((file_obj or {}).get("remote") or {}).get("unique_id", "")


def _largest(photo: dict[str, Any] | None) -> dict[str, Any]:
    return max((photo or {}).get("sizes") or [], key=lambda s: s.get("width", 0) * s.get("height", 0), default={})


def where(url: str | None) -> dict[str, str]:
    """A file's place: {"url"}, {"failed": why} (retried by the next sync), {"gone": why}, or {} (not downloaded)."""
    if not url:
        return {}
    if url.startswith(GONE):
        return {"gone": url[len(GONE):]}
    if url.startswith(FAILED):
        return {"failed": url[len(FAILED):]}
    return {"url": url}


def media(content: dict[str, Any], media_url: MediaUrl) -> dict[str, Any] | None:
    """The message's own file: its type, place, size on screen and name."""
    kind = content.get("@type", "")
    if kind == "messagePhoto":
        size = _largest(content.get("photo"))
        return {"type": "photo", **where(media_url(_unique_id(size.get("photo")))), "width": size.get("width"),
                "height": size.get("height")}
    if kind in ("messageVideo", "messageAnimation"):
        holder = content.get("video") or content.get("animation") or {}
        return {"type": "video" if kind == "messageVideo" else "animation",
                **where(media_url(_unique_id(holder.get("video") or holder.get("animation")))),
                "width": holder.get("width"), "height": holder.get("height")}
    if kind == "messageVideoNote":
        return {"type": "round", **where(media_url(_unique_id((content.get("video_note") or {}).get("video"))))}
    if kind in ("messageAudio", "messageVoiceNote"):
        holder = content.get("audio") or content.get("voice_note") or {}
        return {"type": "audio" if kind == "messageAudio" else "voice",
                **where(media_url(_unique_id(holder.get("audio") or holder.get("voice")))),
                "name": holder.get("title") or holder.get("file_name") or ""}
    if kind == "messageDocument":
        document = content.get("document") or {}
        return {"type": "document", **where(media_url(_unique_id(document.get("document")))),
                "name": document.get("file_name") or "document"}
    if kind == "messageSticker":
        sticker = content.get("sticker") or {}
        fmt = (sticker.get("format") or {}).get("@type", "").removeprefix("stickerFormat").lower()
        return {"type": "sticker", **where(media_url(_unique_id(sticker.get("sticker")))), "format": fmt,
                "emoji": sticker.get("emoji") or "🙂"}
    return None


COMPACT = {"Chat": "channel or group", "User": "person", "ChannelBoost": "boost", "SupergroupBoost": "boost"}


def preview(found: dict[str, Any] | None, media_url: MediaUrl, shown: set[str] | frozenset[str] = frozenset()
            ) -> dict[str, Any] | None:
    """A link preview as Telegram built it: the site, title, author, description (with its entities), its file,
    where the file goes (`large`, `media_above`), whether Telegram has an Instant View of the page. `shown`: the
    addresses of the files the message shows itself; a preview carrying the same one says so (`same`). A Telegram
    channel's, person's or boost link's preview is `compact` (one line that opens)."""
    if not found:
        return None
    kind = found.get("type") or {}
    out: dict[str, Any] = {"type": kind.get("@type", "").removeprefix("linkPreviewType")}
    out.update({key: found[name] for key, name in (("url", "url"), ("site", "site_name"), ("title", "title"),
                                                    ("author", "author")) if found.get(name)})
    if said := text(found.get("description")):
        out["description"] = said
    file = None
    video = kind.get("video") or kind.get("animation")
    document = kind.get("document") or {}
    if video:
        file = {"type": "animation" if "animation" in kind else "video",
                **where(media_url(_unique_id(video.get("video") or video.get("animation")))),
                "width": video.get("width"), "height": video.get("height")}
    elif document.get("document") and str(document.get("mime_type") or "").startswith("image/"):
        file = {"type": "picture", **where(media_url(_unique_id(document.get("document"))))}  # a picture as a file
    elif document.get("document"):  # a link to a file: Telegram kept the file
        file = {"type": "document", **where(media_url(_unique_id(document.get("document")))),
                "name": document.get("file_name") or "document",
                "size": int((document.get("document") or {}).get("size") or 0)}
    elif kind.get("photo"):
        size = _largest(kind.get("photo"))
        file = {"type": "photo", **where(media_url(_unique_id(size.get("photo")))), "width": size.get("width"),
                "height": size.get("height")}
    if file:
        if file.get("url") and file["url"] in shown and file["type"] != "document":
            file["same"] = True  # the message's own file again: said, not shown twice
        out["file"] = file
    if found.get("show_large_media") or not found.get("has_large_media"):
        out["large"] = True
    if found.get("show_media_above_description"):
        out["media_above"] = True
    if found.get("instant_view_version"):
        out["iv"] = True
    if out["type"] in COMPACT:
        out["compact"] = COMPACT[out["type"]]
    return out


def transcript(content: dict[str, Any]) -> dict[str, Any] | None:
    """Telegram's transcript of a voice or round-video message: its text, or what it has so far."""
    result = ((content.get("voice_note") or content.get("video_note") or {}).get("speech_recognition_result")) or {}
    if result.get("@type") == "speechRecognitionResultText":
        return {"text": result.get("text", "")}
    if result.get("@type") == "speechRecognitionResultPending" and result.get("partial_text"):
        return {"text": result["partial_text"], "pending": True}
    return None


def body(message: dict[str, Any], media_url: MediaUrl) -> dict[str, Any]:
    """What the message holds: its kind (Text, Photo, Video, VoiceNote...), its text or caption, its file, Telegram's
    transcript, and `above` (the caption above the media, or a text's link preview above the text)."""
    content = message.get("content") or {}
    kind = content.get("@type", "")
    if kind == "tgsyncSelfDestructing":  # the API terms: not archived; what it was
        return {"kind": "SelfDestructing", "was": content.get("was", "").removeprefix("message").lower() or "message"}
    found: dict[str, Any] = {"kind": kind.removeprefix("message") or "Unknown"}
    if said := text(content.get("text")) or text(content.get("caption")):
        found["text"] = said
    if file := media(content, media_url):
        found["file"] = file
    if heard := transcript(content):
        found["transcript"] = heard
    if kind == "messageText" and (shown := preview(content.get("link_preview"), media_url)):
        found["preview"] = shown
    above = (content.get("show_caption_above_media") or (content.get("link_preview_options") or {}).get("show_above_text")
             or (content.get("link_preview") or {}).get("show_above_text"))
    if above:
        found["above"] = True
    return found
