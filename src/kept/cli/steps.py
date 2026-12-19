"""The offline steps from the command line: ocr, transcribe, work (D061). No Telegram."""

from kept.cli import options


def ocr(argv: list[str]) -> int:
    from kept.store import archive
    from kept.steps.ocr import ocr
    from kept.core import settings
    rules = settings.load()
    engine = ocr.engine_from(rules)
    if engine is None:
        print(f"OCR is off: none of {', '.join(rules.ocr.engines) or 'no engine'} can run here (see logs/kept.log).")
        return 1
    db = archive.connect()
    try:
        chats = [int(c) for c in options.options(argv, "--chat") if c.lstrip("-").isdigit()] or [None]
        for chat_id in chats:
            done = ocr.read_pending(db, engine, chat_id, str(chat_id) if chat_id else "all chats",
                                    every_seconds=rules.ocr.video_every_seconds, frame_count=rules.ocr.video_frames)
            print(f"{chat_id or 'All chats'}: {done} pictures read ({engine.name}, {', '.join(engine.languages)}).")
    finally:
        db.close()
    return 0


def transcribe(argv: list[str]) -> int:
    from kept.store import archive
    from kept.steps import speech
    from kept.core import settings
    rules = settings.load()
    engine = speech.engine_from(rules) or speech.engine_from(rules, for_voice=True)
    if engine is None:
        print("Whisper is off: not among [transcripts] sources, or it cannot run here (see logs/kept.log).")
        return 1
    db = archive.connect()
    try:
        chats = [int(c) for c in options.options(argv, "--chat") if c.lstrip("-").isdigit()] or [None]
        for chat_id in chats:
            done = speech.read_all(db, rules, chat_id, str(chat_id) if chat_id else "all chats")
            print(f"{chat_id or 'All chats'}: {done} files heard ({engine.version}, {engine.backend}, "
                  f"{engine.threads} threads, batches of {engine.batch}).")
    finally:
        db.close()
    return 0


def work(argv: list[str], titles: dict[int, str] | None = None) -> int:
    """Every offline step for the chats asked (all chats without --chat); `titles` names them in the bars."""
    from kept.store import archive
    from kept.steps import pipeline
    from kept.core import registry, settings, units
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
