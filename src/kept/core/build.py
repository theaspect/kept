"""What this program is (70-RELEASES, D076): its version (Semantic Versioning 2.0.0, from pyproject.toml), its build
(the version with the commit as build metadata) and the version of each data format it writes. The app reads them
from build.json (written by scripts/build_app.py beside this file); the source tree computes them, reading .git's
files (no git command).

    python -m kept version     # the build and its formats
"""

import json
import re
import tomllib
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from kept.core import config

BUILD_FILE = Path(__file__).resolve().parents[1] / "build.json"  # kept/build.json, written by scripts/build_app.py
# SemVer 2.0.0's own pattern (semver.org): MAJOR.MINOR.PATCH, an optional -pre-release, an optional +build.
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
                    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$")


def parse(version: str) -> tuple[int, int, int, tuple]:
    """A version's precedence key: (major, minor, patch, pre-release); build metadata ignored, as SemVer says."""
    found = SEMVER.match(version)
    if not found:
        raise ValueError(f"{version!r} is not a Semantic Versioning 2.0.0 version")
    major, minor, patch, pre = int(found[1]), int(found[2]), int(found[3]), found[4]
    if not pre:
        return major, minor, patch, (1,)  # a release ranks above its pre-releases
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return major, minor, patch, (0, parts)


def newer(a: str, b: str) -> bool:
    """Whether version `a` ranks above `b`."""
    return parse(a) > parse(b)


def _git_commit() -> tuple[str, bool]:
    """(short commit, whether git knows it) of the source tree, read from .git's files."""
    git = config.ROOT / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head[:7], True
        ref = head[5:]
        loose = git / ref
        if loose.exists():
            return loose.read_text(encoding="utf-8").strip()[:7], True
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split()[0][:7], True
    except OSError:
        pass
    return "unknown", False


def _source_version() -> str:
    return tomllib.loads((config.ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def formats() -> dict[str, Any]:
    """The version of each data format this build writes (and reads; older ones it upgrades)."""
    from kept.store import archive
    from kept.keys import vault
    return {"archive": archive.SCHEMA_VERSION, "vault": vault.FORMAT, "tdlib": tdlib_version()}


@lru_cache(maxsize=1)
def tdlib_version() -> str:
    """TDLib's version (asked synchronously, no session), or "" when tdjson.dll cannot load here."""
    try:
        from kept.sources.telegram import tdjson
        found = tdjson.execute({"@type": "getOption", "name": "version"}) or {}
        return str(found.get("value", ""))
    except (OSError, AttributeError, ValueError):
        return ""


@lru_cache(maxsize=1)
def identity() -> dict[str, Any]:
    """{"version", "build", "commit", "built_at"} of this program."""
    if config.INSTALLED and BUILD_FILE.exists():
        return json.loads(BUILD_FILE.read_text(encoding="utf-8"))
    version = _source_version()
    commit, _ = _git_commit()
    return {"version": version, "build": f"{version}+dev.{commit}", "commit": commit, "built_at": ""}


def version() -> str:
    return identity()["version"]


def label() -> str:
    """How the program names itself to others (TDLib's application_version, MCP): "Kept 0.1.0"."""
    return f"{config.APP_NAME} {version()}"


def for_release(version_text: str, commit: str, dirty: bool, when: date) -> dict[str, Any]:
    """The build.json of an app being built: SemVer build metadata is the date and the commit (".dirty" when the
    tree had changes)."""
    parse(version_text)
    build = f"{version_text}+{when:%Y%m%d}.{commit}" + (".dirty" if dirty else "")
    parse(build)
    return {"version": version_text, "build": build, "commit": commit, "built_at": when.isoformat(),
            "formats": formats()}
