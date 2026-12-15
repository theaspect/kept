"""Command line: kept <command> [--test] (run from src/).

    Runs against your real account; --test uses Telegram's test servers instead (D012).

    login            first time: a window asks for the API keys; then phone, code, 2FA password in this terminal.
                     Everything secret is locked under Windows Hello.
    login --reset    forget the Telegram session and the stored API keys first (after a lost Hello key);
                     the archive is not touched
    keys             replace the stored API keys (window; one fingerprint)
    whoami           open the session (fingerprint) and print the account's name
    proxy-secret     store the proxy's password or MTProto secret in the vault (one fingerprint; empty removes it);
                     the proxy itself is set on the settings page (Proxy)
    chats [TEXT]     list your chats (id, kind, title, lists and folders); TEXT filters by title or folder.
                     Reads the local cache (output/archive.sqlite, no fingerprint); --refresh asks Telegram again
    sync --chat <saved|id|@name|title> [--chat ...] | --loaded  [--full] [--from YYYY-MM-DD]
         [--to YYYY-MM-DD] [--skip N] [--limit N] [--no-media] [--no-links]
                     archive chats: every message version, link preview and media file; safe to interrupt and
                     re-run. --chat repeats for several chats, synced one after another under one throttle;
                     --loaded refreshes every chat already in the archive (and only those, less the ones switched
                     out of "all chats" in their own settings). Incremental by default: the new messages, the last
                     days again (Settings, Sync), and any part an earlier run did not reach; --full reads every
                     message again (a chat can also be set to full in its settings). Dates are local days, both
                     ends included, each optional (open = from the start / up to now). --skip/--limit count
                     messages newest first within the dates, like OFFSET/LIMIT.
                     Links: Instant View, missing previews and x.com mirrors (fixupx) are captured through
                     Telegram unless --no-links
    links --chat <saved|id|@name|title> [--chat ...] | --loaded  [--no-media]
                     capture the links of messages already archived (previews, Instant View, mirrors, linked
                     Telegram posts) without reading the history again; only links not captured yet are asked
    ocr [--chat <saved|id|@name|title> ...]
                     read the text in archived pictures not read yet ([ocr] engine; no Telegram needed)
    work [--chat <id> ...]
                     run every offline step at once over the archive (text in pictures and videos, speech), each
                     limited by what it uses (GPU, CPU); no Telegram, no fingerprint
    transcribe [--chat <id> ...]
                     hear archived videos without captions with Whisper ([transcripts]; no Telegram needed)
    version          this build (Semantic Versioning, with its commit) and the data formats it writes
    upgrade [--check]
                     bring the data to this build's formats (every command does it first, after a backup);
                     --check: say what would be done, and change nothing
    models [download <name> | check]
                     the models (Whisper, embeddings, vision): here or missing, what needs each; download one
                     (resumes, checked by SHA-256); check: hash every present file
    verify [--deep] [--repair]
                     check stored files against Telegram's declared sizes and their roles (--deep: re-hash every
                     file); --repair queues the ones that look wrong for a fresh, checked download
    mcp              the MCP server for AI assistants (Claude Code, Claude Desktop) on stdin/stdout; started by
                     the assistant, not by hand. Off until turned on in the settings page; only shared chats
    serve [--port N] [--no-browser] [--no-tray]
                     the viewer plus the scheduler: jobs scheduled on the Jobs page run by themselves while it runs;
                     on Windows an icon in the notification area opens the viewer, locks the secrets, stops serve
    view [--port N] [--no-browser]
                     open the archive in your browser: search, chats, message versions (this PC only;
                     no fingerprint needed, no network)
    media stats                         how much is inside SQLite and how much in files
    media move-out|move-in SHA... | --ext .pdf [--min-size BYTES]
                                        move items by hand; recorded, and never undone by rebalance
    media rebalance                     apply the current settings to everything not placed by hand

    Detailed log: logs/kept.log (secrets masked); TDLib's own log: logs/tdlib.log
"""

import os
import sys

from kept.core import build, config
from kept.sources.telegram import session
from kept import upgrade
from kept.keys import vault


def _login(argv: list[str]) -> int:
    if "--reset" in argv:
        print(f"This deletes the login ({config.TDLIB_DIR}) and its key in the secret store; the API keys and "
              f"the archive stay.")
        if input("Type 'reset' to continue: ").strip() != "reset":
            print("cancelled")
            return 1
        session.reset()
    td = session.open_session(interactive=True)
    me = td.request({"@type": "getMe"})
    print(f"Logged in as {me.get('first_name', '')} {me.get('last_name', '')}".rstrip() + ".")
    session.close(td)
    return 0


def _keys() -> int:
    """Telegram's API keys, entered again into the secret store."""
    store = vault.store("keys")
    vault.open_store(store, session.ask_passphrase())
    current = vault.telegram_secrets(store).api_id if vault.has_telegram_keys(store) else None
    keys = session.ask_api_keys(current_id=current)
    if keys is None:
        print("cancelled")
        return 1
    vault.put_telegram_keys(store, *keys)
    print("API keys stored in the secret store.")
    return 0


def _proxy_secret() -> int:
    """The Telegram proxy's password or MTProto secret, into the secret store (proxy/telegram)."""
    import getpass
    from kept.core import proxy, settings
    store = vault.store("proxy-secret")
    vault.open_store(store, session.ask_passphrase())
    print(f"Proxy for Telegram: {proxy.describe(settings.load().proxy)}")
    value = getpass.getpass("Proxy password or MTProto secret (hidden; empty removes the stored one): ").strip()
    if value:
        store.put(vault.TELEGRAM_PROXY, value, "proxy", "telegram")
    else:
        store.remove(vault.TELEGRAM_PROXY)
    print("Stored in the secret store." if value else "Removed from the secret store.")
    return 0


def _whoami() -> int:
    td = session.open_session(interactive=False)
    me = td.request({"@type": "getMe"})
    print(f"{me.get('first_name', '')} {me.get('last_name', '')}".strip())
    session.close(td)
    return 0


def _chats(argv: list[str]) -> int:
    from kept.sources.telegram import chats
    refresh = "--refresh" in argv
    text = " ".join(a for a in argv if a != "--refresh").lower()
    cached = None if refresh else chats.load_cache()
    if cached:
        rows, fetched_at = cached
        print(f"(cached {fetched_at} UTC; --refresh to update from Telegram)")
    else:
        td = session.open_session(interactive=False)
        try:
            rows = chats.list_chats(td)
        finally:
            session.close(td)
        chats.save_cache(rows)
    rows = [c for c in rows if not text or text in c.title.lower() or any(text in l.lower() for l in c.lists)]
    print(f"{'id':>16}  {'kind':<10}  {'lists / folders':<28}  title")
    for c in rows:
        print(f"{c.id:>16}  {c.kind:<10}  {', '.join(c.lists)[:28]:<28}  {c.title}")
    print(f"{len(rows)} chats")
    return 0


def _option(argv: list[str], name: str) -> str | None:
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1]
    return None


def _options(argv: list[str], name: str) -> list[str]:
    """Every value of a repeatable option: --chat a --chat b -> ["a", "b"]."""
    return [argv[i + 1] for i, arg in enumerate(argv) if arg == name and i + 1 < len(argv)]


def _loaded_chats(db) -> list[int]:
    """Chats that already have messages in the archive, most messages first; not those switched out of "all chats"
    in their own settings (D080)."""
    from kept.store import chat_settings
    left_out = chat_settings.left_out_of_all(db)
    return [r[0] for r in db.execute("SELECT chat_id FROM messages GROUP BY chat_id ORDER BY count(*) DESC")
            if r[0] not in left_out]


def _int_option(argv: list[str], name: str) -> int | None:
    value = _option(argv, name)
    if value is None:
        return None
    if not value.isdigit():
        raise ValueError(f"{name} needs a whole number, got {value!r}")
    return int(value)


def _ocr(argv: list[str]) -> int:
    from kept.store import archive
    from kept.steps import ocr
    from kept.core import settings
    rules = settings.load()
    engine = ocr.engine_from(rules)
    if engine is None:
        print(f"OCR is off: none of {', '.join(rules.ocr.engines) or 'no engine'} can run here (see logs/kept.log).")
        return 1
    db = archive.connect()
    try:
        chats = [int(c) for c in _options(argv, "--chat") if c.lstrip("-").isdigit()] or [None]
        for chat_id in chats:
            done = ocr.read_pending(db, engine, chat_id, str(chat_id) if chat_id else "all chats",
                                    every_seconds=rules.ocr.video_every_seconds, frame_count=rules.ocr.video_frames)
            print(f"{chat_id or 'All chats'}: {done} pictures read ({engine.name}, {', '.join(engine.languages)}).")
    finally:
        db.close()
    return 0


def _work(argv: list[str]) -> int:
    from kept.store import archive
    from kept.steps import pipeline
    from kept.sources.telegram import sync
    from kept.core import settings, units
    rules = settings.load()
    chats = [int(c) for c in _options(argv, "--chat") if c.lstrip("-").isdigit()] or [None]
    for chat_id in chats:
        steps = sync.offline_steps(rules, chat_id, str(chat_id) if chat_id else "all chats")
        if not steps:
            print("Nothing to run: OCR and Whisper are both off or cannot run here (see logs/kept.log).")
            return 1
        runner = pipeline.Runner(archive.connect, label=str(chat_id) if chat_id else "all chats", chat_id=chat_id)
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
        print(f"{chat_id or 'All chats'}: {done}." + "".join(f" {name} stopped: {why}."
                                                             for name, why in report.errors.items()))
    return 0


def _verify(argv: list[str]) -> int:
    from kept.store import archive
    from kept.sources.telegram import verify
    deep, fix = "--deep" in argv, "--repair" in argv
    db = archive.connect()
    try:
        total = db.execute("SELECT count(*) FROM message_files WHERE status = 'stored'").fetchone()[0]
        found = verify.check(db, deep)
        print(verify.report(found, total, deep))
        problems = sum(len(rows) for rows in found.values())
        if fix and problems:
            queued = verify.repair(db, found)
            db.commit()
            print(f"Queued {queued} file{'s' if queued != 1 else ''} for a fresh download: the next sync gets them.")
        elif problems:
            print("Run with --repair to download them again.")
    finally:
        db.close()
    return 0


def _transcribe(argv: list[str]) -> int:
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
        chats = [int(c) for c in _options(argv, "--chat") if c.lstrip("-").isdigit()] or [None]
        for chat_id in chats:
            done = speech.read_all(db, rules, chat_id, str(chat_id) if chat_id else "all chats")
            print(f"{chat_id or 'All chats'}: {done} files heard ({engine.version}, {engine.backend}, "
                  f"{engine.threads} threads, batches of {engine.batch}).")
    finally:
        db.close()
    return 0


def _links(argv: list[str]) -> int:
    from kept.store import archive
    from kept.sources.telegram import sync
    from kept.core import settings
    from kept.core.throttle import Throttle
    specs, loaded = _options(argv, "--chat"), "--loaded" in argv
    if not specs and not loaded:
        print("usage: links --chat <saved | id | @username | part of a title> [--chat ...] | --loaded [--no-media]")
        return 2
    rules = settings.load()
    td = session.open_session(interactive=False)
    db = archive.connect()
    try:
        targets = _targets(td, db, specs, loaded)
        throttle = Throttle(rules.throttle)
        for chat_id, title in targets.items():
            result = sync.capture_links(td, db, chat_id, title, rules, throttle, with_media="--no-media" not in argv)
            print(f"{title}: {result.files_stored} files stored, {result.files_reused} reused, "
                  f"{result.files_failed} failed, {result.files_gone} gone from Telegram, "
                  f"{result.files_replaced} replaced by new copies.")
    finally:
        db.close()
        session.close(td)
    return 0


def _targets(td, db, specs: list[str], loaded: bool) -> dict[int, str]:
    """chat id -> title for --chat specs and --loaded, every one resolved before any work starts (a typo fails
    fast)."""
    from kept.sources.telegram import chats
    targets: dict[int, str] = {}
    cached = (chats.load_cache() or ([], ""))[0]
    for spec in specs:
        chat_id = chats.resolve(td, spec)
        targets[chat_id] = next((c.title for c in cached if c.id == chat_id), str(chat_id))
    if loaded:  # every chat already archived, titles from the archive's own chat rows
        titles = {r[0]: r[1] for r in db.execute("SELECT chat_id, title FROM chats")}
        for chat_id in _loaded_chats(db):
            targets.setdefault(chat_id, titles.get(chat_id, str(chat_id)))
        print(f"Refreshing {len(targets)} chat{'s' if len(targets) != 1 else ''}: " + ", ".join(targets.values()))
    return targets


def _sync(argv: list[str]) -> int:
    from kept.store import archive
    from kept.sources.telegram import chats, sync
    from kept.core import dates, settings
    from kept.sources.telegram.tdjson import TdError
    from kept.core.throttle import Throttle
    specs = _options(argv, "--chat")
    loaded = "--loaded" in argv
    if not specs and not loaded:
        print("usage: sync --chat <saved | id | @username | part of a title> [--chat ...] | --loaded "
              "[--full] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--skip N] [--limit N] [--no-media] [--no-links]")
        return 2
    since, until = dates.day_start(_option(argv, "--from")), dates.day_end(_option(argv, "--to"))
    if since is not None and until is not None and since > until:
        print("--from is after --to")
        return 2
    skip, limit = _int_option(argv, "--skip") or 0, _int_option(argv, "--limit")
    rules = settings.load()
    td = session.open_session(interactive=False)
    db = archive.connect()
    failed = False
    try:
        targets = _targets(td, db, specs, loaded)
        throttle = Throttle(rules.throttle)  # one budget and pace for the whole run
        for chat_id, title in targets.items():
            try:
                result = sync.sync_chat(td, db, chat_id, title, since, until, rules, throttle,
                                        with_media="--no-media" not in argv, skip=skip, limit=limit,
                                        with_links="--no-links" not in argv, full="--full" in argv)
            except sync.TimedChat as e:  # Telegram deletes its messages after a while: skipped, not a failure
                print(f"{title}: skipped: {e}")
                continue
            except TdError as e:  # one chat failing does not stop the others
                print(f"{title}: failed: {e}")
                failed = True
                continue
            failed = failed or result.files_failed > 0
            print(f"{title}: {result.messages} messages ({result.new_versions} new versions, {result.unchanged} "
                  f"unchanged), {result.files_stored} files stored, {result.files_reused} reused from the archive, "
                  f"{result.files_failed} failed, {result.files_gone} gone from Telegram, "
                  f"{result.files_replaced} replaced by new copies, {result.protected_skipped} protected skipped, "
                  f"{result.self_destructing} self-destructing kept as placeholders.")
    finally:
        db.close()
        session.close(td)
    return 1 if failed else 0


def _media(argv: list[str]) -> int:
    from kept.store import archive, media
    from kept.core import settings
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
    print(__doc__)
    return 2


def _models(argv: list[str]) -> int:
    """`models`: each model, present or not, and what needs it; `models download <name>`; `models check`."""
    from kept.steps import models
    from kept.core import settings, units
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


def _version() -> int:
    found = build.identity()
    print(f"Kept {found['build']}")
    for name, value in build.formats().items():
        print(f"  {name:<8} {value or 'not loaded here'}")
    return 0


def _upgrade_check() -> int:
    record = upgrade.read_record()
    print(f"This Kept: {build.identity()['build']}; the data was last opened by "
          f"{record.get('written_by') or 'no recorded build'} ({config.OUTPUT_DIR})")
    steps = upgrade.plan()
    for step in steps:
        print(f"  {step.line()}")
    refused = any(s.action == "refuse" for s in steps)
    pending = any(s.action == "migrate" for s in steps)
    print("Refused: see above. Nothing was changed." if refused else
          "`kept upgrade` (or any command) would do the above." if pending else "Nothing to do.")
    return 5 if refused else 0


def main(argv: list[str]) -> int:
    from kept.core import log as logfile, settings
    from kept.sources.telegram import tdjson
    for stream in (sys.stdout, sys.stderr):  # into a file (a job's log): UTF-8, whatever the console's code page
        if stream is not None and not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    test = "--test" in argv
    argv = [a for a in argv if a != "--test"]
    command = argv[1] if len(argv) > 1 else ""
    if config.pending_move() and command != "agent" and not os.environ.get("KEPT_JOB_RUN"):
        from kept.keys import agent
        from kept.store import datafolder
        if agent.client("move") is None:  # no Kept running: nothing has the data open
            datafolder.move_pending()
    config.use_environment(production=not test)
    log_settings = settings.load().logging
    console = log_settings.viewer_console_level if command in ("view", "serve", "agent") else log_settings.console_level
    if command == "mcp":  # started by an assistant: stdout is the protocol, stderr only for trouble
        console = "WARNING"
    logfile.setup(log_settings.level, console, log_settings.max_file_mb, log_settings.keep_files)
    tdjson.LOG_PAYLOADS = log_settings.payloads
    logfile.logger.info("%s [%s] %s", " ".join(argv[1:]) or "(no command)", config.environment_name(),
                        build.identity()["build"])
    if command == "version":
        return _version()
    if command == "upgrade" and "--check" in argv:
        return _upgrade_check()
    if command not in ("", "help", "agent"):  # the data in this build's formats before anything opens it (D076)
        try:
            upgrade.prepare(say=print if command != "mcp" else logfile.logger.info)
        except upgrade.UpgradeRefused as e:
            print(f"Not opened: {e}. Nothing was changed.")
            return 5
    if command == "upgrade":
        print("The data is in this build's formats.")
        return 0
    run = _record_start(argv)
    code = 1
    try:
        code = _dispatch(command, argv)
        return code
    except KeyboardInterrupt:
        logfile.logger.warning("stopped (Ctrl+C). Safe to re-run: it continues where it stopped.")
        code = 130
        return code
    except Exception as e:  # anything unexpected: full details to the log, a short line to the terminal
        logfile.logger.exception("command failed")
        print(f"Error: {e}\nDetails: {logfile.LOG_FILE}")
        code = 1
        return code
    finally:
        _record_finish(run, code)


def _record_start(argv: list[str]) -> int | None:
    """A job's run in the history (D065): the row the web page made for it, or a new one for the command line."""
    import os
    from kept.store import archive
    from kept.runs import jobs
    job = jobs.job_of(argv)
    if job is None:
        return None
    jobs.ctrl_break_as_interrupt()  # Stop on the page acts as Ctrl+C
    try:
        db = archive.connect()
        try:
            given = os.environ.get(jobs.JOB_RUN_ENV, "")
            if given.isdigit():
                db.execute("UPDATE job_runs SET pid = ? WHERE id = ?", (os.getpid(), int(given)))
                db.commit()
                return int(given)
            return jobs.record_start(db, job, argv, "command line", os.getpid())
        finally:
            db.close()
    except Exception as e:  # the history must never stop the job itself
        import logging
        logging.getLogger("kept.jobs").warning("run not recorded: %s", e)
        return None


def _record_finish(run: int | None, code: int) -> None:
    if run is None:
        return
    from kept.store import archive
    from kept.runs import jobs
    try:
        db = archive.connect()
        try:
            jobs.record_finish(db, run, code)
        finally:
            db.close()
    except Exception as e:
        import logging
        logging.getLogger("kept.jobs").warning("run end not recorded: %s", e)


def _dispatch(command: str, argv: list[str]) -> int:
    try:
        if command == "login":
            return _login(argv[2:])
        if command == "keys":
            return _keys()
        if command == "whoami":
            return _whoami()
        if command == "proxy-secret":
            return _proxy_secret()
        if command == "mcp":
            from kept.assistants import mcp
            return mcp.serve()
        if command == "agent":  # started by serve only (D072)
            from kept.keys import agent
            parent = _option(argv[2:], "--parent")
            return agent.run(int(parent) if parent else None)
        if command == "chats":
            return _chats(argv[2:])
        if command == "media":
            return _media(argv[2:])
        if command == "sync":
            return _sync(argv[2:])
        if command == "links":
            return _links(argv[2:])
        if command == "work":
            return _work(argv)
        if command == "ocr":
            return _ocr(argv[2:])
        if command == "transcribe":
            return _transcribe(argv[2:])
        if command == "verify":
            return _verify(argv[2:])
        if command == "models":
            return _models(argv[2:])
        if command in ("view", "serve"):
            from kept.viewer import viewer
            port = _option(argv[2:], "--port")
            viewer.serve(int(port) if port else None, open_browser="--no-browser" not in argv,
                         with_scheduler=command == "serve",
                         with_tray=command == "serve" and "--no-tray" not in argv)
            return 0
    except vault.VaultError as e:
        print(f"Secret store: {e}.")
        return 3
    except session.LoginRequired as e:
        print(e)
        return 4
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
