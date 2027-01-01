"""The shapes a module's manifest uses beside the registry (lean core item 16, D155): a command's `Action`, a job's
`Job` and its `Param`s, and the helpers that read a command's words (`option`, `options`, `int_option`). A module
depends on the registry and these alone; the command line (cli/tree.py), the jobs (runs/jobs.py) and the viewer
use the same ones."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Action:
    """One action of a command group: `kept GROUP ACTION [usage]`."""

    usage: str  # the options, after "kept GROUP ACTION"
    summary: str
    run: Callable[[list[str]], int]  # given the words after the action
    hidden: bool = False  # started by kept itself (agent)


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    kind: str  # chats, date, flag, int, choice, path (an existing .zip file), folder, text (a word)
    help: str = ""
    options: tuple[tuple[str, str], ...] = ()  # a choice's (value, label), the value given as a word


@dataclass(frozen=True)
class Job:
    name: str
    title: str
    help: str
    command: tuple[str, ...]  # the command line's words before the parameters
    params: tuple[Param, ...] = ()
    holds: tuple[str, ...] = ()  # exclusive resources: one run at a time per resource (a source's session)
    chats_required: bool = False  # sync and links need chats, or "all archived chats"
    extra: dict[str, str] = field(default_factory=dict)  # flag parameter -> its command-line option (or action)
    fallback: tuple[str, ...] = ()  # the action when no parameter names one ("doctor" -> "doctor check")
    yields: bool = False  # a background job: asked to stop when another needs what it holds (D106)
    power: str = "low"  # "low", "high", or "low+high": a high part after a low one (D132)
    first: bool = False  # what the user asked for on a page (download on demand): queued ahead of the others

    def argv(self, values: dict[str, Any]) -> list[str]:
        """The command line for these parameter values (checked: unknown or malformed values are refused)."""
        words = list(self.command)
        for param in self.params:
            value = values.get(param.name)
            if value in (None, "", False, []):
                continue
            if param.kind == "chats":
                if value == "loaded":
                    words.append("--loaded")
                    continue
                for chat in value if isinstance(value, list) else [value]:
                    if not str(chat).lstrip("-").isdigit():
                        raise ValueError(f"{param.label}: {chat!r} is not a chat id")
                    words += ["--chat", str(int(chat))]
            elif param.kind == "date":
                from kept.core import dates

                if not dates.valid(str(value)):
                    raise ValueError(f"{param.label}: {value!r} is not a date (YYYY-MM-DD)")
                words += [f"--{param.name}", str(value)]
            elif param.kind == "int":
                words += [f"--{param.name}", str(int(value))]
            elif param.kind == "flag":
                words.append(self.extra.get(param.name, f"--{param.name}"))
            elif param.kind == "path":
                if not Path(str(value)).is_file() or Path(str(value)).suffix.lower() != ".zip":
                    raise ValueError(f"{param.label}: {value!r} is not a .zip file")
                words.append(str(Path(str(value))))
            elif param.kind == "folder":
                if not Path(str(value)).is_dir():
                    raise ValueError(f"{param.label}: {value!r} is not a folder")
                words.append(str(Path(str(value))))
            elif param.kind == "text":  # one short word: no spaces, never read as an option
                text = str(value).strip()
                if not text or len(text) > 32 or text.startswith("-") or any(c.isspace() for c in text):
                    raise ValueError(f"{param.label}: {value!r} is not one short word")
                words += [f"--{param.name}", text]
            elif param.kind == "files":  # a message's files: "chat:message:unique id", each its own --file
                for one in value if isinstance(value, list) else str(value).split(","):
                    if not FILE_WORD.fullmatch(str(one).strip()):
                        raise ValueError(f"{param.label}: {one!r} is not chat:message:file")
                    words += ["--file", str(one).strip()]
            elif param.kind == "choice":
                if str(value) not in {v for v, _ in param.options}:
                    raise ValueError(f"{param.label}: {value!r} is not one of {', '.join(v for v, _ in param.options)}")
                words.append(str(value))
        if self.chats_required and "--loaded" not in words and "--chat" not in words:
            raise ValueError("choose chats, or all archived chats")
        at = len(self.command)
        if self.fallback and (len(words) == at or words[at].startswith("--")):
            words[at:at] = list(self.fallback)
        return words


CHATS = Param("chats", "Chats", "chats", "the chats to work on; empty: all")
FILE_WORD = re.compile(r"-?\d+:\d+:[A-Za-z0-9_-]{1,128}")  # a file of a message: chat:message:Telegram's unique id


# ---- reading a command's words


def option(argv: list[str], name: str) -> str | None:
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1]
    return None


def options(argv: list[str], name: str) -> list[str]:
    """Every value of a repeatable option: --chat a --chat b -> ["a", "b"]."""
    return [argv[i + 1] for i, arg in enumerate(argv) if arg == name and i + 1 < len(argv)]


def int_option(argv: list[str], name: str) -> int | None:
    value = option(argv, name)
    if value is None:
        return None
    if not value.isdigit():
        raise ValueError(f"{name} needs a whole number, got {value!r}")
    return int(value)
