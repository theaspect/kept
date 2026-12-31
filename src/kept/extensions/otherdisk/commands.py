"""`kept otherdisk ...` (D256, D257): the guide's checks, and the move run now rather than after the background run's
other steps (its rank puts it last there). Published by the module's manifest (`kept.commands`)."""

import sys

from kept.core.shapes import Action


def check(argv: list[str]) -> int:
    """The guide's checks, said as the page says them: the folder written, read and removed; the NAS hashing a file
    over SSH and the key refusing anything else. 0 when both pass (an SSH check not set up is said, and not a failure)."""
    from kept.core import settings
    from kept.extensions.otherdisk import guide

    rules = settings.load().media
    failed = False
    for step, title in (("reach", "The folder"), ("ssh", "The check on the NAS")):
        if step == "ssh" and not rules.ssh_host:
            print(f"{title}: not set up (Settings > Media storage, SSH host): each copy is read back and checked here.")
            continue
        found = guide.check(step)
        mark = "x" if not found["ok"] else "!" if found.get("warn") else "ok"
        print(f"[{mark}] {title}: {found['said']}")
        failed = failed or not found["ok"]
    return 1 if failed else 0


def move(argv: list[str]) -> int:
    """The stored files moved to where Settings, Media storage puts them, now: one at a time, the biggest first, each
    checked before this PC's copy goes, those a step still works on left for later (elsewhere_after_steps; --all
    moves them too). --limit N: at most N files (a first try); stopped with Ctrl+C, the next run goes on."""
    from kept.core import settings, units
    from kept.extensions.otherdisk import mover
    from kept.store import archive, otherdisk

    limit = None
    if "--limit" in argv:
        try:
            limit = int(argv[argv.index("--limit") + 1])
        except (IndexError, ValueError):
            limit = 0
        if limit < 1:
            print("--limit takes a number of files, 1 or more", file=sys.stderr)
            return 2
    from kept.extensions.otherdisk import module

    current = settings.load()
    rules = current.media
    step = mover.MoveStep(rules, busy=None if "--all" in argv else module.busy_files(current))
    db = archive.connect()
    try:
        work = step.pending(db)
        if not work:
            folder = rules.elsewhere or "this PC"
            if rules.elsewhere and not otherdisk.reachable(rules.elsewhere, fresh=True):
                print(f"{folder} does not answer: nothing moves now.")
                return 1
            held = len(mover.MoveStep(rules).pending(db))  # those waiting for a step's work
            print(
                f"{held} file{'s' if held != 1 else ''} wait on this PC until their steps are done (text in pictures, "
                "transcripts, faces, search by meaning); --all moves them now."
                if held
                else f"Every file is where it belongs ({folder})."
            )
            return 0
        work = work[:limit] if limit is not None else work
        total = sum(w.payload[3] for w in work)
        print(f"Moving {len(work)} file{'s' if len(work) != 1 else ''} ({units.size(total)}), the biggest first.")
        moved = failed = 0
        for number, item in enumerate(work, 1):
            extension, place, to, size = item.payload
            done = step.process(db, [item])
            step.keep(db, done)
            result = done[0]
            where = to or "this PC"
            if result.error:
                failed += 1
                print(f"  {number}/{len(work)} {units.size(size)}: not moved: {result.error}")
            elif result.result:
                moved += 1
                print(f"  {number}/{len(work)} {units.size(size)} to {where}: checked, this copy removed")
            else:
                print(f"  {number}/{len(work)}: the other disk stopped answering; the rest waits for it")
                break
        print(f"Moved {moved} of {len(work)}" + (f"; {failed} not moved (see above)." if failed else "."))
        return 1 if failed else 0
    except KeyboardInterrupt:
        print("Stopped: what moved stays moved, the rest goes on with the next run.")
        return 1
    finally:
        db.close()


GROUPS = {  # `kept otherdisk ...`, drawn by cli/tree.py with the core's groups
    "otherdisk": (
        "the stored files on another disk, a NAS (Settings > Media storage): the setup's checks, the move",
        {
            "check": Action(
                "",
                "the setup guide's checks: the folder written, read and removed; the NAS hashing a file over SSH, "
                "and kept's key refusing anything else",
                check,
            ),
            "move": Action(
                "[--limit N] [--all]",
                "move the stored files to where Settings, Media storage puts them, now: the biggest first, each copy "
                "checked before this PC's goes, a file a step still works on left for later; --limit N: at most N "
                "files (a first try); --all: those too",
                move,
            ),
        },
    ),
}
