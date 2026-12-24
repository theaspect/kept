"""The folder comparison as a module of its own (D116; the user: "an extension that we could keep separately"): its
command (`kept compare folder`), its job, its page (/compare, with its header link), its routes, its table
(`folder_files` in derived.sqlite) and its browser file, all in this folder. The core knows none of it by name."""

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from kept.core import registry
from kept.core.shapes import Action, Job, Param
from kept.extensions.compare import compare


def _folder(request: dict[str, Any]) -> Path:
    folder = Path(str(request.get("folder") or "")).expanduser()
    if not str(request.get("folder") or "").strip() or not folder.is_dir():
        raise registry.Refused("give a folder on this PC")
    return folder


def result(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    """The last comparison of a folder; {} before any."""
    return compare.result(Path(request["folder"])) or {} if request.get("folder") else {}


def start(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    """Compare a folder: a job (its bar on Jobs)."""
    from kept.runs import jobs

    try:
        return jobs.submit(db, "folder-compare", {"path": str(_folder(request))})
    except ValueError as e:
        raise registry.Refused(str(e)) from None


def run_state(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    """The comparison of a folder as it goes (the user, 2026-12-24: "i want to see some progress. currently i don't
    see if it failed stuck or don't even started"): queued (and why), running with its bar, or how it ended, with its
    log; {} when the folder was never compared by a run."""
    import json

    from kept.runs import jobs
    from kept.viewer import jobs_page

    folder = str(Path(str(request.get("folder") or "")).expanduser())
    if not folder.strip():
        return {}
    for row in jobs.queued(db):
        if row["job"] == "folder-compare" and json.loads(row["params"] or "{}").get("path") == folder:
            return {"state": "queued", "why": jobs.held(jobs.JOBS["folder-compare"], row["how"]) or ""}
    for row in db.execute("SELECT * FROM job_runs WHERE job = 'folder-compare' ORDER BY id DESC LIMIT 50"):
        if folder not in json.loads(row["argv"] or "[]"):
            continue
        live = row["finished_at"] is None and jobs.alive(row["pid"])
        return {
            "run": row["id"],
            "state": jobs_page._state(row, live),
            "view": jobs_page._live_view(row["pid"]) if live else None,
            "log": f"/jobs/{row['id']}/log" if row["log"] else "",
            "exit": row["exit_code"],
        }
    return {}


def recycle(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    """Move what was ticked to the Recycle Bin, each checked again first."""
    folder = _folder(request)
    found = compare.result(folder)
    if not found:
        raise registry.Refused("compare the folder first")
    chosen = [str(p) for p in request.get("paths") or []][:100000]
    return compare.recycle(folder, found, chosen)


def command(rest: list[str]) -> int:
    if not rest or rest[0].startswith("--"):
        print("kept compare folder PATH [--output json]: the folder to compare with the archive", file=sys.stderr)
        return 2
    try:
        found = compare.run(Path(rest[0]))
    except ValueError as e:
        print(f"Not compared: {e}", file=sys.stderr)
        return 1
    if rest[1:3] == ["--output", "json"]:
        print(json.dumps(found, ensure_ascii=False, indent=1))
    return 0


def _state_files(found: dict[str, Any], state: str) -> list[str]:
    if state not in compare.STATES:
        raise ValueError(f"no state {state!r}: {', '.join(compare.STATES)}")
    return [f["path"] for f in found["files"] if f["state"] == state]


WHAT = {
    "kept": "also in kept",
    "looks": "similar to a picture in kept",
    "repeat": "duplicates in this folder",
    "only": "not in kept",
}


def result_command(rest: list[str]) -> int:
    """`kept compare result FOLDER [--state S]`: the last comparison, as the Compare page shows it."""
    from kept.core import shapes as options

    words = [w for w in rest if not w.startswith("--") and w != options.option(rest, "--state")]
    if len(words) != 1:
        print("kept compare result FOLDER [--state kept|looks|repeat|only]", file=sys.stderr)
        return 2
    found = compare.result(Path(words[0]))
    if not found:
        print("Not compared yet: kept compare folder PATH", file=sys.stderr)
        return 1
    state = options.option(rest, "--state")
    try:
        shown = set(_state_files(found, state)) if state else None
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    print(
        f"{found['folder']}, compared {found['compared_at']}: "
        + ", ".join(f"{found['counts'].get(s, 0):,} {WHAT[s]}" for s in compare.STATES)
    )
    for f in found["files"]:
        if shown is None or f["path"] in shown:
            print(f"  {f['state']:<6} {f['path']}")
    return 0


def recycle_command(rest: list[str]) -> int:
    """`kept compare recycle FOLDER (FILE... | --state S) [--yes]`: as the Compare page's Move to the Recycle Bin:
    each file checked again first; never one found nowhere else, never the last copy of a repeat."""
    from kept.core import shapes as options

    state = options.option(rest, "--state")
    words = [w for w in rest if not w.startswith("--") and w != state]
    if len(words) < 1 or (len(words) == 1 and not state):
        print(
            "kept compare recycle FOLDER (FILE... | --state kept|looks|repeat) [--yes]: FILE as `kept compare "
            "result` lists it",
            file=sys.stderr,
        )
        return 2
    folder = Path(words[0])
    found = compare.result(folder)
    if not found:
        print("Not compared yet: kept compare folder PATH", file=sys.stderr)
        return 1
    try:
        chosen = words[1:] + (_state_files(found, state) if state else [])
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    if "--yes" not in rest and input(f"Move {len(chosen):,} files to the Recycle Bin? [y/N] ").strip().lower() not in (
        "y",
        "yes",
    ):
        print("Nothing moved.")
        return 1
    done = compare.recycle(folder, found, chosen)
    print(f"Moved to the Recycle Bin: {len(done['moved']):,}.")
    for path, why in done["refused"].items():
        print(f"  not moved: {path}: {why}")
    return 0 if not done["refused"] else 1


registry.register(
    registry.Manifest(
        name="compare",
        title="Compare a folder",
        schema=compare.TABLE,
        commands={
            "compare": (
                "a folder on this PC compared with the archive",
                {
                    "folder": Action(
                        "PATH [--output json]",
                        "which of the folder's files are also in kept (the same bytes), "
                        "which pictures are similar to one in kept, which are duplicated in the folder; nothing is copied or "
                        "removed (`recycle` or the Compare page moves what you choose to the Recycle Bin)",
                        command,
                    ),
                    "result": Action(
                        "FOLDER [--state kept|looks|repeat|only]",
                        "the last comparison of a folder, as the Compare page shows it",
                        result_command,
                    ),
                    "recycle": Action(
                        "FOLDER (FILE... | --state S) [--yes]",
                        "move files of the last comparison to the Recycle "
                        "Bin, each checked again: never one not in kept, never the last copy of a duplicate",
                        recycle_command,
                    ),
                },
            )
        },
        routes={
            "GET /api/compare/result": result,
            "GET /api/compare/run": run_state,
            "POST /api/compare/start": start,
            "POST /api/compare/recycle": recycle,
        },
        jobs=(
            Job(
                "folder-compare",
                "Compare a folder",
                "Any folder on this PC checked against kept: which of its files are also in kept, which "
                "pictures are similar to one in kept, which are duplicated in the folder (D116). Nothing is "
                "copied.",
                ("compare", "folder"),
                (Param("path", "Folder", "folder", "the folder to compare"),),
                holds=("folder-compare",),
            ),
        ),
        pages={
            "/compare": registry.Page(
                "Compare a folder",
                "🔍 Compare",
                "any folder on this PC checked against kept: which of its files kept has too",
                "kept-compare",
                "compare.js",
            )
        },
        static="web",
    )
)
