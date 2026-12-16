"""Kept's command line as a tree (D092, Q104), shaped like the AWS CLI: `kept GROUP ACTION [options]`, help at every
level (`kept help`, `kept telegram help`, `kept telegram sync help`), exit 0 done, 1 failed, 2 a wrong command line.

The groups: `telegram` (what talks to Telegram), the archive's reading commands (`chats`, `messages`, `files`,
`tags`: reading.py, with --output, paging and JSON input), `steps` (the offline steps), `jobs`, `doctor`, `models`,
`media`; and on their own `serve`, `view`, `mcp`, `version`, `upgrade`. The actions that existed before keep their
code (cli/telegram.py, steps.py, data.py, runs.py): the tree hands them the rest of the command line."""

import sys
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Action:
    usage: str                          # the options, after "kept GROUP ACTION"
    summary: str
    run: Callable[[list[str]], int]     # given the words after the action
    hidden: bool = False                # started by Kept itself (agent)


def _telegram(name: str) -> Callable[[list[str]], int]:
    def run(rest: list[str]) -> int:
        from kept.cli import telegram
        fn = getattr(telegram, name)
        return fn(rest) if name in ("login", "chats", "sync", "links", "verify") else fn()
    return run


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


def _logout(rest: list[str]) -> int:
    from kept.core import config
    from kept.sources.telegram import session
    print(f"This deletes the login on this PC ({config.TDLIB_DIR}) and its key in the secret store; the API keys and "
          f"the archive stay. `kept telegram login` logs in again.")
    if input("Type 'logout' to continue: ").strip() != "logout":
        print("cancelled")
        return 1
    session.reset()
    print("Logged out on this PC.")
    return 0


def _serve(viewer_only: bool) -> Callable[[list[str]], int]:
    def run(rest: list[str]) -> int:
        from kept.cli import options
        from kept.viewer import viewer
        port = options.option(rest, "--port")
        viewer.serve(int(port) if port else None, open_browser="--no-browser" not in rest,
                     with_scheduler=not viewer_only, with_tray=not viewer_only and "--no-tray" not in rest)
        return 0
    return run


def _mcp(rest: list[str]) -> int:
    from kept.assistants import mcp
    return mcp.serve()


def _agent(rest: list[str]) -> int:
    from kept.cli import options
    from kept.keys import agent
    parent = options.option(rest, "--parent")
    return agent.run(int(parent) if parent else None)


def _version(rest: list[str]) -> int:
    from kept.cli import data
    return data.version()


def _upgrade(rest: list[str]) -> int:  # the upgrade itself ran before any command (__main__)
    print("The data is in this build's formats.")
    return 0


CHATS = "--chat <saved|id|@name|title> [--chat ...] | --loaded"
GROUPS: dict[str, tuple[str, dict[str, Action]]] = {
    "telegram": ("what talks to Telegram: the login, the chat list, syncs, link captures", {
        "login": Action("[--reset]", "log in: a window asks for the API keys, then the phone, the code and the "
                        "two-step password here; --reset forgets the login and the stored API keys first",
                        _telegram("login")),
        "logout": Action("", "forget the login on this PC (the API keys and the archive stay)", _logout),
        "keys": Action("", "replace the stored API keys (a window; one fingerprint)", _telegram("keys")),
        "whoami": Action("", "open the session and print the account's name", _telegram("whoami")),
        "proxy-secret": Action("", "store the proxy's password or MTProto secret (empty removes it); the proxy is "
                               "set on the settings page", _telegram("proxy_secret")),
        "chats": Action("[TEXT] [--refresh]", "your chats in Telegram (id, kind, lists and folders, title), from "
                        "the local cache; TEXT filters by title or folder; --refresh asks Telegram again",
                        _telegram("chats")),
        "sync": Action(f"{CHATS} [--full] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--skip N] [--limit N] "
                       f"[--no-media] [--no-links]",
                       "archive chats: messages and their versions, link previews, files; then text in pictures, "
                       "transcripts, the search index. Incremental: the new messages and the last days again "
                       "(Settings, Sync); --full reads every message again. Safe to interrupt and run again",
                       _telegram("sync")),
        "capture-links": Action(f"{CHATS} [--no-media]", "ask Telegram about the links of archived messages not "
                                "captured yet (previews, Instant View, mirrors, linked posts), without reading the "
                                "history again", _telegram("links")),
        "verify-files": Action("[--deep] [--repair]", "check stored files against Telegram's sizes and their roles; "
                               "--deep hashes every file again; --repair queues the suspicious ones for a fresh "
                               "download", _telegram("verify")),
    }),
    "chats": ("the archived chats (reading: --output, paging)", {}),
    "settings": ("the settings, as the settings page keeps them", {}),
    "links": ("a message's links, what a link becomes, the mirrors and their Test", {}),
    "errors": ("what failed and is retried by the next sync, and the log's recent warnings", {}),
    "data": ("where the data is, and moving it to another folder", {}),
    "setup": ("the setup guide: its state, what to do with photos and videos, finishing it", {}),
    "messages": ("the archived messages: search, one in full, a chat's in order (reading)", {}),
    "files": ("a message's files: list them, save one (reading)", {}),
    "tags": ("your own tags: list, add, remove (reading)", {}),
    "secrets": ("the secret store: whether it is open, what it holds (names only); open, lock or create it; its ways "
                "in", {
        "status": Action("", "open or locked, its ways in, the secrets' names (never their values)",
                         _secret_store("status")),
        "unlock": Action("[--passphrase]", "open it for every command while serve runs (Windows Hello, or the "
                         "passphrase typed hidden)", _secret_store("unlock")),
        "lock": Action("", "lock it now", _secret_store("lock")),
        "create": Action("[--hello]", "create it: a passphrase, or Windows Hello with a recovery key (typed hidden, "
                         "twice; save it first)", _secret_store("create")),
        "add-unlock": Action("--passphrase|--hello [--label TEXT]", "one more way to open it (it opens first); "
                             "passkeys on the Secrets page", _secret_store("add_unlock")),
        "remove-unlock": Action("ID", "remove a way in, by the id `status` shows (never the last one)",
                                _secret_store("remove_unlock")),
    }),
    "steps": ("the offline steps over the archive: text in pictures, transcripts, the search index; no Telegram", {
        "run": Action("[--chat ID ...]", "every offline step at once, each within its limits (GPU, CPU)",
                      _steps("work")),
        "ocr": Action("[--chat ID ...]", "only the text in pictures ([ocr] engines)", _steps("ocr")),
        "transcribe": Action("[--chat ID ...]", "only Whisper, for videos and voice messages", _steps("transcribe")),
    }),
    "jobs": ("what runs, what is queued, which steps hold a graphics card", {
        "list": Action("", "the runs (from the Jobs page, a schedule or the command line), the queue, the steps' "
                       "turns", _jobs("list")),
        "stop": Action("RUN [RUN ...]", "stop runs by number: within seconds; what they kept stays", _jobs("stop")),
        "log": Action("RUN [LINES]", "the end of a run's log (200 lines)", _jobs("log")),
        "start": Action("[NAME [options]]", "start a job now, or queue it behind the run holding what it needs; no NAME: "
                        "the jobs and their options (--chat ID, --loaded, --full, --from...)", _jobs("start")),
        "cancel": Action("N", "take a job out of the queue", _jobs("cancel")),
        "schedules": Action("", "the schedules: what runs every so often while serve runs", _jobs("schedules")),
        "schedule": Action("NAME --every MINUTES [options]", "run a job every so often (while serve runs)",
                           _jobs("schedule")),
        "unschedule": Action("N", "remove a schedule", _jobs("unschedule")),
        "enable": Action("N", "turn a schedule on", _jobs("enable")),
        "disable": Action("N", "turn a schedule off", _jobs("disable")),
    }),
    "doctor": ("what is missing in the archive, and what makes it", {
        "check": Action("", "count what is missing, by kind and by chat; changes nothing", _data("doctor")),
        "fix": Action("[--telegram]", "make the quick things at once and queue the offline steps; --telegram also "
                      "queues syncs and link captures of the chats concerned", _data("doctor", "--fix")),
        "mend": Action("", "one background run now: the quick things, then (the secret store open) the chats with "
                       "files or history missing, links, the offline steps, a quick sync of chats not checked for a "
                       "while; serve starts it by itself when idle (Settings, In the background)", _mend),
    }),
    "models": ("the models (Whisper, embeddings, vision), downloaded on demand; an engine's Test", {
        "list": Action("", "each model: here or missing, and what needs it", _data("models")),
        "download": Action("NAME", "fetch one (resumes; checked by SHA-256)", _data("models", "download")),
        "check": Action("", "hash every present file", _data("models", "check")),
    }),
    "media": ("where files are kept: inside the database or as files", {
        "stats": Action("", "how much is inside SQLite and how much in files", _data("media", "stats")),
        "rebalance": Action("", "apply the current settings to everything not placed by hand",
                            _data("media", "rebalance")),
        "move-out": Action("SHA... | --ext .pdf [--min-size BYTES]", "move items into files by hand (recorded; "
                           "never undone by rebalance)", _data("media", "move-out")),
        "move-in": Action("SHA... | --ext .pdf [--min-size BYTES]", "move items into the database by hand",
                          _data("media", "move-in")),
    }),
}
TOP: dict[str, Action] = {
    "serve": Action("[--port N] [--no-browser] [--no-tray]", "the viewer, with the scheduler and the tray icon: "
                    "scheduled and queued jobs run while it runs", _serve(False)),
    "view": Action("[--port N] [--no-browser]", "only the viewer: the archive in your browser, nothing runs",
                   _serve(True)),
    "mcp": Action("", "the MCP server for AI assistants on stdin/stdout (started by the assistant; only the chats "
                  "shared with AI)", _mcp),
    "version": Action("", "this build and the data formats it writes", _version),
    "upgrade": Action("[--check]", "bring the data to this build's formats (every command does it first, after a "
                      "backup); --check says what would be done", _upgrade),
    "agent": Action("--parent PID", "the key agent, started by serve", _agent, hidden=True),
}
def answering() -> dict[tuple[str, str], object]:
    from kept.cli import answers
    return answers.commands()


def actions(group: str) -> dict[str, Action | None]:
    """A group's actions: its own (cli/telegram.py, steps.py...) and those that answer (answers.py) as None."""
    found: dict[str, Action | None] = dict(GROUPS[group][1])
    found.update({action: None for g, action in answering() if g == group and action})
    return found


def answer_only(group: str) -> bool:
    """A group whose every action answers: its stdout is for a program (an agent, a script)."""
    return group in GROUPS and not GROUPS[group][1] or (group, "") in answering()


def top_help() -> str:
    lines = ["usage: kept GROUP ACTION [options]   (kept GROUP help, kept GROUP ACTION help)", ""]
    width = max(len(g) for g in GROUPS)
    for group, (summary, _) in GROUPS.items():
        lines.append(f"  {group:<{width}}  {summary}: {', '.join(actions(group))}")
    lines.append("")
    for name, action in TOP.items():
        if not action.hidden:
            lines.append(f"  {name:<{width}}  {action.summary}")
    for (group, action), spec in answering().items():
        if not action:
            lines.append(f"  {group:<{width}}  {spec.summary}")
    lines += ["", "The commands that answer (chats, messages, files, tags, settings, links, health, models test) take "
              "--output text|json|table|off (or KEPT_OUTPUT), --cli-input-json and --generate-cli-skeleton; lists "
              "take --max-items and --starting-token.",
              "--test anywhere: Telegram's test servers instead of your account. Log: logs/kept.log."]
    return "\n".join(lines)


def group_help(group: str) -> str:
    from kept.cli import answers
    lines = [f"kept {group}: {GROUPS[group][0]}", ""]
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
    first, rest = words[0], words[1:]
    if (first, "") in answering():  # a command of its own that answers (health)
        return answers.run(first, "", rest)
    if first in TOP:
        if _asks_help(rest):
            print(f"kept {first} {TOP[first].usage}".rstrip() + f"\n\n{TOP[first].summary}")
            return 0
        return TOP[first].run(rest)
    if first not in GROUPS:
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
    if found[action] is None:
        return answers.run(first, action, rest)
    if _asks_help(rest):
        print(f"kept {first} {action} {found[action].usage}".rstrip() + f"\n\n{found[action].summary}")
        return 0
    if "--output" in rest:
        print(f"kept {first} {action}: --output is for the commands that answer (kept help)", file=sys.stderr)
        return 2
    return found[action].run(rest)


def quiet(words: list[str]) -> bool:
    """Commands whose stdout is an answer for a program (an assistant, a script): the log stays off the console."""
    if not words or any(w in ("help", "--help", "-h") for w in words) or (len(words) == 1 and words[0] in GROUPS):
        return True  # help (a group alone shows its help): only the help
    return words[0] == "mcp" or answer_only(words[0])
