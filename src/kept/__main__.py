"""Command line: kept GROUP ACTION [options] [--test] (run from src/). `kept help` lists the commands (cli/tree.py,
D092); --test uses Telegram's test servers instead of your account (D012). Detailed log: logs/kept.log (secrets
masked); TDLib's own log: logs/tdlib.log."""

import os
import sys

from kept import upgrade
from kept.core import build, config, limits, registry
from kept.keys import vault


def main(argv: list[str]) -> int:
    from kept.core import log as logfile
    from kept.core import settings

    for stream in (sys.stdout, sys.stderr):  # into a file (a job's log): UTF-8, whatever the console's code page
        reconfigure = getattr(stream, "reconfigure", None)
        if stream is not None and not stream.isatty() and callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")
    test = "--test" in argv
    argv = [a for a in argv if a != "--test"]
    command = argv[1] if len(argv) > 1 else ""
    from kept.core import install

    if install.wait_for_previous() and command == "serve":  # restarted by the guide (D128): its page reloads itself
        argv = [*argv, "--no-browser"]
    laid_out = False
    checking = command == "upgrade" and "--check" in argv
    if command != "agent" and not checking and not os.environ.get("KEPT_JOB_RUN"):  # before a move, the log, the data
        try:
            laid_out = upgrade.prepare_folders()
        except upgrade.UpgradeRefused as e:
            print(f"Not opened: {e}. Nothing was changed.")
            return 5
    if config.pending_move() and command != "agent" and not os.environ.get("KEPT_JOB_RUN"):
        from kept.keys import agent
        from kept.store import datafolder

        if agent.client("move") is None:  # no kept running: nothing has the data open
            datafolder.move_pending()
    config.use_environment(production=not test)
    log_settings = settings.load().logging
    console = log_settings.viewer_console_level if command in ("view", "serve", "agent") else log_settings.console_level
    from kept.cli import tree

    quiet = tree.quiet(argv[1:])
    if quiet:  # for an assistant or a script: stdout is the answer, stderr only for trouble
        console = "WARNING"
    logfile.setup(log_settings.level, console, log_settings.max_file_mb, log_settings.keep_files)
    for module_logging in registry.services("logging"):  # what each module logs (Telegram: its payloads)
        module_logging(log_settings)
    logfile.logger.info(
        "%s [%s] %s", " ".join(argv[1:]) or "(no command)", config.environment_name(), build.identity()["build"]
    )
    if laid_out:
        logfile.logger.info("upgrade: the data folder is laid out by level (D254)")
    if command == "version" and argv[2:3] == ["check"]:  # asks GitHub, only when asked (D123)
        from kept.core import updates

        return updates.command(argv[3:])
    if command == "version":
        from kept.cli import data

        return data.version()
    if command == "upgrade" and "--check" in argv:
        from kept.cli import data

        return data.upgrade_check()
    asks_help = not command or any(w in ("help", "--help", "-h") for w in argv[1:])
    if not asks_help and command != "agent":  # the data in this build's formats before anything opens it (D076)
        try:
            upgrade.prepare(say=logfile.logger.info if quiet else print)
        except upgrade.UpgradeRefused as e:
            print(f"Not opened: {e}. Nothing was changed.")
            return 5
    if command == "upgrade":
        print("The data is in this build's formats.")
        return 0
    run = None if asks_help else _record_start(argv)  # a help request is no run
    code = 1
    try:
        code = _dispatch(argv)
        return code
    except KeyboardInterrupt:
        from kept.runs import jobs

        logfile.logger.warning(
            "stopped: %s. Safe to re-run: it continues where it stopped.", jobs.stopped_by or "Ctrl+C"
        )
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

    from kept.runs import jobs
    from kept.store import archive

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
                jobs.wait_for_way(db, job)  # a background run holding Telegram's session stops first (D106)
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
    from kept.runs import jobs
    from kept.store import archive

    try:
        db = archive.connect()
        try:
            jobs.record_finish(db, run, code)
        finally:
            db.close()
    except Exception as e:
        import logging

        logging.getLogger("kept.jobs").warning("run end not recorded: %s", e)


def _dispatch(argv: list[str]) -> int:
    from kept.cli import tree

    try:
        return tree.dispatch(argv[1:])
    except vault.VaultError as e:
        print(f"Secret store: {e}.")
        return 3
    except registry.LoginRequired as e:  # a source not logged in here: how to log in
        print(e)
        return 4
    except limits.Busy as e:  # what it needs stayed taken for the whole wait (D118): who holds it
        print(f"Not started: {e}. Try again when it is done.")
        return 5


if __name__ == "__main__":
    sys.exit(main(sys.argv))
