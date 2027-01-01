"""Backup as a module of its own (45-TRANSLATION 5b.4, D260): its settings (the mirror folder and the levels), its job
Back up (`kept backup run`: on demand, or on the Jobs page's schedule when the user sets one, Q301), its commands and
this PC's health line (when the mirror was last brought up to date)."""

import sys
from datetime import datetime
from typing import TYPE_CHECKING, Any

from kept.core import registry
from kept.core.shapes import Action, Job
from kept.extensions.backup import backup

if TYPE_CHECKING:
    from kept.core.settings import Settings

SECTION = (
    "🛟",
    "Backup",
    "A copy of what cannot be made again, in one folder apart (another disk, a NAS), brought up to date in place: the "
    "job Back up, on the Jobs page, now or on a schedule.",
    True,
)
DECLARES = {
    "backup.folder": dict(
        label="Backup folder",
        kind="text",
        placeholder=r"D:\kept-backup or \\NAS\backup\kept",
        help="The mirror: kept copies the levels below into it, laid out as the data folder is, and brings it up to "
        "date at each run (only what changed). Not inside the data folder. Telegram's login is never copied: after a "
        "restore, log in again.",
        applies="now",
    ),
    "backup.crucial": dict(
        label="Crucial",
        kind="bool",
        help="The archive (messages, versions, your tags and notes), settings, the secret store (sealed as it is).",
        applies="now",
    ),
    "backup.media": dict(
        label="Media",
        kind="bool",
        help="The stored pictures, videos and files on this PC, each checked by its hash as it is copied; a new one "
        "only. Those on the other disk are that disk's to back up.",
        applies="now",
    ),
    "backup.costly": dict(
        label="Costly to redo",
        kind="bool",
        help="Translations, text in pictures, speech, the search index by meaning and the faces: days of the "
        "graphics card.",
        applies="now",
    ),
}


def _local(iso: str) -> str:
    """A time kept in UTC, as this PC's clock says it."""
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso


def health(current: "Settings") -> list[dict[str, Any]]:
    """This PC, for the backup: when the mirror was last brought up to date, or that there is none."""
    from kept.store import archive

    rules = current.backup
    if not rules.folder:
        return [{"what": "Backup", "state": "off", "detail": "no backup folder yet (Settings > Backup)"}]
    db = archive.connect_readonly()
    try:
        found = backup.status(db, rules)
    finally:
        db.close()
    if found["state"] == "never":
        return [{"what": "Backup", "state": "warn", "detail": f"{rules.folder}: never copied yet (the job Back up)"}]
    behind = len(found["changed"]) + found["new_files"]
    detail = f"{rules.folder}: brought up to date {_local(found['at'])}" + (
        f"; changed since: {len(found['changed'])} databases, {found['new_files']} new files" if behind else ""
    )
    return [{"what": "Backup", "state": "ok", "detail": detail}]


def run(argv: list[str]) -> int:
    """`kept backup run`: the levels chosen copied into the mirror now."""
    from kept.core import settings, units
    from kept.store import archive

    rules = settings.load().backup
    db = archive.connect_readonly()
    try:
        result = backup.run(db, rules)
    except backup.Refused as e:
        print(f"Not backed up: {e}", file=sys.stderr)
        return 1
    finally:
        db.close()
    c = result.counts
    print(
        f"Backed up to {rules.folder}: {units.count(c['db'], 'database')}, {units.count(c['stored'], 'stored file')} "
        f"and {units.count(c['file'], 'other file')} copied ({units.size(result.bytes)}); "
        f"{units.count(c['unchanged'], 'part')} unchanged since the last run"
        + (f"; {units.count(c['failed'], 'file')} not copied (kept.log says why)" if c["failed"] else "")
        + (
            f"; {units.count(len(result.mismatched), 'file')} whose contents differ from their name, not copied"
            if result.mismatched
            else ""
        )  # fmt: skip
        + (f"; {units.count(result.away, 'file')} on the other disk, not copied here" if result.away else "")
        + (
            f"; {units.count(result.extra, 'file')} in the backup kept holds no longer, left there"
            if result.extra
            else ""
        )
        + "."
    )
    return 1 if c["failed"] or result.mismatched else 0


def status_command(argv: list[str]) -> int:
    """`kept backup status`: when the mirror was brought up to date, and what changed here since."""
    from kept.core import settings
    from kept.store import archive

    rules = settings.load().backup
    db = archive.connect_readonly()
    try:
        found = backup.status(db, rules)
    finally:
        db.close()
    if found["state"] == "off":
        print("No backup folder yet: Settings > Backup (or `kept settings set backup.folder D:\\kept-backup`).")
    elif found["state"] == "never":
        print(f"{rules.folder}: never copied yet; `kept backup run` copies it now.")
    else:
        print(f"{rules.folder}: brought up to date {_local(found['at'])} ({', '.join(found['levels'])}).")
        for rel in found["changed"]:
            print(f"  changed since: {rel}")
        if found["new_files"]:
            print(f"  new stored files since: {found['new_files']}")
    return 0


GROUPS = {
    "backup": (
        "a copy of the precious levels in one folder apart (Settings > Backup): now, or what changed since",
        {
            "run": Action(
                "",
                "copy the levels chosen into the backup folder now, only what changed since the last run: the "
                "databases consistently while kept runs, each new stored file checked by its hash; never the login",
                run,
            ),
            "status": Action(
                "", "when the backup folder was brought up to date, and what changed here since", status_command
            ),
        },
    ),
}

MANIFEST = registry.register(
    registry.Plugin(
        name="backup",
        title="Backup",
        contributes={
            "kept.settings": (
                registry.SettingsSection(
                    key="backup",
                    section=SECTION,
                    declares=DECLARES,
                    defaults=backup.BackupSettings,
                    parse=backup.parse_settings,
                ),
            ),
            "kept.health": (health,),
            "kept.commands": (GROUPS,),
            "kept.jobs": (
                Job(
                    "backup",
                    "Back up",
                    "Copy the levels chosen in Settings > Backup into the backup folder, only what changed since the "
                    "last run: the databases consistently while kept runs, each new stored file checked by its hash. "
                    "Telegram's login is never copied. Schedule it here to keep the copy current (D260).",
                    ("backup", "run"),
                    holds=("backup",),
                ),
            ),
        },
    )
)
