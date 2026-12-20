"""The data's commands: media (where files are kept), models (D074), version and the upgrade check (70-RELEASES),
the doctor (D083)."""

from kept import upgrade
from kept.core import build, config


def media(argv: list[str]) -> int:
    from kept.core import settings
    from kept.store import archive, media

    action = argv[0] if argv else "stats"
    db = archive.connect()
    try:
        if action == "stats":
            for storage, count, total in media.stats(db):
                print(f"{storage:<7} {count:>8} items {total / 1e6:>12.1f} MB")
            return 0
        if action == "rebalance":
            out, moved_in = media.rebalance(db, settings.load().media)
            print(f"moved out: {out}, moved in: {moved_in} (manual placements untouched)")
            return 0
        if action in ("move-out", "move-in"):
            args = argv[1:]
            exts = [args[i + 1] for i, a in enumerate(args) if a == "--ext" and i + 1 < len(args)]
            min_size = next((int(args[i + 1]) for i, a in enumerate(args) if a == "--min-size"), None)
            if "--min-mb" in args:  # the Jobs page's "Smallest" (MB)
                min_size = int(args[args.index("--min-mb") + 1]) * 1_000_000
            hashes = [a for a in args if len(a) == 64 and all(c in "0123456789abcdef" for c in a)]
            if exts or min_size is not None:
                hashes += media.select(db, extensions=exts or None, min_size=min_size)
            if not hashes:
                print("name items by sha256, or select them with --ext .pdf and/or --min-size BYTES")
                return 2
            move = media.move_out if action == "move-out" else media.move_in
            moved = sum(move(db, h, how=f"command line: media {action}") for h in dict.fromkeys(hashes))
            print(f"{action}: {moved} moved, {len(set(hashes)) - moved} already there; recorded as manual placements")
            return 0
    finally:
        db.close()
    print("usage: media stats | rebalance | move-out|move-in SHA... | --ext .pdf [--min-size BYTES | --min-mb MB]")
    return 2


def models(argv: list[str]) -> int:
    """`models`: each model, present or not, and what needs it; `models download <name>`; `models check`."""
    from kept.core import settings, units
    from kept.steps import models

    if argv[:1] == ["download"] and len(argv) > 1:
        try:
            models.download(argv[1])
        except models.ModelError as e:
            print(f"Not downloaded: {e}")
            return 1
        return 0
    if argv[:1] == ["check"]:
        return 0 if models.check() else 1
    need = models.needed(settings.load())
    print(f"Models in {config.models_dir()}:")
    for key, model in models.MODELS.items():
        found = models.state(model)
        mark = {"present": "here", "partial": f"partial ({units.size(found['bytes'])})", "missing": "missing"}
        why = f"  <- needed: {need[key]}" if key in need else ""
        print(f"  {key:<15} {mark[found['state']]:<20} {units.size(model.size()):>9}  {model.title}{why}")
    missing = [k for k in need if models.state(models.MODELS[k])["state"] != "present"]
    if missing:
        print(f"Fetch what is needed: {'; '.join(f'kept models download {k}' for k in missing)}")
    return 0


def version() -> int:
    found = build.identity()
    print(f"kept {found['build']}")
    for name, value in upgrade.formats().items():
        print(f"  {name:<8} {value or 'not loaded here'}")
    return 0


def upgrade_check() -> int:
    record = upgrade.read_record()
    print(
        f"This kept: {build.identity()['build']}; the data was last opened by "
        f"{record.get('written_by') or 'no recorded build'} ({config.OUTPUT_DIR})"
    )
    steps = upgrade.plan()
    for step in steps:
        print(f"  {step.line()}")
    refused = any(s.action == "refuse" for s in steps)
    pending = any(s.action == "migrate" for s in steps)
    print(
        "Refused: see above. Nothing was changed."
        if refused
        else "`kept upgrade` (or any command) would do the above."
        if pending
        else "Nothing to do."
    )
    return 5 if refused else 0


def doctor(argv: list[str]) -> int:
    """What is missing in the archive, by kind and by chat; --fix makes the quick things and queues the jobs for the
    rest, --telegram also the syncs and link captures (D083)."""
    import time

    from kept.core import settings
    from kept.runs import doctor
    from kept.store import archive

    rules = settings.load()
    started = time.monotonic()
    db = archive.connect()
    try:
        print("Checking what is missing...")
        found = doctor.check(db, rules)
        fixed = None
        if "--fix" in argv:
            print("Fixing...")
            fixed = doctor.fix(db, found, with_telegram="--telegram" in argv)
            found = [
                doctor.QUICK[f.key](db) if f.key in fixed["made"] and f.key in doctor.QUICK else f for f in found
            ]  # what was made here, counted again
            if fixed["queued"]:
                print("The queued jobs start by themselves while kept runs (the Jobs page shows them).")
        doctor.save(db, found, fixed, time.monotonic() - started)
    finally:
        db.close()
    missing = sum(f.total for f in found)
    print(
        "Nothing missing."
        if not missing
        else "Run `kept doctor fix` (and --telegram) to make and fetch what is missing."
        if "--fix" not in argv
        else "Done."
    )
    return 0
