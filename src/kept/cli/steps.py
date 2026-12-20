"""Every module's offline steps from the command line: `kept steps run` (D061). No Telegram; one module's own
are its commands (`kept ocr read`, `kept whisper transcribe`)."""

from kept.cli import options


def work(argv: list[str], titles: dict[int, str] | None = None) -> int:
    """Every offline step for the chats asked (all chats without --chat); `titles` names them in the bars."""
    from kept.core import registry, settings, units
    from kept.steps import pipeline
    from kept.store import archive
    rules = settings.load()
    chats = [int(c) for c in options.options(argv, "--chat") if c.lstrip("-").isdigit()] or [None]
    for chat_id in chats:
        label = (titles or {}).get(chat_id) or (str(chat_id) if chat_id else "all chats")
        steps = registry.steps(rules, chat_id, label)
        if not steps:
            print("Nothing to run: OCR and Whisper are both off or cannot run here (see logs/kept.log).")
            return 1
        runner = pipeline.Runner(archive.connect, label=label, chat_id=chat_id)
        from kept.core import progress
        progress.plan([stage for stage in progress.STAGES if any(s.phase.startswith(stage) for s in steps)])
        try:
            report = runner.run(steps)
        except KeyboardInterrupt:
            runner.stop()
            raise
        finally:
            progress.plan([])
        done = ", ".join(f"{name} {units.count(n, 'item')}" for name, n in report.kept.items())
        print(f"{label}: {done}." + "".join(f" {name} stopped: {why}."
                                                             for name, why in report.errors.items()))
    return 0
