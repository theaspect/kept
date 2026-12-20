"""An X (Twitter) data export, read in place (D115): the ZIP X gives under Settings → Your account → Download an
archive of your data. Nothing is extracted by the archive's own paths (members are read by name, media copied out
one at a time under names of our own), and a member over MAX_MEMBER is refused.

Its `data/manifest.js` names who it belongs to, when X made it, and every data file of each kind (a kind can come
in parts: `tweets.js`, `tweets-part1.js`), each a JavaScript assignment around a JSON array:
`window.YTD.tweets.part0 = [ … ]`. Media live in each kind's `mediaDirectory`, named `<post or message id>-<name>`.
"""

import json
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

MAX_MEMBER = 4 << 30  # bytes: a member bigger than this is not read (a video of hours, or a damaged archive)

# the kinds kept imports (Q124): the manifest's data type -> what they are
KINDS = {
    "tweets": "posts",
    "deletedTweets": "deleted posts",
    "communityTweet": "community posts",
    "noteTweet": "long posts' full text",
    "like": "likes",
    "directMessages": "direct messages",
    "directMessagesGroup": "group messages",
}


class NotAnExport(ValueError):
    """The file is not an X data export kept can read: why, in words."""


def _x_time(text: str) -> int:
    """'Mon Dec 15 10:00:00 +0000 2026' (posts) or '2026-12-15T10:00:00.000Z' (messages, the manifest): Unix time."""
    if not text:
        return 0
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return int(datetime.strptime(text.replace("Z", "+0000"), fmt).timestamp())
        except ValueError:
            continue
    return 0


class Export:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        try:
            self.zip = zipfile.ZipFile(self.path)
        except (zipfile.BadZipFile, OSError) as e:
            raise NotAnExport(f"{self.path.name} is not a ZIP file kept can open ({e})") from None
        self.members = {i.filename: i for i in self.zip.infolist()}
        if "data/manifest.js" not in self.members:
            self.zip.close()
            raise NotAnExport(f"{self.path.name} has no data/manifest.js: not an X data export")
        manifest = self._json("data/manifest.js")
        user, info = manifest.get("userInfo") or {}, manifest.get("archiveInfo") or {}
        self.account_id = str(user.get("accountId") or "")
        self.username = str(user.get("userName") or "")
        self.display_name = str(user.get("displayName") or "")
        self.generated = _x_time(str(info.get("generationDate") or ""))
        self.partial = bool(info.get("isPartialArchive"))
        self.types: dict[str, Any] = manifest.get("dataTypes") or {}
        if not self.account_id or not self.generated:
            self.zip.close()
            raise NotAnExport(f"{self.path.name}: its manifest names no account or no date")

    def close(self) -> None:
        self.zip.close()

    def __enter__(self) -> "Export":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def generated_iso(self) -> str:
        return datetime.fromtimestamp(self.generated, UTC).isoformat(timespec="seconds")

    def _member(self, name: str) -> zipfile.ZipInfo:
        info = self.members.get(name)
        if info is None:
            raise NotAnExport(f"{self.path.name}: {name} is named in its manifest but missing")
        if info.file_size > MAX_MEMBER:
            raise NotAnExport(f"{self.path.name}: {name} is {info.file_size:,} bytes, more than kept reads")
        return info

    def _json(self, name: str) -> Any:
        text = self.zip.read(self._member(name)).decode("utf-8-sig", errors="replace")
        start = text.find("=")
        if start < 0:
            raise NotAnExport(f"{self.path.name}: {name} is not X's `window.YTD… = [ … ]`")
        return json.loads(text[start + 1 :])

    def files_of(self, kind: str) -> list[str]:
        return [f["fileName"] for f in (self.types.get(kind) or {}).get("files") or [] if f.get("fileName")]

    def declared(self, kind: str) -> int:
        """How many records the manifest says the kind has (0 when it has none)."""
        return sum(int(f.get("count") or 0) for f in (self.types.get(kind) or {}).get("files") or [])

    def records(self, kind: str) -> Iterator[dict[str, Any]]:
        for name in self.files_of(kind):
            if name in self.members:
                for record in self._json(name) or []:
                    if isinstance(record, dict):
                        yield record

    def media(self, kind: str) -> dict[str, list[zipfile.ZipInfo]]:
        """Each post's or message's files in the kind's media folder, by its id (the name's part before '-')."""
        folder = (self.types.get(kind) or {}).get("mediaDirectory")
        found: dict[str, list[zipfile.ZipInfo]] = {}
        if not folder:
            return found
        prefix = folder.rstrip("/") + "/"
        for name, info in self.members.items():
            if name.startswith(prefix) and not info.is_dir():
                owner = name[len(prefix) :].split("-", 1)[0]
                if owner.isdigit():
                    found.setdefault(owner, []).append(info)
        for files in found.values():
            files.sort(key=lambda i: i.filename)
        return found

    def open_member(self, info: zipfile.ZipInfo) -> IO[bytes]:
        self._member(info.filename)
        return self.zip.open(info)

    def summary(self) -> dict[str, Any]:
        """What the export holds, read without importing anything: for the import page's first look (a dry run)."""
        posts = list(self.records("tweets"))
        kinds = {"posts": 0, "replies": 0, "reposts": 0}
        times = []
        for record in posts:
            tweet = record.get("tweet") or {}
            kinds[
                "reposts"
                if (tweet.get("full_text") or "").startswith("RT @")
                else "replies"
                if tweet.get("in_reply_to_status_id_str")
                else "posts"
            ] += 1
            if when := _x_time(tweet.get("created_at") or ""):
                times.append(when)
        conversations = list(self.records("directMessages")) + list(self.records("directMessagesGroup"))
        media = [
            i
            for kind in ("tweets", "directMessages", "directMessagesGroup", "deletedTweets", "communityTweet")
            for files in self.media(kind).values()
            for i in files
        ]
        return {
            "file": self.path.name,
            "account": {"id": self.account_id, "username": self.username, "name": self.display_name},
            "generated": self.generated_iso,
            "partial": self.partial,
            "posts": kinds,
            "first": min(times, default=0),
            "last": max(times, default=0),
            "likes": self.declared("like"),
            "deleted": self.declared("deletedTweets"),
            "community": self.declared("communityTweet"),
            "conversations": len(conversations),
            "messages": sum(len((c.get("dmConversation") or {}).get("messages") or []) for c in conversations),
            "media_files": len(media),
            "media_bytes": sum(i.file_size for i in media),
        }
