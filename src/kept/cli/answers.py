"""The commands that answer (D092): their options, read the same way from the command line and from
`--cli-input-json`, listed by `--generate-cli-skeleton`; their answer printed as `--output text|json|table|off` (or
KEPT_OUTPUT); lists paged with `--max-items` and `--starting-token`; help; exit 0 done, 1 refused or not found, 2 a
wrong command line. Shaped like the AWS CLI's (60-research/20-INSPIRATION). The commands themselves: reading.py (the
archive), manage.py (settings, links, models, jobs, chats' settings...)."""

import base64
import json
import os
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # loaded when a command runs, as before
    from kept.cli import archive_view

OUTPUTS = ("text", "json", "table", "off")
WIDTH = 100

type Handler = Callable[[archive_view.Reader, dict[str, Any]], dict[str, Any]]  # a command: the archive, its options


@dataclass(frozen=True)
class Opt:
    name: str  # in the JSON input; --name-with-dashes on the command line
    kind: str  # int, text, date, flag
    help: str
    required: bool = False  # required values may also come in order, without their names
    default: Any = None


@dataclass(frozen=True)
class Command:
    summary: str
    opts: tuple[Opt, ...]
    fn: Handler
    text: Callable[[dict[str, Any]], str]
    rows: str = ""  # the answer's list that --output table draws
    pages: bool = False  # --max-items, --starting-token
    writes: bool = False  # changes the archive: a writable connection, committed after
    tells: str = ""  # an event posted once committed (D262), with the command's chat and its name as `what`


class Usage(Exception):
    """A wrong command line (exit 2)."""


class Refused(Exception):
    """A command that cannot be done as asked (exit 1): the reason in words."""


# ---------------------------------------------------------------- paging tokens


def _token(**state: int) -> str:
    return base64.urlsafe_b64encode(json.dumps(state).encode()).decode().rstrip("=")


def _untoken(token: str | None) -> dict[str, int]:
    if not token:
        return {}
    try:
        return json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    except ValueError:
        raise Usage(f"--starting-token {token!r} is not a token this command gave") from None


# ---------------------------------------------------------------- the reader: every archived chat


def _reader(db: sqlite3.Connection) -> "archive_view.Reader":
    from kept.cli import archive_view

    return archive_view.Reader(db)


def _chat(r: "archive_view.Reader", value: Any) -> int:
    return r.check(value)


COMMANDS: dict[tuple[str, str], Command] = {}  # (group, action) -> the command; action "" for one of its own


def commands() -> dict[tuple[str, str], Command]:
    """Every answering command (the modules that declare them, loaded once)."""
    from kept.cli import manage, reading  # noqa: F401 (they fill COMMANDS)

    return COMMANDS


def _name(group: str, action: str) -> str:
    return f"kept {group} {action}".rstrip()


PAGING = (
    Opt("max_items", "int", "at most this many in the answer; its next_token continues"),
    Opt("starting_token", "text", "go on from an earlier answer's next_token"),
)


def options_of(spec: Command) -> tuple[Opt, ...]:
    return spec.opts + (PAGING if spec.pages else ())


def usage(group: str, action: str) -> str:
    spec = commands()[(group, action)]
    parts = [_name(group, action)] + [o.name.upper() for o in spec.opts if o.required]
    parts += [
        f"[--{o.name.replace('_', '-')}{'' if o.kind == 'flag' else ' ' + o.kind.upper()}]"
        for o in options_of(spec)
        if not o.required
    ]
    return " ".join(parts) + " [--output text|json|table|off]"


def help_text(group: str, action: str) -> str:
    spec = commands()[(group, action)]
    lines = [usage(group, action), "", spec.summary, ""]
    lines += [
        f"  --{o.name.replace('_', '-'):<16} {o.help}" + (" (required; may come in order)" if o.required else "")
        for o in options_of(spec)
    ]
    lines += [
        "  --output FORMAT    text (default, or KEPT_OUTPUT), json, table, off (only the exit code)",
        "  --cli-input-json JSON|file://PATH   the options as one JSON object (--generate-cli-skeleton prints one)",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- the command line


def _value(opt: Opt, text: str) -> Any:
    if opt.kind == "int":
        try:
            return int(text)
        except ValueError:
            raise Usage(f"--{opt.name.replace('_', '-')}: {text!r} is not a number") from None
    if opt.kind == "date":
        from kept.core import dates

        if not dates.valid(text):
            raise Usage(f"--{opt.name}: {text!r} is not a date (YYYY-MM-DD)")
    return text


def _input_json(text: str) -> dict[str, Any]:
    if text.startswith("file://"):
        try:
            text = Path(text[len("file://") :]).read_text(encoding="utf-8")
        except OSError as e:
            raise Usage(f"--cli-input-json: {e}") from None
    try:
        given = json.loads(text)
    except ValueError:
        raise Usage("--cli-input-json is not JSON") from None
    if not isinstance(given, dict):
        raise Usage("--cli-input-json must be a JSON object")
    return given


def parse(spec: Command, rest: list[str]) -> tuple[dict[str, Any], str, bool]:
    """(the option values, the output format, whether a skeleton was asked for)."""
    known = {o.name: o for o in options_of(spec)}
    values: dict[str, Any] = {}
    named: dict[str, Any] = {}
    output = os.environ.get("KEPT_OUTPUT", "text") or "text"
    skeleton = False
    positional: list[str] = []
    i = 0
    while i < len(rest):
        word = rest[i]
        if word == "--generate-cli-skeleton":
            skeleton = True
        elif word.startswith("--"):
            name = word[2:].replace("-", "_")
            if name not in known and name not in ("output", "cli_input_json"):
                raise Usage(f"no option {word}")
            if known.get(name) is not None and known[name].kind == "flag":
                named[name] = True
            else:
                if i + 1 >= len(rest):
                    raise Usage(f"{word} needs a value")
                i += 1
                if name == "output":
                    output = rest[i]
                elif name == "cli_input_json":
                    values.update(_input_json(rest[i]))
                else:
                    named[name] = _value(known[name], rest[i])
        else:
            positional.append(word)
        i += 1
    unknown = set(values) - set(known)
    if unknown:
        raise Usage(f"--cli-input-json: no option {', '.join(sorted(unknown))}")
    values.update(named)  # the command line over the JSON input
    for word in positional:
        opt = next((o for o in options_of(spec) if o.required and o.name not in values), None)
        if opt is None:
            raise Usage(f"{word!r}: no value expected there")
        values[opt.name] = _value(opt, word)
    if output not in OUTPUTS:
        raise Usage(f"--output {output!r}: one of {', '.join(OUTPUTS)}")
    missing = [o.name for o in options_of(spec) if o.required and o.name not in values]
    if missing and not skeleton:
        raise Usage(f"{', '.join(missing)} missing")
    for opt in options_of(spec):  # JSON input checked as the command line is
        if opt.name in values and opt.kind == "int" and not isinstance(values[opt.name], int):
            values[opt.name] = _value(opt, str(values[opt.name]))
    return values, output, skeleton


def table(rows: list[dict[str, Any]]) -> str:
    """Rows as aligned columns, by the first row's keys."""
    if not rows:
        return "(none)"
    keys = list(rows[0])
    cells = [[_cell(row.get(k)) for k in keys] for row in rows]
    widths = [min(60, max(len(k), *(len(c[i]) for c in cells))) for i, k in enumerate(keys)]

    def line(values: list[str]) -> str:
        return "  ".join(v[:w].ljust(w) for v, w in zip(values, widths, strict=True)).rstrip()

    return "\n".join([line(keys), line(["-" * w for w in widths]), *(line(c) for c in cells)])


def _cell(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return " ".join(str("" if value is None else value).split())


def run(group: str, action: str, rest: list[str]) -> int:
    from kept.cli import archive_view
    from kept.store import archive, tags

    spec = commands()[(group, action)]
    if any(w in ("help", "--help", "-h") for w in rest[:1]):
        print(help_text(group, action))
        return 0
    try:
        values, output, skeleton = parse(spec, rest)
    except Usage as e:
        print(f"kept {group} {action}: {e}\n{usage(group, action)}", file=sys.stderr)
        return 2
    if skeleton:
        print(
            json.dumps(
                {
                    o.name: o.default
                    if o.default is not None
                    else ("" if o.kind in ("text", "date") else 0 if o.kind == "int" else False)
                    for o in options_of(spec)
                },
                indent=1,
            )
        )
        return 0
    db = archive.connect() if spec.writes else archive.connect_readonly()
    if spec.writes:
        db.execute("PRAGMA busy_timeout = 10000")  # a sync may be writing
    tags.install(db)
    try:
        answer = spec.fn(_reader(db), values)
        if spec.writes:
            db.commit()
        if spec.tells:  # every open page follows (D262)
            from kept.core import events

            events.post(spec.tells, chat=values.get("chat"), what=_name(group, action))
    except (archive_view.ReadError, Refused) as e:
        print(str(e), file=sys.stderr)
        return 1
    except Usage as e:
        print(f"{_name(group, action)}: {e}", file=sys.stderr)
        return 2
    finally:
        db.close()
    if output == "json":
        print(json.dumps(answer, ensure_ascii=False, indent=1))
    elif output == "table" and spec.rows:
        print(table(answer.get(spec.rows) or []))
    elif output != "off":
        print(spec.text(answer))
    if output in ("text", "table") and answer.get("next_token"):
        print(f"(more: --starting-token {answer['next_token']})")
    return 0
