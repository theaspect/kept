"""Is there a newer kept? (D123) Asked of GitHub only when the user asks (the Status page's button, `kept version
check`): the newest published release of theaspect/kept, compared with this build by Semantic Versioning, and what
to download. Nothing is installed here: the answer says where the zip is and how to put it in place.

The request names no one: a generic User-Agent, no token, no cookie; GitHub learns this PC's address asked.
"""

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from kept.core import build

REPOSITORY = "theaspect/kept"
LATEST = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"  # the newest release, drafts and pre-releases not
RELEASES = f"https://github.com/{REPOSITORY}/releases"
WAIT = 15.0  # seconds before the question is given up


class CheckFailed(RuntimeError):
    """GitHub could not be asked, or answered something else than a release; the reason in words."""


def _ask(url: str = LATEST, timeout: float = WAIT) -> dict[str, Any] | None:
    """GitHub's answer about the newest release, or None when nothing is published yet."""
    request = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": "kept-update-check"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        if e.code in (403, 429):
            raise CheckFailed(
                "GitHub asks to wait before the next question (its limit for this address): try again in an hour"
            ) from None
        raise CheckFailed(f"GitHub answered {e.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise CheckFailed(f"GitHub could not be reached: {getattr(e, 'reason', e)}") from None
    except ValueError:
        raise CheckFailed("GitHub's answer could not be read") from None


def check(ask: Callable[[], dict[str, Any] | None] | None = None) -> dict[str, Any]:
    """{current, latest, newer, url, published, notes, asset: {name, url, bytes} or None, said}."""
    current = build.version()
    found = (ask or _ask)()  # looked up when called: a test replaces _ask
    if found is None:
        return {
            "current": current,
            "latest": None,
            "newer": False,
            "url": RELEASES,
            "published": "",
            "notes": "",
            "asset": None,
            "said": f"no release is published yet; this is kept {current}",
        }
    tag = str(found.get("tag_name") or "")
    latest = tag.removeprefix("v")
    try:
        newer = build.newer(latest, current)
    except ValueError:
        raise CheckFailed(f"the newest release's tag ({tag!r}) is not a version") from None
    zips = [a for a in found.get("assets") or [] if str(a.get("name", "")).endswith("-win64.zip")]
    asset = (
        {
            "name": zips[0]["name"],
            "url": zips[0].get("browser_download_url", ""),
            "bytes": int(zips[0].get("size") or 0),
        }
        if zips
        else None
    )
    said = (
        f"kept {latest} is available (you have {current})"
        if newer
        else f"kept {current} is the newest" + (f" (the newest published is {latest})" if latest != current else "")
    )
    return {
        "current": current,
        "latest": latest,
        "newer": newer,
        "url": found.get("html_url") or RELEASES,
        "published": str(found.get("published_at") or "")[:10],
        "notes": str(found.get("body") or ""),
        "asset": asset,
        "said": said,
    }


HOW = (
    "To update: download the zip, stop kept from its tray icon (right-click, Stop serve), unzip it, and replace the "
    "program folder with the new one. Your data is elsewhere and stays; the new version upgrades it on its first "
    "start, after a backup."
)


def command(rest: list[str]) -> int:
    """`kept version check`."""
    from kept.core import units

    try:
        found = check()
    except CheckFailed as e:
        print(f"Not checked: {e}.")
        return 1
    print(found["said"].capitalize() + ".")
    if not found["newer"]:
        return 0
    if found["asset"]:
        print(f"Download: {found['asset']['name']} ({units.size(found['asset']['bytes'])}): {found['asset']['url']}")
    print(f"What changed: {found['url']}")
    print(HOW)
    return 0
