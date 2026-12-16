"""The archive's reading commands (D092, Q104, Q105): `kept chats list`, `kept messages search|get|list`, `kept files
list|get`, `kept tags list|add|remove`. They read every archived chat (Q105: the sharing switches are the assistants',
MCP's), with the assistants' own tools (assistants/mcp.py), so a message reads the same to both.

Shaped as the AWS CLI's commands are: every option also from `--cli-input-json` (a JSON object, or file://PATH) and
listed by `--generate-cli-skeleton`; `--output text|json|table|off` (or KEPT_OUTPUT); lists page with `--max-items` and
`--starting-token` (the answer's next_token); the answer on stdout, a refusal on stderr; exit 0 done, 1 refused or not
found, 2 a wrong command line."""

import base64
import json
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

OUTPUTS = ("text", "json", "table", "off")
WIDTH = 100


@dataclass(frozen=True)
class Opt:
    name: str                 # in the JSON input; --name-with-dashes on the command line
    kind: str                 # int, text, date, flag
    help: str
    required: bool = False    # required values may also come in order, without their names
    default: Any = None


@dataclass(frozen=True)
class Reading:
    summary: str
    opts: tuple[Opt, ...]
    fn: Callable[[Any, dict[str, Any]], dict[str, Any]]
    text: Callable[[dict[str, Any]], str]
    rows: str = ""            # the answer's list that --output table draws
    pages: bool = False       # --max-items, --starting-token


class Usage(Exception):
    """A wrong command line (exit 2)."""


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

def _reader(db):
    from kept.assistants import mcp
    from kept.core import settings
    rules = replace(settings.load().mcp, max_results=1000)
    reader = mcp.Reader(db, rules)
    titles = {r[0]: r[1] for r in db.execute("SELECT chat_id, title FROM chats")}
    reader.shared = {c: titles.get(c) or str(c) for (c,) in db.execute("SELECT DISTINCT chat_id FROM messages")}
    return reader


def _chat(r, value: Any) -> int:
    from kept.assistants import mcp
    try:
        return r.check(value)
    except mcp.ToolError:
        raise mcp.ToolError(f"chat {value} is not in the archive (kept chats list)") from None


# ---------------------------------------------------------------- the commands

def chats_list(r, a: dict[str, Any]) -> dict[str, Any]:
    from kept.assistants import mcp
    sizes = {c: s or 0 for c, s in r.db.execute(
        "SELECT f.chat_id, sum(m.size) FROM message_files f JOIN media m USING (sha256) WHERE f.status = 'stored' "
        "GROUP BY f.chat_id")}
    kinds = {c: k for c, k in r.db.execute("SELECT chat_id, kind FROM chats")}
    shared = mcp.shared_chats(r.db)
    rows = [{"chat_id": c, "title": r.shared[c], "kind": kinds.get(c, ""), "messages": n,
             "from": mcp._when(first)[:10], "to": mcp._when(last)[:10], "bytes": sizes.get(c, 0),
             "shared_with_ai": c in shared}
            for c, n, first, last in r.db.execute("SELECT chat_id, count(*), min(date), max(date) FROM messages "
                                                  "GROUP BY chat_id ORDER BY max(date) DESC")]
    start = _untoken(a.get("starting_token")).get("offset", 0)
    size = a.get("max_items") or len(rows) or 1
    answer: dict[str, Any] = {"chats": rows[start:start + size]}
    if start + size < len(rows):
        answer["next_token"] = _token(offset=start + size)
    return answer


def messages_search(r, a: dict[str, Any]) -> dict[str, Any]:
    from kept.assistants import mcp
    start = _untoken(a.get("starting_token")).get("offset", 0)
    limit = a.get("max_items") or 20
    args = {"query": a["query"], "limit": limit, "offset": start}
    if a.get("chat") is not None:
        args["chat_id"] = _chat(r, a["chat"])
    answer = mcp.tool_search(r, args)
    answer.pop("note", None)
    if len(answer["results"]) == limit:
        answer["next_token"] = _token(offset=start + limit)
    return answer


def messages_get(r, a: dict[str, Any]) -> dict[str, Any]:
    from kept.assistants import mcp
    chat = _chat(r, a["chat"])
    found = mcp.tool_get_message(r, {"chat_id": chat, "message_id": a["message"]})
    if not a.get("around"):
        return {"message": found}
    near = mcp.tool_context(r, {"chat_id": chat, "message_id": a["message"], "before": a["around"],
                                "after": a["around"]})
    return {"message": found, "around": [m for m in near["messages"] if m["message_id"] != a["message"]],
            "block": near["block"]}


def messages_list(r, a: dict[str, Any]) -> dict[str, Any]:
    from kept.assistants import mcp
    args = {"chat_id": _chat(r, a["chat"]), "limit": a.get("max_items") or 50}
    for key in ("from", "to"):
        if a.get(key):
            args[key] = a[key]
    if before := _untoken(a.get("starting_token")).get("before"):
        args["before_message_id"] = before
    answer = mcp.tool_timeline(r, args)
    if nxt := answer.pop("next", None):
        answer["next_token"] = _token(before=nxt["before_message_id"])
    return answer


def files_list(r, a: dict[str, Any]) -> dict[str, Any]:
    chat = _chat(r, a["chat"])
    found = r.files(chat, a["message"])
    return {"chat_id": chat, "message_id": a["message"],
            "files": [{"index": i, "role": f[0], "mime": f[1], "bytes": f[2] or 0, "status": f[3], "sha256": f[4]}
                      for i, f in enumerate(found)]}


def files_get(r, a: dict[str, Any]) -> dict[str, Any]:
    from kept.assistants import mcp
    from kept.store import media
    chat = _chat(r, a["chat"])
    found = r.files(chat, a["message"])
    index = a.get("index") or 0
    if not 0 <= index < len(found):
        raise mcp.ToolError(f"this message has {len(found)} file(s) (kept files list {chat} {a['message']})")
    role, mime, size, status, sha = found[index]
    if status != "stored" or not sha:
        raise mcp.ToolError(f"file {index} ({role}) is {status}, not stored")
    row = r.db.execute("SELECT storage, data, extension FROM media WHERE sha256 = ?", (sha,)).fetchone()
    if row is None:
        raise mcp.ToolError("the file is missing from the media store")
    target = Path(a["save"])
    if target.is_dir():
        target = target / f"{chat}-{a['message']}-{index}{row[2] or ''}"
    if row[0] == "inline":
        target.write_bytes(bytes(row[1]))
    else:
        source = media.external_path(sha, row[2])
        if not source.exists():
            raise mcp.ToolError(f"the file is missing from disk ({source.name}): kept doctor check counts these")
        shutil.copyfile(source, target)
    return {"saved": str(target), "mime": mime, "bytes": target.stat().st_size, "role": role}


def tags_list(r, a: dict[str, Any]) -> dict[str, Any]:
    from kept.assistants import mcp
    return mcp.tool_list_tags(r, {"chat_id": _chat(r, a["chat"])})


def _tagging(add: bool):
    def change(r, a: dict[str, Any]) -> dict[str, Any]:
        from kept.assistants import mcp
        from kept.store import tags
        chat = _chat(r, a["chat"])
        try:
            tag = mcp._change(lambda db: tags.set_custom(db, chat, a["message"], a["tag"], add, how="command line"))
        except ValueError as e:
            raise mcp.ToolError(str(e)) from None
        return {"tag": tag, "added" if add else "removed": True, "chat_id": chat, "message_id": a["message"]}
    return change


# ---------------------------------------------------------------- text

def _chats_text(answer: dict[str, Any]) -> str:
    from kept.core import units
    lines = [f"{c['chat_id']:>16}  {c['messages']:>7,} messages  {units.size(c['bytes']):>9}  {c['from']} – {c['to']}"
             f"  {c['title']}{'  (shared with AI)' if c['shared_with_ai'] else ''}" for c in answer["chats"]]
    return "\n".join(lines) or "no archived chats"


def block(m: dict[str, Any]) -> str:
    """One message: a head line (number, date, who, chat), then its text and what Kept knows about it."""
    who = m.get("sender", "")
    head = (f"#{m['number']} · {m['date']}" + (f" · {who}" if who else "")
            + f" · {m['chat']} ({m['chat_id']} {m['message_id']})")
    lines = ["─" * min(WIDTH, len(head)), head]
    if m.get("forwarded_from"):
        lines.append(f"forwarded from {m['forwarded_from']}")
    if m.get("match"):
        lines.append(f"match: {m['match']}" + (f" (by {m['matched_by']})" if m.get("matched_by") else ""))
    if m.get("text"):
        lines.append(m["text"])
    elif m.get("kind") and m["kind"] != "Text":
        lines.append(f"({m['kind']})")
    preview = m.get("link_preview")
    if preview:
        lines.append("link: " + " · ".join(v for v in (preview.get("site"), preview.get("title")) if v)
                     + (f" <{preview['url']}>" if preview.get("url") else ""))
        if preview.get("description"):
            lines.append("  " + preview["description"].replace("\n", "\n  "))
    for read in m.get("text_in_media") or []:
        lines.append(f"text in the {read['in']}: " + read["text"].replace("\n", " / "))
    for heard in m.get("transcripts") or []:
        lines.append(f"said ({heard.get('language') or heard.get('by') or '?'}): {heard['text']}")
    if m.get("tags"):
        lines.append("tags: " + ", ".join(m["tags"]))
    if m.get("files"):
        lines.append("files: " + "; ".join(f"{f['index']}: {f['role']} {f['mime']} {f['status']}" for f in m["files"]))
    for v in m.get("earlier_versions") or []:
        lines.append(f"version {v['version']} ({v['captured'][:16]}): {v['text']}")
    if m.get("viewer_url"):
        lines.append(m["viewer_url"])
    return "\n".join(lines)


def _messages_text(answer: dict[str, Any]) -> str:
    if "message" in answer:  # get, with the messages around it in order
        found = sorted([*answer.get("around", []), answer["message"]], key=lambda m: m["message_id"])
        return "\n\n".join(block(m) if m is not answer["message"] else block(m).replace("─", "━") for m in found)
    lines = [f"({key}: {answer[key]})" for key in ("problems", "meaning") if answer.get(key)]
    lines += [block(m) for m in answer.get("results", answer.get("messages", []))] or ["no messages"]
    return "\n\n".join(lines)


def _files_text(answer: dict[str, Any]) -> str:
    from kept.core import units
    if "saved" in answer:
        return f"saved {answer['saved']} ({answer['mime']}, {units.size(answer['bytes'])})"
    return "\n".join(f"{f['index']:>3}  {f['status']:<8} {units.size(f['bytes']):>9}  {f['mime']:<22} {f['role']}"
                     for f in answer["files"]) or "no files"


def _tags_text(answer: dict[str, Any]) -> str:
    if "tag" in answer:
        return f"{'added' if answer.get('added') else 'removed'}: {answer['tag']}"
    return "\n".join(f"{t['count']:>7,}  {t['label']}  ({t['section']}; {t['key']})" for t in answer["tags"]) or "no tags"


# ---------------------------------------------------------------- the commands' declarations

CHAT = Opt("chat", "int", "the chat's id (kept chats list)", required=True)
MESSAGE = Opt("message", "int", "the message's id (as get, list and search show it)", required=True)
COMMANDS: dict[tuple[str, str], Reading] = {
    ("chats", "list"): Reading("the archived chats: messages, dates, size, whether shared with AI", (),
                               chats_list, _chats_text, rows="chats", pages=True),
    ("messages", "search"): Reading(
        "search every archived chat by words and by meaning; filters: #hashtag, tag:name, has:video|photo|voice|"
        "link|preview|iv, site:twitter|youtube, is:edited|deleted|forwarded|direct, from:\"name\", in:\"chat\", "
        "after:/before:YYYY-MM-DD; - in front excludes",
        (Opt("query", "text", "words and filters", required=True), Opt("chat", "int", "only this chat")),
        messages_search, _messages_text, rows="results", pages=True),
    ("messages", "get"): Reading(
        "one message in full: text, link preview, text in its pictures, transcripts, tags, versions, files",
        (CHAT, MESSAGE, Opt("around", "int", "also this many messages before and after it")),
        messages_get, _messages_text),
    ("messages", "list"): Reading(
        "a chat's messages, newest first", (CHAT, Opt("from", "date", "the first day, YYYY-MM-DD"),
                                            Opt("to", "date", "the last day, YYYY-MM-DD, included")),
        messages_list, _messages_text, rows="messages", pages=True),
    ("files", "list"): Reading("a message's files: pictures, videos, documents", (CHAT, MESSAGE),
                               files_list, _files_text, rows="files"),
    ("files", "get"): Reading(
        "save one of a message's files", (CHAT, MESSAGE, Opt("index", "int", "which file (kept files list), 0 first"),
                                          Opt("save", "text", "the file to write, or a folder", required=True)),
        files_get, _files_text),
    ("tags", "list"): Reading("a chat's tags with their counts", (CHAT,), tags_list, _tags_text, rows="tags"),
    ("tags", "add"): Reading("put one of your own tags on a message",
                             (CHAT, MESSAGE, Opt("tag", "text", "the tag's name", required=True)),
                             _tagging(True), _tags_text),
    ("tags", "remove"): Reading("take one of your own tags off a message",
                                (CHAT, MESSAGE, Opt("tag", "text", "the tag's name", required=True)),
                                _tagging(False), _tags_text),
}
PAGING = (Opt("max_items", "int", "at most this many in the answer; its next_token continues"),
          Opt("starting_token", "text", "go on from an earlier answer's next_token"))


def options_of(spec: Reading) -> tuple[Opt, ...]:
    return spec.opts + (PAGING if spec.pages else ())


def usage(group: str, action: str) -> str:
    spec = COMMANDS[(group, action)]
    parts = [f"kept {group} {action}"] + [o.name.upper() for o in spec.opts if o.required]
    parts += [f"[--{o.name.replace('_', '-')}{'' if o.kind == 'flag' else ' ' + o.kind.upper()}]"
              for o in options_of(spec) if not o.required]
    return " ".join(parts) + " [--output text|json|table|off]"


def help_text(group: str, action: str) -> str:
    spec = COMMANDS[(group, action)]
    lines = [usage(group, action), "", spec.summary, ""]
    lines += [f"  --{o.name.replace('_', '-'):<16} {o.help}" + (" (required; may come in order)" if o.required else "")
              for o in options_of(spec)]
    lines += ["  --output FORMAT    text (default, or KEPT_OUTPUT), json, table, off (only the exit code)",
              "  --cli-input-json JSON|file://PATH   the options as one JSON object (--generate-cli-skeleton prints one)"]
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
            text = Path(text[len("file://"):]).read_text(encoding="utf-8")
        except OSError as e:
            raise Usage(f"--cli-input-json: {e}") from None
    try:
        given = json.loads(text)
    except ValueError:
        raise Usage("--cli-input-json is not JSON") from None
    if not isinstance(given, dict):
        raise Usage("--cli-input-json must be a JSON object")
    return given


def parse(spec: Reading, rest: list[str]) -> tuple[dict[str, Any], str, bool]:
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
    line = lambda values: "  ".join(v[:w].ljust(w) for v, w in zip(values, widths)).rstrip()
    return "\n".join([line(keys), line(["-" * w for w in widths]), *(line(c) for c in cells)])


def _cell(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return " ".join(str("" if value is None else value).split())


def run(group: str, action: str, rest: list[str]) -> int:
    from kept.assistants import mcp
    from kept.store import archive, tags
    spec = COMMANDS[(group, action)]
    if any(w in ("help", "--help", "-h") for w in rest[:1]):
        print(help_text(group, action))
        return 0
    try:
        values, output, skeleton = parse(spec, rest)
    except Usage as e:
        print(f"kept {group} {action}: {e}\n{usage(group, action)}", file=sys.stderr)
        return 2
    if skeleton:
        print(json.dumps({o.name: o.default if o.default is not None else ("" if o.kind in ("text", "date") else
                                                                           0 if o.kind == "int" else False)
                          for o in options_of(spec)}, indent=1))
        return 0
    db = archive.connect_readonly()
    tags.install(db)
    try:
        answer = spec.fn(_reader(db), values)
    except mcp.ToolError as e:
        print(str(e), file=sys.stderr)
        return 1
    except Usage as e:
        print(f"kept {group} {action}: {e}", file=sys.stderr)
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
