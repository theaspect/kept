"""The folder comparison as a module of its own (D116; the user: "an extension that we could keep separately"): its
command (`kept folder compare`), its job, its page (/compare, with its header link), its routes, its table
(`folder_files` in derived.sqlite) and its browser file, all in this folder. The core knows none of it by name."""

import json
import sys
from pathlib import Path
from typing import Any

from kept.cli.tree import Action
from kept.core import registry
from kept.extensions.compare import compare
from kept.runs.jobs import Job, Param


def _folder(request: dict[str, Any]) -> Path:
    folder = Path(str(request.get("folder") or "")).expanduser()
    if not str(request.get("folder") or "").strip() or not folder.is_dir():
        raise registry.Refused("give a folder on this PC")
    return folder


def result(db, request: dict[str, Any]) -> dict[str, Any]:
    """The last comparison of a folder; {} before any."""
    return compare.result(Path(request["folder"])) or {} if request.get("folder") else {}


def start(db, request: dict[str, Any]) -> dict[str, Any]:
    """Compare a folder: a job (its bar on Jobs)."""
    from kept.runs import jobs
    try:
        return jobs.submit(db, "folder-compare", {"path": str(_folder(request))})
    except ValueError as e:
        raise registry.Refused(str(e)) from None


def recycle(db, request: dict[str, Any]) -> dict[str, Any]:
    """Move what was ticked to the Recycle Bin, each checked again first."""
    folder = _folder(request)
    found = compare.result(folder)
    if not found:
        raise registry.Refused("compare the folder first")
    chosen = [str(p) for p in request.get("paths") or []][:100000]
    return compare.recycle(folder, found, chosen)


def command(rest: list[str]) -> int:
    if not rest or rest[0].startswith("--"):
        print("kept folder compare PATH [--output json]: the folder to compare with the archive", file=sys.stderr)
        return 2
    try:
        found = compare.run(rest[0])
    except ValueError as e:
        print(f"Not compared: {e}", file=sys.stderr)
        return 1
    if rest[1:3] == ["--output", "json"]:
        print(json.dumps(found, ensure_ascii=False, indent=1))
    return 0


registry.register(registry.Manifest(
    name="compare", title="Compare a folder",
    schema=compare.TABLE,
    commands={"folder": ("a folder on this PC compared with the archive", {
        "compare": Action("PATH [--output json]", "which of the folder's files kept keeps already (the same bytes), "
                          "which pictures look like one it keeps, which repeat in the folder; nothing is copied or "
                          "removed (the Compare page moves what you tick to the Recycle Bin)", command),
    })},
    routes={"GET /api/compare/result": result, "POST /api/compare/start": start,
            "POST /api/compare/recycle": recycle},
    jobs=(Job("folder-compare", "Compare a folder", "A folder on this PC against the archive: which files kept "
              "keeps already, which pictures look like one it keeps, which repeat in the folder (D116). Nothing is "
              "copied.", ("folder", "compare"), (Param("path", "Folder", "folder", "the folder to compare"),),
              holds=("folder-compare",)),),
    pages={"/compare": registry.Page("Compare a folder", "⇄ Compare",
                                     "a folder on this PC against the archive: what kept keeps already",
                                     "kept-compare", "compare.js")},
    static=str(Path(__file__).resolve().parent / "web"),
))
