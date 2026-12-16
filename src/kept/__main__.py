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
    doctor [--fix [--telegram]]
                     count what is missing, by kind and by chat: the search indexes, facts, fingerprints, text in
                     pictures, transcripts, files not downloaded or stored wrong, history not read, links never
                     asked about; changes nothing. --fix makes the quick ones at once and queues the Offline steps;
                     --telegram also queues a sync of the chats missing files or history and a link capture
    jobs [list | stop RUN... | log RUN [LINES]]
                     what runs (from the Jobs page, a schedule or the command line), what is queued, which steps
                     hold or wait for their turn and a graphics card; stop runs by number (within seconds, what they
                     kept stays); the end of a run's log
    tool [NAME [VALUES] [--option VALUE ...] [--json]]
                     the AI assistants' tools on the command line, for agents and scripts: search, get_message,
                     context, timeline, list_chats, list_tags, get_picture (--save FILE), and the changes when
                     allowed. The same answers and limits as MCP: only when the archive is shared with assistants,
                     only the chats shared one by one. Without NAME: the tools and their options. --json: what an
                     assistant receives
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
from kept.cli import options, telegram, steps, data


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
    if command in ("mcp", "tool"):  # for an assistant or a script: stdout is the answer, stderr only for trouble
        console = "WARNING"
    logfile.setup(log_settings.level, console, log_settings.max_file_mb, log_settings.keep_files)
    tdjson.LOG_PAYLOADS = log_settings.payloads
    logfile.logger.info("%s [%s] %s", " ".join(argv[1:]) or "(no command)", config.environment_name(),
                        build.identity()["build"])
    if command == "version":
        return data.version()
    if command == "upgrade" and "--check" in argv:
        return data.upgrade_check()
    if command not in ("", "help", "agent"):  # the data in this build's formats before anything opens it (D076)
        try:
            upgrade.prepare(say=print if command not in ("mcp", "tool") else logfile.logger.info)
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
    from kept.core import children
    from kept.steps import pipeline
    children.tie_to_this_process()  # its model servers end with it, however it ends (D089)
    pipeline.use_leases()  # its steps take turns with other jobs' (D089)
    try:
        db = archive.connect()
        try:
            given = os.environ.get(jobs.JOB_RUN_ENV, "")
            if given.isdigit():
                db.execute("UPDATE job_runs SET pid = ? WHERE id = ?", (os.getpid(), int(given)))
                db.commit()
                run = int(given)
            else:
                run = jobs.record_start(db, job, argv, "command line", os.getpid())
            jobs.watch_stop(run)  # Stop on the page reaches it even from a viewer started after it
            return run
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
            return telegram.login(argv[2:])
        if command == "keys":
            return telegram.keys()
        if command == "whoami":
            return telegram.whoami()
        if command == "proxy-secret":
            return telegram.proxy_secret()
        if command == "mcp":
            from kept.assistants import mcp
            return mcp.serve()
        if command == "agent":  # started by serve only (D072)
            from kept.keys import agent
            parent = options.option(argv[2:], "--parent")
            return agent.run(int(parent) if parent else None)
        if command == "chats":
            return telegram.chats(argv[2:])
        if command == "media":
            return data.media(argv[2:])
        if command == "sync":
            return telegram.sync(argv[2:])
        if command == "links":
            return telegram.links(argv[2:])
        if command == "work":
            return steps.work(argv)
        if command == "ocr":
            return steps.ocr(argv[2:])
        if command == "transcribe":
            return steps.transcribe(argv[2:])
        if command == "verify":
            return telegram.verify(argv[2:])
        if command == "models":
            return data.models(argv[2:])
        if command == "doctor":
            return data.doctor(argv[2:])
        if command == "jobs":
            from kept.cli import runs
            return runs.jobs(argv[2:])
        if command == "tool":
            from kept.cli import tool
            return tool.tool(argv[2:])
        if command in ("view", "serve"):
            from kept.viewer import viewer
            port = options.option(argv[2:], "--port")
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
