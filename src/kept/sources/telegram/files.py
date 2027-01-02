"""Finding the files a message carries: its media, and the media of its link preview (any of the 41 types).

Walks the content generically instead of listing every content type, so new TDLib types are covered too. A `photo`
contributes only its largest size; thumbnails and other small helper images are skipped, but a `thumbnail` that is a
whole photo (an embedded player's picture in a link preview: YouTube's, Spotify's) is the preview's picture and kept.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

SKIPPED_KEYS = {
    "thumbnail",
    "minithumbnail",
    "outline",
    "premium_animation",
    "album_cover_minithumbnail",
    "storyboards",
    "alternative_videos",
}


@dataclass(frozen=True)
class FileRef:
    role: str  # path inside the content, e.g. "photo", "video", "link_preview.type.photo"
    file_id: int  # TDLib's local id
    unique_id: str  # permanent
    size: int
    mime: str
    remote_id: str = ""  # permanent; renews a session-bound file_id via getRemoteFile


def _largest(photo: dict[str, Any]) -> dict[str, Any] | None:
    sizes = photo.get("sizes") or []
    best = max(
        sizes, key=lambda s: (s.get("width", 0) * s.get("height", 0), s.get("photo", {}).get("size", 0)), default=None
    )
    return best.get("photo") if best else None


def _ref(role: str, file: dict[str, Any], mime: str) -> FileRef | None:
    remote = file.get("remote") or {}
    unique_id = remote.get("unique_id", "")
    if not unique_id:
        return None
    return FileRef(
        role, file["id"], unique_id, file.get("size") or file.get("expected_size") or 0, mime, remote.get("id", "")
    )


def _walk(value: Any, path: str, mime: str) -> Iterator[FileRef]:
    if isinstance(value, list):
        for item in value:
            yield from _walk(item, path, mime)
        return
    if not isinstance(value, dict):
        return
    kind = value.get("@type")
    if kind == "photo":
        file = _largest(value)
        ref = _ref(path or "photo", file, "image/jpeg") if file else None
        if ref:
            yield ref
        return
    if kind == "file":
        ref = _ref(path or "file", value, mime)
        if ref:
            yield ref
        return
    mime = value.get("mime_type", mime)
    for key, child in value.items():
        if key.startswith("@"):
            continue
        if key in SKIPPED_KEYS and not (
            key == "thumbnail" and isinstance(child, dict) and child.get("@type") == "photo"
        ):
            continue
        yield from _walk(child, f"{path}.{key}" if path else key, mime)


def files_in(value: Any, role_prefix: str = "") -> list[FileRef]:
    """Every file anywhere in a TDLib object (an Instant View page, a link preview), once each (by unique id)."""
    seen: dict[str, FileRef] = {}
    for ref in _walk(value, role_prefix, ""):
        seen.setdefault(ref.unique_id, ref)
    return list(seen.values())


def files_of(message: dict[str, Any]) -> list[FileRef]:
    """Every file in the message's content, once each (by unique id)."""
    return files_in(message.get("content") or {})


KINDS = (
    ("animation", "GIF"),
    ("video_note", "round video"),
    ("voice", "voice message"),
    ("video", "video"),
    ("photo", "photo"),
    ("audio", "audio"),
    ("sticker", "sticker"),
    ("document", "document"),
)


def describe_role(role: str, mirror_name: str = "") -> str:
    """'FixupX video', 'preview photo', 'Instant View photo', 'document'... from a file's role in its message."""
    kind = next((name for key, name in KINDS if key in role), "file")
    if role.startswith("mirror_preview"):
        return f"{mirror_name or 'mirror'} {kind}"
    if role.startswith("link_preview"):
        return f"preview {kind}"
    if role.startswith("instant_view") or ".instant_view" in role:
        return f"Instant View {kind}"
    return kind


def find_file(value: Any, unique_id: str) -> dict[str, Any] | None:
    """The TDLib file object with this unique id anywhere inside a TDLib object, or None."""
    if isinstance(value, dict):
        remote = value.get("remote") if value.get("@type") == "file" else None
        if remote and remote.get("unique_id") == unique_id:
            return value
        children = value.values()
    elif isinstance(value, list):
        children = value
    else:
        return None
    for child in children:
        found = find_file(child, unique_id)
        if found:
            return found
    return None


def find_remote_id(value: Any, unique_id: str) -> str:
    """The remote id of the file with this unique id anywhere inside a TDLib object, or ''."""
    found = find_file(value, unique_id)
    return (found or {}).get("remote", {}).get("id") or ""
