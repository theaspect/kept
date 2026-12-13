"""Finding the files a message carries: its media, and the media of its link preview (any of the 41 types).

Walks the content generically instead of listing every content type, so new TDLib types are covered too. A `photo`
contributes only its largest size; thumbnails and other small helper images are skipped.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

SKIPPED_KEYS = {"thumbnail", "minithumbnail", "outline", "premium_animation", "album_cover_minithumbnail",
                "storyboards", "alternative_videos"}


@dataclass(frozen=True)
class FileRef:
    role: str           # path inside the content, e.g. "photo", "video", "link_preview.type.photo"
    file_id: int        # TDLib's local id
    unique_id: str      # permanent
    size: int
    mime: str
    remote_id: str = ""  # permanent; renews a session-bound file_id via getRemoteFile


def _largest(photo: dict[str, Any]) -> dict[str, Any] | None:
    sizes = photo.get("sizes") or []
    best = max(sizes, key=lambda s: (s.get("width", 0) * s.get("height", 0), s.get("photo", {}).get("size", 0)),
               default=None)
    return best.get("photo") if best else None


def _ref(role: str, file: dict[str, Any], mime: str) -> FileRef | None:
    remote = file.get("remote") or {}
    unique_id = remote.get("unique_id", "")
    if not unique_id:
        return None
    return FileRef(role, file["id"], unique_id, file.get("size") or file.get("expected_size") or 0, mime,
                   remote.get("id", ""))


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
        if key in SKIPPED_KEYS or key.startswith("@"):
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


def find_remote_id(value: Any, unique_id: str) -> str:
    """The remote id of the file with this unique id anywhere inside a TDLib object, or ''."""
    if isinstance(value, dict):
        remote = value.get("remote") if value.get("@type") == "file" else None
        if remote and remote.get("unique_id") == unique_id and remote.get("id"):
            return remote["id"]
        children = value.values()
    elif isinstance(value, list):
        children = value
    else:
        return ""
    for child in children:
        found = find_remote_id(child, unique_id)
        if found:
            return found
    return ""
