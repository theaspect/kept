"""kept's command line as a tree (D092, Q104), shaped like the AWS CLI: `kept GROUP ACTION [options]`, help at every
level (`kept help`, `kept telegram help`, `kept telegram sync help`), exit 0 done, 1 failed, 2 a wrong command line.

The groups: those modules publish first (`telegram`: what talks to Telegram, its manifest's `commands`, D101
step 5), then the core's: the archive's reading commands (`chats`, `messages`, `files`, `tags`: reading.py, with
--output, paging and JSON input), `steps` (the offline steps), `jobs`, `doctor`, `models`, `media`; and on their own
`serve`, `view`, `version`, `upgrade`. The actions keep their code (steps.py, data.py, runs.py, a module's
own): the tree hands them the rest of the command line."""

import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

from kept.core import registry
from kept.core.shapes import Action  # beside the registry (lean core item 16)

# its point (D101, D218): each module's command groups, `kept GROUP`: group -> (summary, {action: Action})
COMMANDS = registry.declare(registry.Point("kept.commands", dict))

if TYPE_CHECKING:  # loaded when a command answers, as before
    from kept.cli.answers import Command


def _steps(name: str) -> Callable[[list[str]], int]:
    def run(rest: list[str]) -> int:
        from kept.cli import steps

        return getattr(steps, name)(rest)

    return run


def _mend(rest: list[str]) -> int:
    from kept.runs import mend

    return mend.cli()


def _data(name: str, *first: str) -> Callable[[list[str]], int]:
    def run(rest: list[str]) -> int:
        from kept.cli import data

        return getattr(data, name)([*first, *rest])

    return run


def _secret_store(action: str) -> Callable[[list[str]], int]:
    def run(rest: list[str]) -> int:
        from kept.cli import secret_store

        return getattr(secret_store, action)(rest)

    return run


def _jobs(action: str) -> Callable[[list[str]], int]:
    def run(rest: list[str]) -> int:
        from kept.cli import runs

        return runs.jobs([action, *rest])

    return run


def _serve(viewer_only: bool) -> Callable[[list[str]], int]:
    def run(rest: list[str]) -> int:
        from kept.cli import options
        from kept.viewer import viewer

        port = options.option(rest, "--port")
        viewer.serve(
            int(port) if port else None,
            open_browser="--no-browser" not in rest,
            with_scheduler=not viewer_only,
            with_tray=not viewer_only and "--no-tray" not in rest,
        )
        return 0

    return run


def _agent(rest: list[str]) -> int:
    from kept.cli import options
    from kept.keys import agent

    parent = options.option(rest, "--parent")
    return agent.run(int(parent) if parent else None)


def _version(rest: list[str]) -> int:
    if rest[:1] == ["check"]:
        from kept.core import updates

        return updates.command(rest[1:])
    from kept.cli import data

    return data.version()


def _uninstall(rest: list[str]) -> int:
    """Remove kept from this PC, as Settings > Remove kept: the program folder and its shortcuts go once this command
    has ended; the data folder stays. Not while serve runs (it holds the program's files): stop it first."""
    from kept.core import install
    from kept.keys import agent

    if agent.client("command line") is not None:
        print(
            "kept is running: stop it first (`kept stop`), or use Settings > Remove kept, which stops it.",
            file=sys.stderr,
        )
        return 1
    state = install.removal_state()
    if state["possible"]:
        print(f"Not removed: {state['possible']}", file=sys.stderr)
        return 1
    print(
        f"This removes the program folder {state['program']} and kept's shortcuts. The data folder "
        f"{state['data']} stays (your archive, the secret store, the login)."
    )
    if "--yes" not in rest and input("Remove kept from this PC? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing removed.")
        return 1
    try:
        program = install.remove()
    except install.InstallError as e:
        print(f"Not removed: {e}", file=sys.stderr)
        return 1
    print(f"Removing {install.shown(program)} once this command has ended.")
    return 0


def _stop(rest: list[str]) -> int:
    """Stop kept, as the tray icon's Stop serve and Settings > Stop kept (D160): the runs serve started stop and save
    what they did, the secret store locks; a run typed in a terminal goes on."""
    import time

    from kept.core import processes, runfiles

    found = runfiles.serve()
    if found is None:
        print("kept is not running.")
        return 0
    try:
        ending = runfiles.ask_serve(found, "GET", "/api/serve/stop")
    except (OSError, ValueError) as e:
        print(f"kept (process {found['pid']}) does not answer at {found['url']}: {e}", file=sys.stderr)
        return 1
    print(f"kept runs at {found['url']} (process {found['pid']}).")
    for run in ending["runs"]:
        print(
            f"  stops: run {run['run']}  {run['title']}"
            + (f" ({run['what']})" if run["what"] else "")
            + ": it saves what it did and goes on next time"
        )
    if ending["queued"]:
        print(f"  {ending['queued']} queued job{'s' if ending['queued'] != 1 else ''} wait for the next start")
    print("  the secret store locks (its agent ends with kept)")
    if "--yes" not in rest and input("Stop kept? [y/N] ").strip().lower() not in ("y", "yes"):
        print("kept goes on.")
        return 1
    try:
        runfiles.ask_serve(found, "POST", "/api/serve/stop", {"confirm": True, "from": "kept stop"})
    except (OSError, ValueError) as e:
        print(f"Not stopped: {e}", file=sys.stderr)
        return 1
    # serve, and the runs it started: a run said it stopped and still wrote for five seconds, and kept started again
    # meanwhile failed to open the archive (2026-12-21); its runs get a grace period to save (Q136)
    pids = [int(found["pid"]), *(int(r["pid"]) for r in ending["runs"] if r.get("pid"))]
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and any(processes.running(pid) for pid in pids):
        time.sleep(0.5)
    if any(processes.running(pid) for pid in pids):
        print("kept was asked to stop and is still ending its runs.")
        return 0
    print("kept stopped.")
    return 0


def _upgrade(rest: list[str]) -> int:  # the upgrade itself ran before any command (__main__)
    print("The data is in this build's formats.")
    return 0


GROUPS: dict[str, tuple[str, dict[str, Action]]] = {
    "chats": ("the archived chats (reading: --output, paging)", {}),
    "settings": ("the settings, as the settings page keeps them", {}),
    "links": ("a message's links, what a link becomes, the mirrors and their Test", {}),
    "errors": ("what failed and is retried by the next sync, and the log's recent warnings", {}),
    "data": ("where the data is, and moving it to another folder", {}),
    "setup": ("the setup guide: its state, what to do with photos and videos, finishing it", {}),
    "background": ("the background work's level, as the menu and the tray set it: off, low or full power (D132)", {}),
    "messages": ("the archived messages: search, one in full, a chat's in order (reading)", {}),
    "files": ("a message's files: list them, save one (reading)", {}),
    "tags": ("your own tags: list, add, remove (reading)", {}),
    "secrets": (
        "the secret store: whether it is open, what it holds (names only); open, lock or create it; its ways in",
        {
            "status": Action(
                "", "open or locked, its ways in, the secrets' names (never their values)", _secret_store("status")
            ),
            "unlock": Action(
                "[--passphrase]",
                "open it for every command while serve runs (Windows Hello, or the passphrase typed hidden)",
                _secret_store("unlock"),
            ),
            "lock": Action("", "lock it now", _secret_store("lock")),
            "create": Action(
                "[--hello]",
                "create it: a passphrase, or Windows Hello with a recovery key (typed hidden, twice; save it first)",
                _secret_store("create"),
            ),
            "add-unlock": Action(
                "--passphrase|--hello [--label TEXT]",
                "one more way to open it (it opens first); passkeys on the Secrets page",
                _secret_store("add_unlock"),
            ),
            "remove-unlock": Action(
                "ID", "remove a way in, by the id `status` shows (never the last one)", _secret_store("remove_unlock")
            ),
            "put": Action(
                "NAME [--kind KIND] [--account TEXT]",
                "save a secret under NAME (proxy/home): its value typed "
                "hidden, never shown again; kinds: telegram-api, proxy, google-cookies, mail-password, api-key, "
                "worker-token, other",
                _secret_store("put"),
            ),
            "remove": Action("NAME [--yes]", "remove a secret, by the name `status` shows", _secret_store("remove")),
        },
    ),
    "steps": (
        "the offline steps over the archive, every module's at once (one module's: kept ocr read, kept "
        "whisper transcribe); no Telegram",
        {
            "run": Action(
                "[--chat ID ...]", "every offline step at once, each within its limits (GPU, CPU)", _steps("work")
            ),
        },
    ),
    "jobs": (
        "what runs, what is queued, which steps hold a graphics card",
        {
            "list": Action(
                "",
                "the runs (from the Jobs page, a schedule or the command line), the queue, the steps' turns",
                _jobs("list"),
            ),
            "stop": Action("RUN [RUN ...]", "stop runs by number: within seconds; what they kept stays", _jobs("stop")),
            "log": Action("RUN [LINES]", "the end of a run's log (200 lines)", _jobs("log")),
            "wait": Action(
                "[RUN ...] [--timeout MINUTES]",
                "return when these runs end, saying how (at once when over already); none: when nothing runs or "
                "waits; exit 0 done, 3 one failed, 1 timed out (12 hours unless given)",
                _jobs("wait"),
            ),
            "start": Action(
                "[NAME [options]]",
                "start a job now, or queue it behind the run holding what it needs; no NAME: "
                "the jobs and their options (--chat ID, --loaded, --full, --from...)",
                _jobs("start"),
            ),
            "cancel": Action("N", "take a job out of the queue", _jobs("cancel")),
            "schedules": Action("", "the schedules: what runs every so often while serve runs", _jobs("schedules")),
            "schedule": Action(
                "NAME --every MINUTES [options]", "run a job every so often (while serve runs)", _jobs("schedule")
            ),
            "unschedule": Action("N", "remove a schedule", _jobs("unschedule")),
            "enable": Action("N", "turn a schedule on", _jobs("enable")),
            "disable": Action("N", "turn a schedule off", _jobs("disable")),
        },
    ),
    "doctor": (
        "what is missing in the archive, and what makes it",
        {
            "check": Action("", "count what is missing, by kind and by chat; changes nothing", _data("doctor")),
            "fix": Action(
                "[--telegram]",
                "make the quick things at once and queue the offline steps; --telegram also "
                "queues syncs and link captures of the chats concerned",
                _data("doctor", "--fix"),
            ),
            "mend": Action(
                "",
                "one background run now: the quick things, then (the secret store open) the chats with "
                "files or history missing, links, the offline steps, a quick sync of chats not checked for a "
                "while; serve starts it by itself when idle (Settings, In the background)",
                _mend,
            ),
        },
    ),
    "models": (
        "the models (Whisper, embeddings, vision), downloaded on demand; an engine's Test",
        {
            "list": Action("", "each model: here or missing, and what needs it", _data("models")),
            "download": Action("NAME", "fetch one (resumes; checked by SHA-256)", _data("models", "download")),
            "check": Action("", "hash every present file", _data("models", "check")),
        },
    ),
    "media": (
        "where files are kept: inside the database or as files",
        {
            "stats": Action("", "how much is inside SQLite and how much in files", _data("media", "stats")),
            "rebalance": Action(
                "", "apply the current settings to everything not placed by hand", _data("media", "rebalance")
            ),
            "move-out": Action(
                "SHA... | --ext .pdf [--min-size BYTES | --min-mb MB]",
                "move items into files by hand "
                "(recorded; never undone by rebalance; the Jobs page's Move files by hand)",
                _data("media", "move-out"),
            ),
            "move-in": Action(
                "SHA... | --ext .pdf [--min-size BYTES | --min-mb MB]",
                "move items into the database by hand",
                _data("media", "move-in"),
            ),
        },
    ),
}
TOP: dict[str, Action] = {
    "serve": Action(
        "[--port N] [--no-browser] [--no-tray]",
        "the viewer, with the scheduler and the tray icon: scheduled and queued jobs run while it runs",
        _serve(False),
    ),
    "view": Action(
        "[--port N] [--no-browser]", "only the viewer: the archive in your browser, nothing runs", _serve(True)
    ),
    "version": Action(
        "[check]",
        "this build and the data formats it writes; check: ask GitHub whether a newer "
        "kept is published, and how to update",
        _version,
    ),
    "upgrade": Action(
        "[--check]",
        "bring the data to this build's formats (every command does it first, after a "
        "backup); --check says what would be done",
        _upgrade,
    ),
    "stop": Action(
        "[--yes]",
        "stop kept (serve), as the tray icon's Stop serve and Settings > Stop kept: the runs "
        "it started save what they did and go on next time; the secret store locks",
        _stop,
    ),
    "uninstall": Action(
        "[--yes]",
        "remove kept from this PC (the program folder and its shortcuts; the data "
        "folder stays), as Settings > Remove kept",
        _uninstall,
    ),
    "agent": Action("--parent PID", "the key agent, started by serve", _agent, hidden=True),
}


def module_groups() -> dict[str, tuple[str, dict[str, Action]]]:
    """Every module's command groups (`kept telegram ...`), in the build's order; the first module naming a group
    wins."""
    found: dict[str, tuple[str, dict[str, Action]]] = {}
    for theirs in registry.contributions(COMMANDS):
        for group, spec in theirs.items():
            found.setdefault(group, spec)
    return found


def groups() -> dict[str, tuple[str, dict[str, Action]]]:
    """The modules' groups (in the build's order), then the core's."""
    return {**module_groups(), **GROUPS}


def answering() -> dict[tuple[str, str], "Command"]:
    from kept.cli import answers

    return answers.commands()


def actions(group: str) -> dict[str, Action | None]:
    """A group's actions: its own (cli/telegram.py, steps.py...) and those that answer (answers.py) as None."""
    found: dict[str, Action | None] = dict(groups()[group][1])
    found.update({action: None for g, action in answering() if g == group and action})
    return found


def answer_only(group: str) -> bool:
    """A group whose every action answers: its stdout is for a program (an agent, a script)."""
    known = groups()
    return group in known and not known[group][1] or (group, "") in answering()


def top_help() -> str:
    lines = ["usage: kept GROUP ACTION [options]   (kept GROUP help, kept GROUP ACTION help, kept --version)", ""]
    known = groups()
    width = max(len(g) for g in known)
    for group, (summary, _) in known.items():
        lines.append(f"  {group:<{width}}  {summary}: {', '.join(actions(group))}")
    lines.append("")
    for name, action in TOP.items():
        if not action.hidden:
            lines.append(f"  {name:<{width}}  {action.summary}")
    for (group, action), spec in answering().items():
        if not action:
            lines.append(f"  {group:<{width}}  {spec.summary}")
    lines += [
        "",
        "The commands that answer (chats, messages, files, tags, settings, links, health, models test) take "
        "--output text|json|table|off (or KEPT_OUTPUT), --cli-input-json and --generate-cli-skeleton; lists "
        "take --max-items and --starting-token.",
        "--test anywhere: Telegram's test servers instead of your account. Log: logs/kept.log.",
    ]
    return "\n".join(lines)


def group_help(group: str) -> str:
    from kept.cli import answers

    lines = [f"kept {group}: {groups()[group][0]}", ""]
    for name, action in actions(group).items():
        if action is None:
            spec = answering()[(group, name)]
            lines += [f"  {answers.usage(group, name)}", f"      {spec.summary}"]
        else:
            lines += [f"  kept {group} {name} {action.usage}".rstrip(), f"      {action.summary}"]
    return "\n".join(lines)


def _asks_help(words: list[str]) -> bool:
    return bool(words) and words[0] in ("help", "--help", "-h")


def dispatch(words: list[str]) -> int:
    """Run `kept WORDS...`: a group's action, a command of its own, or help."""
    from kept.cli import answers

    if not words or _asks_help(words):
        print(top_help())
        return 0 if words else 2
    if words[0] == "--version":  # as every tool answers it: the same as `kept version`
        words = ["version", *words[1:]]
    first, rest = words[0], words[1:]
    if (first, "") in answering():  # a command of its own that answers (health)
        return answers.run(first, "", rest)
    if first in TOP:
        if _asks_help(rest):
            print(f"kept {first} {TOP[first].usage}".rstrip() + f"\n\n{TOP[first].summary}")
            return 0
        return TOP[first].run(rest)
    if first not in groups():
        print(f"kept: no command {first!r}\n\n{top_help()}", file=sys.stderr)
        return 2
    if not rest or _asks_help(rest):
        print(group_help(first))
        return 0 if rest else 2
    action, rest = rest[0], rest[1:]
    found = actions(first)
    if action not in found:
        print(f"kept {first}: no action {action!r}\n\n{group_help(first)}", file=sys.stderr)
        return 2
    chosen = found[action]
    if chosen is None:
        return answers.run(first, action, rest)
    if _asks_help(rest):
        print(f"kept {first} {action} {chosen.usage}".rstrip() + f"\n\n{chosen.summary}")
        return 0
    if "--output" in rest:
        print(f"kept {first} {action}: --output is for the commands that answer (kept help)", file=sys.stderr)
        return 2
    return chosen.run(rest)


def quiet(words: list[str]) -> bool:
    """Commands whose stdout is an answer for a program (an assistant, a script): the log stays off the console."""
    if not words or any(w in ("help", "--help", "-h") for w in words) or (len(words) == 1 and words[0] in groups()):
        return True  # help (a group alone shows its help): only the help
    return answer_only(words[0])
