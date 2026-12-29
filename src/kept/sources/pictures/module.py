"""Files from folders as a module (D231, 40-PICTURES): a folder's pictures, videos, GIFs and PDFs (or any file the
setting's patterns take) moved into kept, one item per distinct file in the chat *Files from folders*, each with its
folders as a tag. Its command (`kept pictures import`), its job, its setting, the Import page's routes, and how the
core reads its items, all in this folder."""

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kept.core import registry
from kept.core.shapes import Action, Job, Param
from kept.sources.pictures import folder as folders
from kept.sources.pictures import records


@dataclass(frozen=True)
class PicturesSettings:
    """Files from folders (importer.py)."""

    # which files an import takes, as patterns (the user: "a config param to filter file extenstions with possibility
    # of *.*"): pictures, GIFs, videos and PDFs at first
    extensions: tuple[str, ...] = folders.PATTERNS


def parse_settings(values: dict[str, Any]) -> PicturesSettings:
    given = values.get("extensions", PicturesSettings.extensions)
    if isinstance(given, str):
        given = given.split(",")
    patterns = tuple(p for p in (str(v).strip() for v in given or ()) if p)
    return PicturesSettings(extensions=patterns or PicturesSettings.extensions)


SECTION = (
    "🖼",
    "Files from folders",
    "Which files an import from a folder takes (Import, Pictures from a folder).",
    True,
)
DECLARES = {
    "pictures.extensions": dict(
        label="File types",
        kind="list",
        placeholder="*.jpg, *.pdf",
        help="The files a folder's import takes, as patterns: *.jpg, *.mp4, *.pdf. *.* takes every file. The files "
        "left out are listed when you look into a folder, and in the import's log.",
        applies="now",  # read when a look or an import starts
    ),
}


def patterns() -> tuple[str, ...]:
    from kept.core import settings

    return settings.load().pictures.extensions


def _folder(value: Any) -> Path:
    import os

    text = str(value or "").strip()
    folder = Path(os.path.expandvars(text)).expanduser()
    if not text or not folder.is_dir():
        raise registry.Refused("give a folder on this PC")
    from kept.store import datafolder

    if datafolder.is_kept_own(folder):
        raise registry.Refused("that is kept's own data folder: its files are in kept already")
    return folder


def preview(db: Any, request: dict[str, Any]) -> dict[str, Any]:
    """A look into a folder, nothing written (the Import page's "Look into it")."""
    from kept.sources.pictures import importer

    folder = _folder(request.get("folder"))
    return {**importer.look(db, folder, patterns()), "folder": shown(folder)}


def shown(folder: Path) -> str:
    """A folder as a page shows it: ~\\Pictures under the home folder, never the user's name (as the Compare page)."""
    home = Path.home()
    try:
        return str(Path("~") / folder.resolve().relative_to(home.resolve()))
    except ValueError:
        return str(folder)


def start(db: Any, request: dict[str, Any]) -> dict[str, Any]:
    """Import a folder as a job (its live bar, its log, Stop): {"run": id} or {"queued": …}."""
    from kept.runs import jobs

    try:
        return jobs.submit(db, "pictures-import", {"path": str(_folder(request.get("folder")))})
    except ValueError as e:
        raise registry.Refused(str(e)) from None


# ---------------------------------------------------------------- the command line


def import_command(argv: list[str]) -> int:
    from kept.sources.pictures import importer
    from kept.store import archive

    words = [w for w in argv if not w.startswith("--")]
    if len(words) != 1:
        print(
            "kept pictures import FOLDER [--dry-run] [--no-steps]: a folder's pictures, videos, PDFs", file=sys.stderr
        )
        return 2
    try:
        folder = _folder(words[0])
    except registry.Refused as e:
        print(f"Not imported: {e}", file=sys.stderr)
        return 1
    if "--dry-run" in argv:
        db = archive.connect_readonly()
        try:  # every file left out, for the user to see which kinds to add (Settings, Files from folders)
            print(json.dumps(importer.look(db, folder, patterns(), listed=None), ensure_ascii=False, indent=1))
        finally:
            db.close()
        return 0
    counts = importer.run(folder, patterns())
    print(", ".join(f"{n:,} {what}" for what, n in sorted(counts.items())) or "no file the patterns take")
    print(
        "Once each file is in kept, the Compare page (🔍 Compare) on this folder shows them all as also in kept, "
        "to move to the Recycle Bin."
    )
    if "--no-steps" in argv:
        return 0
    return _processed()


def _processed() -> int:
    """Every source is read, heard and indexed as Telegram is (the user, 2026-12-18): the offline steps (text in
    pictures and video frames, descriptions, speech, the search index) for the chat Files from folders. What was done
    before is skipped by each step."""
    from kept.core import dataflow, progress, settings, units
    from kept.steps import pipeline
    from kept.store import archive

    low, high = records.BAND
    db = archive.connect_readonly()
    try:
        titles = dict(db.execute("SELECT chat_id, title FROM chats WHERE chat_id BETWEEN ? AND ?", (low, high)))
    finally:
        db.close()
    rules = settings.load()
    for chat_id, title in titles.items():
        steps = dataflow.steps(rules, chat_id, title)
        if not steps:
            print("Nothing to run: OCR and Whisper are both off or cannot run here (see logs/kept.log).")
            return 1
        runner = pipeline.Runner(archive.connect, label=title, chat_id=chat_id)
        progress.plan([stage for stage in progress.stages() if any(s.phase.startswith(stage) for s in steps)])
        try:
            report = runner.run(steps)
        except KeyboardInterrupt:
            runner.stop()
            raise
        finally:
            progress.plan([])
        done = ", ".join(f"{name} {units.count(n, 'item')}" for name, n in report.kept.items())
        print(f"{title}: {done}." + "".join(f" {name} stopped: {why}." for name, why in report.errors.items()))
    return 0


# its mark on the chat's picture (Archive.avatar_marked, D217): a frame with a mountain
MARK = (
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 '
    '0 1-1-1V6a1 1 0 0 1 1-1zm1 2v8.6l4-4 3 3 2-2 5 5V7zm9.5 1.5a1.5 1.5 0 1 1 0 3 1.5 1.5 0 0 1 0-3z"/></svg>'
)


registry.register(
    registry.Plugin(
        name="pictures",
        title="Files from folders",
        contributes={
            "kept.chats": (
                registry.ChatSource(  # imported, never synced (D217)
                    band=records.BAND,
                    live="importing now",
                    mark=("source-pictures", "Files imported from folders on this PC", MARK),
                ),
            ),
            "kept.settings": (
                registry.SettingsSection(
                    key="pictures", section=SECTION, declares=DECLARES, defaults=PicturesSettings, parse=parse_settings
                ),
            ),
            "kept.commands": (
                {
                    "pictures": (
                        "pictures, videos and PDFs moved into kept from folders on this PC",
                        {
                            "import": Action(
                                "FOLDER [--dry-run] [--no-steps]",
                                "import a folder's files, every level down (pictures, GIFs, videos and PDFs, or what "
                                "Settings > Files from folders takes): each copied into kept once, its folders kept as "
                                "a tag (folder:Trips/2019), its dates and camera as it says them; the same folder again "
                                "adds only what is new; --dry-run says what it holds, what is new and every file left "
                                "out, changing nothing. The folder's files are left where they are",
                                import_command,
                            ),
                        },
                    )
                },
            ),
            "kept.routes": ({"GET /api/pictures/preview": preview, "POST /api/pictures/start": start},),
            "kept.jobs": (
                Job(
                    "pictures-import",
                    "Import files from a folder",
                    "A folder's pictures, GIFs, videos and PDFs into kept (Settings > Files from folders says which "
                    "files), every level down: each file copied once, its folders kept as a tag, its dates as the "
                    "camera, its name or its folder say them (D231). The folder's files stay where they are.",
                    ("pictures", "import"),
                    (Param("path", "Folder", "folder", "the folder to import"),),
                    holds=("pictures-import",),
                    power="low+high",
                ),
            ),
        },
        services={
            # its own items (D231): what the core asks of a message whose @source is "pictures"
            "item-of-message": registry.Service(records.item_of),
            "card-body": registry.Service(records.body),
            "links-of-message": registry.Service(records.links_of),
            "index-text": registry.Service(records.index_text),
            "version-change": registry.Service(records.version_change),
            "web-link": registry.Service(records.web_link),
            "message-link": registry.Service(records.message_link),
            "file-role": registry.Service(records.file_role),
            "files-of-message": registry.Service(records.files_of),
        },
    )
)
