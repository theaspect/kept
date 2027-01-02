"""Telegram's messages as the card's data (D100) and as neutral items (D060): what only Telegram knows how to read in
its JSON. Published by its manifest; the core asks through store/items.py (`item`, `body`, `preview`, `change`).
Text keeps Telegram's formatting as entities, offsets and lengths in UTF-16 code units (as JavaScript counts)."""

import base64
import json
import sqlite3
from typing import Any

from kept.core.message_data import MediaUrl, where
from kept.sources.telegram import instant_view, raw_messages
from kept.store import items

KINDS = {
    "messageText": "text",
    "messageRichMessage": "text",  # D199: a post of blocks
    "messagePhoto": "photo",
    "messageVideo": "video",
    "messageAnimation": "animation",
    "messageVideoNote": "round",
    "messageAudio": "audio",
    "messageVoiceNote": "voice",
    "messageDocument": "document",
    "messageSticker": "sticker",
    "tgsyncSelfDestructing": "self-destructing",
}


def item_of(message: dict[str, Any]) -> items.Item:
    """The message as the core reads it: its times, kind, text, album, the message it answers, where it was
    forwarded from."""
    content = message.get("content") or {}
    kind = content.get("@type", "")
    formatted = content.get("text") or content.get("caption") or {}
    preview = content.get("link_preview") or {}
    return items.Item(
        chat=int(message.get("chat_id") or 0),
        id=int(message.get("id") or 0),
        time=int(message.get("date") or 0),
        edited=int(message.get("edit_date") or 0),
        kind=KINDS.get(kind) or kind.removeprefix("message").lower() or "message",
        text=(formatted.get("text") if isinstance(formatted, dict) else "") or raw_messages.rich_message_text(content),
        title=str(preview.get("title") or ""),
        previewed=bool(preview),
        group=int(message.get("media_album_id") or 0),
        reply=_reply(message),
        forward=_forward(message),
        hashtags=tuple(hashtags_of(message)),
        transcribed=_transcribed(content),
        sender=_sender(message),
    )


def _sender(message: dict[str, Any]) -> str:
    """Who sent it: "user:ID" or "chat:ID" (a channel's post, or a group's admin posting as the group)."""
    sender = message.get("sender_id") or {}
    if sender.get("@type") == "messageSenderUser":
        return f"user:{sender.get('user_id')}"
    if sender.get("@type") == "messageSenderChat":
        return f"chat:{sender.get('chat_id')}"
    return ""


def hashtags_in(formatted_json: str | None) -> list[str]:
    """Hashtags Telegram marked in a formatted text (JSON), lowercase, without '#'. Only the message's own text:
    a hashtag in a link preview's description is not the user's."""
    if not formatted_json:
        return []
    formatted = json.loads(formatted_json)
    units = (formatted.get("text") or "").encode("utf-16-le")  # entity offsets count UTF-16 code units
    found = []
    for entity in formatted.get("entities") or []:
        if (entity.get("type") or {}).get("@type") == "textEntityTypeHashtag":
            start, length = int(entity.get("offset", 0)), int(entity.get("length", 0))
            tag = units[2 * start : 2 * (start + length)].decode("utf-16-le", errors="replace").lstrip("#").lower()
            if tag:
                found.append(tag)
    return list(dict.fromkeys(found))


def hashtags_of(message: dict[str, Any]) -> list[str]:
    """Hashtags of a TDLib message (its text or caption)."""
    content = message.get("content") or {}
    formatted = content.get("text") or content.get("caption")
    return hashtags_in(json.dumps(formatted)) if isinstance(formatted, dict) else []


def _transcribed(content: dict[str, Any]) -> bool:
    result = ((content.get("voice_note") or content.get("video_note") or {}).get("speech_recognition_result")) or {}
    return result.get("@type") == "speechRecognitionResultText"


def _reply(message: dict[str, Any]) -> items.Reply | None:
    reply = message.get("reply_to") or {}
    if reply.get("@type") != "messageReplyToMessage":
        return None
    quote = (reply.get("quote") or {}).get("text")
    return items.Reply(
        chat=int(reply.get("chat_id") or 0),
        id=int(reply.get("message_id") or 0),
        quote=text(quote) if isinstance(quote, dict) else None,
    )


def _forward(message: dict[str, Any]) -> items.Forward | None:
    info = message.get("forward_info")
    if not info:
        return None
    origin = info.get("origin") or {}
    kind, when = origin.get("@type", ""), int(info.get("date") or 0)
    if kind in ("messageOriginChannel", "messageOriginChat"):
        chat = int(origin.get("chat_id") or origin.get("sender_chat_id") or 0)
        signature = origin.get("author_signature") or ""
        original = (
            (chat, int(origin["message_id"]))
            if kind == "messageOriginChannel" and chat and origin.get("message_id")
            else None
        )
        return items.Forward(
            key=f"chat:{chat}" + (f":{signature}" if signature else ""),
            kind="chat",
            chat=chat,
            signature=signature,
            time=when,
            original=original,
        )
    if kind == "messageOriginHiddenUser":
        name = origin.get("sender_name") or "hidden user"
        return items.Forward(key=f"hidden:{name}", kind="hidden", name=name, time=when)
    if kind == "messageOriginUser":
        user = int(origin.get("sender_user_id") or 0)
        return items.Forward(key=f"user:{user}", kind="user", user=user, time=when)
    return items.Forward(key="unknown", kind="unknown", time=when)


def _reaction_label(reaction_type: dict[str, Any]) -> str:
    kind = reaction_type.get("@type", "")
    if kind == "reactionTypeEmoji":
        return reaction_type.get("emoji", "?")
    return "⭐" if kind == "reactionTypePaid" else "✨"  # paid stars, or a custom emoji (its picture is not kept)


def numbers_of(state: dict[str, Any] | None) -> dict[str, Any]:
    """A message's numbers as Telegram last gave them: views, forwards, replies, reactions [(label, count)], pinned."""
    state = state or {}
    info = state.get("interaction_info") or {}
    return {
        "views": int(info.get("view_count") or 0),
        "forwards": int(info.get("forward_count") or 0),
        "replies": int((info.get("reply_info") or {}).get("reply_count") or 0),
        "reactions": [
            (_reaction_label(r.get("type") or {}), int(r.get("total_count") or 0))
            for r in (info.get("reactions") or {}).get("reactions") or []
        ],
        "pinned": bool(state.get("is_pinned")),
    }


def web_link(chat_id: int, message_id: int) -> str | None:
    """t.me link of a message in a channel or supergroup, from ids alone (works for members of private ones).
    TDLib message ids are the server's id shifted by 20 bits; supergroup chat ids are -100 followed by their id."""
    if chat_id > -1000000000000:
        return None
    return f"https://t.me/c/{-chat_id - 1000000000000}/{message_id >> 20}"


def public_link(username: str, message_id: int) -> str:
    """The message's public address (D200): t.me/<username>/<number> in a channel or group with a public username,
    which opens for anyone, not only its members."""
    return f"https://t.me/{username}/{message_id >> 20}"


def chat_link(db: sqlite3.Connection, chat_id: int) -> str:
    """Where Telegram opens a chat (D173, the home page's ↗; the user: "add telegram link somewhere to the right of
    name"), or '' where its ids give none: a person by their @username (t.me) or their id (tg://user, the app); a
    channel or supergroup at its newest kept message (t.me/c: works for its members, public or not). Saved
    Messages, basic groups and secret chats have no address of their own."""
    row = db.execute("SELECT kind, raw FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
    if row is None:
        return ""
    kind, raw = row[0], row[1]
    if kind == "private":
        import json

        user_id = int(((json.loads(raw or "{}").get("type") or {}).get("user_id")) or 0)
        if not user_id:
            return ""
        name = db.execute("SELECT username FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return f"https://t.me/{name[0]}" if name and name[0] else f"tg://user?id={user_id}"
    if kind not in ("channel", "supergroup"):
        return ""
    newest = db.execute("SELECT max(message_id) FROM messages WHERE chat_id = ?", (chat_id,)).fetchone()[0]
    return web_link(chat_id, newest or 1 << 20) or ""


def message_link(message: dict[str, Any]) -> dict[str, str]:
    """The card's number and its link in Telegram: the server's message number (TDLib's id shifted by 20 bits), and
    a t.me address where a chat has one from its ids alone (channels and supergroups)."""
    chat_id, message_id = int(message.get("chat_id") or 0), int(message.get("id") or 0)
    return {
        "number": str(message_id >> 20) if message_id else "",
        "href": web_link(chat_id, message_id) or "",
        "site": "Telegram",
    }


def picture_preview(message: dict[str, Any]) -> tuple[bytes, float] | None:
    """(the preview's JPEG bytes, the picture's width/height) of a photo, video or GIF message, or None."""
    content = message.get("content") or {}
    kind = content.get("@type")
    if kind == "messagePhoto":
        photo = content.get("photo") or {}
        sizes = photo.get("sizes") or []
        if not sizes:
            return None
        big = max(sizes, key=lambda s: s.get("width", 0) * s.get("height", 0))
        width, height, mini = big.get("width", 0), big.get("height", 0), photo.get("minithumbnail")
    elif kind in ("messageVideo", "messageAnimation"):
        media = content.get("video" if kind == "messageVideo" else "animation") or {}
        width, height, mini = media.get("width", 0), media.get("height", 0), media.get("minithumbnail")
    elif kind == "messageText":  # a link preview's photo, video or GIF stands for the message's picture
        shown = (content.get("link_preview") or {}).get("type") or {}
        media = shown.get("video") or shown.get("animation") or shown.get("photo") or {}
        if media.get("sizes"):  # a photo
            return picture_preview({"content": {"@type": "messagePhoto", "photo": media}})
        width, height, mini = media.get("width", 0), media.get("height", 0), media.get("minithumbnail")
    else:
        return None
    if not mini or not mini.get("data") or not width or not height:
        return None
    return base64.b64decode(mini["data"]), width / height


def _without_preview(message: dict[str, Any]) -> dict[str, Any]:
    content = dict(raw_messages.canonical(message).get("content") or {})
    content.pop("link_preview", None)
    return content


def version_change(this: dict[str, Any], before: dict[str, Any] | None) -> str:
    """How a version came about, from the one before it: 'first seen', 'edited by the sender', 'link preview rebuilt
    by Telegram' (new copies of its files under new ids, D054) or 'filled in by Telegram'."""
    if before is None:
        return "first seen"
    if this.get("edit_date") != before.get("edit_date"):
        return "edited by the sender"
    if _without_preview(this) == _without_preview(before):
        return "link preview rebuilt by Telegram"
    return "filled in by Telegram"


def text(formatted: dict[str, Any] | None) -> dict[str, Any] | None:
    """Telegram's formattedText as {text, entities: [{offset, length, type (Bold, TextUrl...), url?, language?}]}."""
    if not formatted or not formatted.get("text"):
        return None
    entities = []
    for e in formatted.get("entities") or []:
        kind = e.get("type") or {}
        entity = {
            "offset": int(e.get("offset", 0)),
            "length": int(e.get("length", 0)),
            "type": kind.get("@type", "").removeprefix("textEntityType"),
        }
        entity.update({k: kind[k] for k in ("url", "language") if kind.get(k)})
        entities.append(entity)
    return {"text": formatted["text"], "entities": entities}


def placed(media_url: MediaUrl, unique_id: str) -> dict[str, Any]:
    """A file's place for its card (message_data.where), and its `fetch` while it is not there but Telegram still has it
    (not downloaded yet, left out by the chat's settings, or failed): the card's Download asks for it by that."""
    found = where(media_url(unique_id))
    if unique_id and not ({"url", "gone", "away"} & found.keys()):  # away: stored, on a disk not answering now
        found["fetch"] = unique_id  # not "key": X's preview files have one of their own
    return found


def _unique_id(file_obj: dict[str, Any] | None) -> str:
    return ((file_obj or {}).get("remote") or {}).get("unique_id", "")


def _player_picture(kind: dict[str, Any]) -> dict[str, Any] | None:
    """An embedded player's picture (linkPreviewTypeEmbeddedVideoPlayer, ...AudioPlayer, ...AnimationPlayer: YouTube's
    and Spotify's previews), a whole photo Telegram names its `thumbnail`."""
    thumbnail = kind.get("thumbnail") or {}
    return thumbnail if thumbnail.get("@type") == "photo" else None


def _largest(photo: dict[str, Any] | None) -> dict[str, Any]:
    return max((photo or {}).get("sizes") or [], key=lambda s: s.get("width", 0) * s.get("height", 0), default={})


def media(content: dict[str, Any], media_url: MediaUrl) -> dict[str, Any] | None:
    """The message's own file: its type, place, size on screen and name."""
    kind = content.get("@type", "")
    if kind == "messagePhoto":
        size = _largest(content.get("photo"))
        return {
            "type": "photo",
            **placed(media_url, _unique_id(size.get("photo"))),
            "width": size.get("width"),
            "height": size.get("height"),
        }
    if kind in ("messageVideo", "messageAnimation"):
        holder = content.get("video") or content.get("animation") or {}
        return {
            "type": "video" if kind == "messageVideo" else "animation",
            **placed(media_url, _unique_id(holder.get("video") or holder.get("animation"))),
            "width": holder.get("width"),
            "height": holder.get("height"),
        }
    if kind == "messageVideoNote":
        return {"type": "round", **placed(media_url, _unique_id((content.get("video_note") or {}).get("video")))}
    if kind in ("messageAudio", "messageVoiceNote"):
        holder = content.get("audio") or content.get("voice_note") or {}
        return {
            "type": "audio" if kind == "messageAudio" else "voice",
            **placed(media_url, _unique_id(holder.get("audio") or holder.get("voice"))),
            "name": holder.get("title") or holder.get("file_name") or "",
        }
    if kind == "messageDocument":
        document = content.get("document") or {}
        return {
            "type": "document",
            **placed(media_url, _unique_id(document.get("document"))),
            "name": document.get("file_name") or "document",
        }
    if kind == "messageSticker":
        sticker = content.get("sticker") or {}
        fmt = (sticker.get("format") or {}).get("@type", "").removeprefix("stickerFormat").lower()
        return {
            "type": "sticker",
            **placed(media_url, _unique_id(sticker.get("sticker"))),
            "format": fmt,
            "emoji": sticker.get("emoji") or "🙂",
        }
    return None


COMPACT = {"Chat": "channel or group", "User": "person", "ChannelBoost": "boost", "SupergroupBoost": "boost"}


def preview(
    found: dict[str, Any] | None,
    media_url: MediaUrl,
    shown: set[str] | frozenset[str] = frozenset(),
    post: bool = False,
) -> dict[str, Any] | None:
    """A link preview as Telegram built it: the site, title, author, description (with its entities), its file,
    where the file goes (`large`, `media_above`), whether Telegram has an Instant View of the page. `shown`: the
    addresses of the files the message shows itself; a preview carrying the same one says so (`same`). A Telegram
    channel's, person's or boost link's preview is `compact` (one line that opens). A page's picture is small beside
    the text; a `post`'s (a mirror's preview of a post: the picture is the post's own) as large as Telegram asks."""
    if not found:
        return None
    kind = found.get("type") or {}
    out: dict[str, Any] = {"type": kind.get("@type", "").removeprefix("linkPreviewType")}
    out.update(
        {
            key: found[name]
            for key, name in (("url", "url"), ("site", "site_name"), ("title", "title"), ("author", "author"))
            if found.get(name)
        }
    )
    if said := text(found.get("description")) or text({"text": kind.get("caption")}):
        out["description"] = said
    if album := kind.get("media"):  # a post's pictures and videos (linkPreviewTypeAlbum), each with its own reading
        out["files"] = [f for f in (_album_file(m, media_url, shown) for m in album) if f]
    file: dict[str, Any] | None = None
    video = kind.get("video") or kind.get("animation")
    document = kind.get("document") or {}
    if video:
        file = {
            "type": "animation" if "animation" in kind else "video",
            **placed(media_url, _unique_id(video.get("video") or video.get("animation"))),
            "width": video.get("width"),
            "height": video.get("height"),
        }
    elif document.get("document") and str(document.get("mime_type") or "").startswith("image/"):
        file = {"type": "picture", **placed(media_url, _unique_id(document.get("document")))}  # a picture as a file
    elif document.get("document"):  # a link to a file: Telegram kept the file
        file = {
            "type": "document",
            **placed(media_url, _unique_id(document.get("document"))),
            "name": document.get("file_name") or "document",
            "size": int((document.get("document") or {}).get("size") or 0),
        }
    elif photo := kind.get("photo") or _player_picture(kind):
        size = _largest(photo)
        file = {
            "type": "photo",
            **placed(media_url, _unique_id(size.get("photo"))),
            "width": size.get("width"),
            "height": size.get("height"),
        }
    if file:
        if file.get("url") and file["url"] in shown and file["type"] != "document":
            file["same"] = True  # the message's own file again: said, not shown twice
        out["file"] = file
    # a page's picture is small, beside the text (D265: Telegram asks most pages' banners large, the user "to the
    # right"); a post's picture, a video or a GIF large as Telegram asks
    if found.get("show_large_media") and (post or (file or {}).get("type") != "photo"):
        out["large"] = True
    if found.get("show_media_above_description"):
        out["media_above"] = True
    if found.get("instant_view_version"):
        out["iv"] = True
    if out["type"] in COMPACT:
        out["compact"] = COMPACT[out["type"]]
    return out


def _album_file(
    media_item: dict[str, Any], media_url: MediaUrl, shown: set[str] | frozenset[str]
) -> dict[str, Any] | None:
    """One picture or video of an album preview (linkPreviewAlbumMediaPhoto, ...Video)."""
    if media_item.get("photo"):
        size = _largest(media_item["photo"])
        file = {
            "type": "photo",
            **placed(media_url, _unique_id(size.get("photo"))),
            "width": size.get("width"),
            "height": size.get("height"),
        }
    elif media_item.get("video"):
        video = media_item["video"]
        file = {
            "type": "video",
            **placed(media_url, _unique_id(video.get("video"))),
            "width": video.get("width"),
            "height": video.get("height"),
        }
    else:
        return None
    if file.get("url") and file["url"] in shown:
        file["same"] = True
    return file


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
    transcript, and `above` (the caption above the media, or a text's link preview above the text); a rich
    message's blocks as HTML (`page`)."""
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
    if kind == raw_messages.RICH:  # its blocks drawn as an Instant View's (D199)
        rich = content.get("message") or {}
        found["page"] = instant_view.page_blocks(rich.get("blocks"), media_url)
        if rich.get("is_rtl"):
            found["rtl"] = True
        if rich.get("is_full") is False:  # Telegram's start of it only: the whole could not be had
            found["part"] = True
    above = (
        content.get("show_caption_above_media")
        or (content.get("link_preview_options") or {}).get("show_above_text")
        or (content.get("link_preview") or {}).get("show_above_text")
    )
    if above:
        found["above"] = True
    return found
