"""`kept tool`: the AI assistants' tools (assistants/mcp.py) on the command line (D091, Q102), for agents and scripts
that run commands rather than speak MCP. The same tools, the same answers and the same limits: only when the archive
is shared with assistants (the settings page), only the chats shared one by one, changes and pictures only when
allowed. Readable text by default; --json prints exactly what an assistant receives.

    kept tool                               the tools, what each does, and its options
    kept tool search "words" [--chat-id N] [--limit N] [--json]
    kept tool get_message CHAT MESSAGE      (required values may come in order, without their names)
    kept tool timeline CHAT --from 2026-12-01 --to 2026-12-15
    kept tool get_picture CHAT MESSAGE --index 0 --save picture.jpg
    kept tool NAME --args '{"chat_id": 1}'  (every value as one JSON object)
"""

import base64
import json
import sys
from pathlib import Path
from typing import Any

WIDTH = 100


def tool(argv: list[str]) -> int:
    from kept.assistants import mcp
    from kept.core import settings
    rules = settings.load().mcp
    if not argv or argv[0] in ("-h", "--help", "help", "list"):
        return _list(mcp, rules)
    name, rest = argv[0], argv[1:]
    spec = mcp.TOOLS.get(name)
    if spec is None:
        print(f"No tool {name!r}. The tools: {', '.join(mcp.TOOLS)} (kept tool lists them with their options).")
        return 2
    try:
        args, as_json, save = _args(spec, rest)
    except ValueError as e:
        print(f"{name}: {e}. Its options: {_usage(name, spec)}")
        return 2
    result = mcp.call(name, args, rules)
    if result.get("isError"):
        print(result["content"][0]["text"], file=sys.stderr)
        return 1
    if spec.get("picture"):
        return _picture(result["content"], save)
    answer = result.get("structuredContent")
    if as_json:
        print(json.dumps(answer, ensure_ascii=False, indent=1))
    else:
        print(render(name, answer))
    return 0


# ---------------------------------------------------------------- the arguments

def _usage(name: str, spec: dict[str, Any]) -> str:
    required = spec.get("required", [])
    parts = [name, *(k.upper() for k in required)]
    parts += [f"[--{k.replace('_', '-')} {_kind(v)}]" for k, v in spec["schema"].items() if k not in required]
    return " ".join(parts) + " [--json]"


def _kind(schema: dict[str, Any]) -> str:
    kind = schema.get("type")
    return {"integer": "N", "boolean": "true|false", "array": "N,N,..."}.get(kind, "TEXT")


def _value(schema: dict[str, Any], text: str) -> Any:
    kind = schema.get("type")
    if kind == "integer":
        try:
            return int(text)
        except ValueError:
            raise ValueError(f"{text!r} is not a number") from None
    if kind == "boolean":
        if text.lower() not in ("true", "false", "yes", "no", "1", "0"):
            raise ValueError(f"{text!r}: true or false")
        return text.lower() in ("true", "yes", "1")
    if kind == "array":
        return [_value(schema.get("items") or {}, part.strip()) for part in text.split(",") if part.strip()]
    if schema.get("enum") and text not in schema["enum"]:
        raise ValueError(f"{text!r}: one of {', '.join(schema['enum'])}")
    return text


def _args(spec: dict[str, Any], rest: list[str]) -> tuple[dict[str, Any], bool, str]:
    """The tool's arguments from the command line: --name value (dashes or underscores), the required ones also in
    order without names, or all at once as --args JSON; and --json, --save FILE."""
    schema, required = spec["schema"], list(spec.get("required", []))
    args: dict[str, Any] = {}
    as_json, save, positional = False, "", []
    i = 0
    while i < len(rest):
        word = rest[i]
        if word == "--json":
            as_json = True
        elif word in ("--save", "--args") or (word.startswith("--") and word[2:].replace("-", "_") in schema):
            if i + 1 >= len(rest):
                raise ValueError(f"{word} needs a value")
            value = rest[i + 1]
            i += 1
            if word == "--save":
                save = value
            elif word == "--args":
                try:
                    given = json.loads(value)
                except ValueError:
                    raise ValueError("--args is not JSON") from None
                if not isinstance(given, dict):
                    raise ValueError("--args must be a JSON object")
                args.update(given)
            else:
                key = word[2:].replace("-", "_")
                args[key] = _value(schema[key], value)
        elif word.startswith("--"):
            raise ValueError(f"no option {word}")
        else:
            positional.append(word)
        i += 1
    for value in positional:
        key = next((k for k in required if k not in args), None)
        if key is None:
            raise ValueError(f"{value!r}: no value expected there")
        args[key] = _value(schema[key], value)
    missing = [k for k in required if k not in args]
    if missing:
        raise ValueError(f"{', '.join(missing)} missing")
    return args, as_json, save


def _list(mcp, rules) -> int:
    state = ("on" if rules.enabled else "off: turn on AI assistants (MCP) on the settings page") + \
        ("; changes allowed" if rules.changes else "") + ("; pictures allowed" if rules.pictures else "")
    print(f"The assistants' tools on the command line (sharing with assistants: {state}).\n"
          "Only the chats shared one by one (the chat's header). --json prints what an assistant receives.\n")
    for name, spec in mcp.TOOLS.items():
        off = (spec["write"] and not rules.changes) or (spec.get("picture") and not rules.pictures)
        print(f"  {_usage(name, spec)}" + ("  (not allowed now)" if off else ""))
        print(f"      {spec['description']}")
    return 0


def _picture(content: list[dict[str, Any]], save: str) -> int:
    picture = next((c for c in content if c.get("type") == "image"), None)
    if picture is None:
        print("no picture in the answer", file=sys.stderr)
        return 1
    data = base64.b64decode(picture["data"])
    if not save:
        print(f"a picture, {picture['mimeType']}, {len(data):,} bytes: --save FILE writes it")
        return 0
    Path(save).write_bytes(data)
    print(f"saved {save} ({picture['mimeType']}, {len(data):,} bytes)")
    return 0


# ---------------------------------------------------------------- readable answers

def render(name: str, answer: Any) -> str:
    """An answer as text: messages as blocks, chats and tags as lists; anything else as JSON."""
    if not isinstance(answer, dict):
        return json.dumps(answer, ensure_ascii=False, indent=1)
    lines: list[str] = []
    if name == "list_chats":
        for c in answer.get("chats", []):
            lines.append(f"{c['chat_id']:>16}  {c['messages']:>7,} messages  {c['from']} – {c['to']}  {c['title']}")
        lines += [answer["note"]] if answer.get("note") else []
        return "\n".join(lines) or "no chats"
    if name == "list_tags":
        return "\n".join(f"{t['count']:>7,}  {t['label']}  ({t['section']}; {t['key']})" for t in answer.get("tags", []))
    messages = answer.get("results") if "results" in answer else answer.get("messages")
    if messages is None and "message_id" in answer:
        messages = [answer]
    if messages is None:
        return json.dumps(answer, ensure_ascii=False, indent=1)
    for key in ("problems", "meaning"):
        if answer.get(key):
            lines.append(f"({key}: {answer[key]})")
    lines += [block(m) for m in messages] or ["no messages"]
    if answer.get("next"):
        lines.append(f"(more: --before-message-id {answer['next']['before_message_id']})")
    if answer.get("note"):
        lines.append(f"({answer['note']})")
    return "\n\n".join(lines)


def block(m: dict[str, Any]) -> str:
    """One message: a head line (number, date, who, chat), then its text and what Kept knows about it."""
    who = m.get("sender", "")
    head = f"#{m['number']} · {m['date']}" + (f" · {who}" if who else "") + f" · {m['chat']} ({m['chat_id']}/" \
        f"{m['message_id']})"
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
