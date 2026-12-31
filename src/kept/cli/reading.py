"""The archive's reading commands (D092, Q104, Q105): `kept chats list`, `kept messages search|get|list`, `kept files
list|get`, `kept tags list|add|remove`. They read every archived chat through archive_view.py (once the MCP server's
tools, D114). Options, output and paging: answers.py."""

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kept.cli.answers import COMMANDS, PAGING, WIDTH, Handler, Opt, Refused, Usage, _chat, _reader, _token, _untoken  # noqa: F401  # noqa: F401
from kept.cli.answers import Command as Reading

if TYPE_CHECKING:  # loaded when a command runs, as before
    from kept.cli import archive_view

# ---------------------------------------------------------------- the commands


def chats_list(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.cli import archive_view
    from kept.store import archive

    kinds = {c: k for c, k in r.db.execute("SELECT chat_id, kind FROM chats")}
    rows = [
        {
            "chat_id": c["chat_id"],
            "title": r.chats[c["chat_id"]],
            "kind": kinds.get(c["chat_id"], ""),
            "messages": c["messages"],
            "from": archive_view.when(c["first"])[:10],
            "to": archive_view.when(c["last"])[:10],
            "images": c["images"],
            "videos": c["videos"],
            "files": c["files"],
            "bytes": c["bytes"],
        }
        for c in archive.archived_chats(r.db)
    ]  # the home page's numbers (D095)
    start = _untoken(a.get("starting_token")).get("offset", 0)
    size = a.get("max_items") or len(rows) or 1
    answer: dict[str, Any] = {"chats": rows[start : start + size]}
    if start + size < len(rows):
        answer["next_token"] = _token(offset=start + size)
    return answer


def messages_search(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.cli import archive_view

    start = _untoken(a.get("starting_token")).get("offset", 0)
    limit = a.get("max_items") or 20
    args = {"query": a["query"], "limit": limit, "offset": start, "sort": a.get("sort") or "relevance"}
    if a.get("chat") is not None:
        args["chat_id"] = _chat(r, a["chat"])
    answer = archive_view.search(r, args)
    answer.pop("note", None)
    if len(answer["results"]) == limit:
        answer["next_token"] = _token(offset=start + limit)
    return answer


def messages_get(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.cli import archive_view

    chat = _chat(r, a["chat"])
    found = archive_view.get_message(r, {"chat_id": chat, "message_id": a["message"]})
    if not a.get("around"):
        return {"message": found}
    near = archive_view.context(
        r, {"chat_id": chat, "message_id": a["message"], "before": a["around"], "after": a["around"]}
    )
    return {
        "message": found,
        "around": [m for m in near["messages"] if m["message_id"] != a["message"]],
        "block": near["block"],
    }


def messages_list(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.cli import archive_view

    args = {"chat_id": _chat(r, a["chat"]), "limit": a.get("max_items") or 50}
    for key in ("from", "to"):
        if a.get(key):
            args[key] = a[key]
    if before := _untoken(a.get("starting_token")).get("before"):
        args["before_message_id"] = before
    answer = archive_view.timeline(r, args)
    if nxt := answer.pop("next", None):
        answer["next_token"] = _token(before=nxt["before_message_id"])
    return answer


def messages_timeline(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Every archived chat's messages by date, newest first (the Timeline, /all), paged by (date, chat, message): the
    date a message stands at, its place (a forward at its original's time, D165, Q177)."""
    from kept.core import dates

    sql, args = "SELECT place, chat_id, message_id FROM messages WHERE 1 = 1", []
    if a.get("from"):
        sql += " AND place >= ?"
        args.append(dates.day_start(a["from"]))
    if a.get("to"):
        sql += " AND place < ?"
        end = dates.day_start(a["to"])
        if end is None:  # only an empty date has no start, and this one is set
            raise Usage("--to: a date, YYYY-MM-DD")
        args.append(end + 86400)
    after = _untoken(a.get("starting_token"))
    if after:
        sql += " AND (place, chat_id, message_id) < (?, ?, ?)"
        args += [after["date"], after["chat"], after["message"]]
    limit = a.get("max_items") or 50
    rows = r.db.execute(sql + " ORDER BY place DESC, chat_id DESC, message_id DESC LIMIT ?", (*args, limit)).fetchall()
    answer: dict[str, Any] = {"messages": [m for m in (r.message(c, i) for _, c, i in rows) if m]}
    if len(rows) == limit:
        date, chat, message = rows[-1]
        answer["next_token"] = _token(date=date, chat=chat, message=message)
    return answer


def files_list(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    chat = _chat(r, a["chat"])
    found = r.files(chat, a["message"])
    return {
        "chat_id": chat,
        "message_id": a["message"],
        "files": [
            {"index": i, "role": f[0], "mime": f[1], "bytes": f[2] or 0, "status": f[3], "sha256": f[4]}
            for i, f in enumerate(found)
        ],
    }


def files_get(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.cli import archive_view
    from kept.store import media

    chat = _chat(r, a["chat"])
    found = r.files(chat, a["message"])
    index = a.get("index") or 0
    if not 0 <= index < len(found):
        raise archive_view.ReadError(f"this message has {len(found)} file(s) (kept files list {chat} {a['message']})")
    role, mime, size, status, sha = found[index]
    if status != "stored" or not sha:
        raise archive_view.ReadError(f"file {index} ({role}) is {status}, not stored")
    row = r.db.execute("SELECT storage, data, extension FROM media WHERE sha256 = ?", (sha,)).fetchone()
    if row is None:
        raise archive_view.ReadError("the file is missing from the media store")
    target = Path(a["save"])
    if target.is_dir():
        target = target / f"{chat}-{a['message']}-{index}{row[2] or ''}"
    if row[0] == "inline":
        target.write_bytes(bytes(row[1]))
    else:
        source = media.file_path(sha, row[2], media.place_of(r.db, sha))
        if not source.exists():
            raise archive_view.ReadError(
                f"the file is missing from disk ({source.name}): kept doctor check counts these"
            )
        shutil.copyfile(source, target)
    return {"saved": str(target), "mime": mime, "bytes": target.stat().st_size, "role": role}


def tags_list(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.cli import archive_view

    return archive_view.list_tags(r, {"chat_id": _chat(r, a["chat"])})


def _tagging(add: bool) -> Handler:
    def change(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
        from kept.cli import archive_view
        from kept.store import tags

        chat = _chat(r, a["chat"])
        try:
            tag = archive_view.change(
                lambda db: tags.set_custom(db, chat, a["message"], a["tag"], add, how="command line")
            )
        except ValueError as e:
            raise archive_view.ReadError(str(e)) from None
        return {"tag": tag, "added" if add else "removed": True, "chat_id": chat, "message_id": a["message"]}

    return change


# ---------------------------------------------------------------- text


def _chats_text(answer: dict[str, Any]) -> str:
    from kept.core import units

    lines = [
        f"{c['chat_id']:>16}  {c['messages']:>7,} messages  {units.size(c['bytes']):>9}  {c['from']} – {c['to']}"
        f"  {c['title']}"
        for c in answer["chats"]
    ]
    return "\n".join(lines) or "no archived chats"


def block(m: dict[str, Any]) -> str:
    """One message: a head line (number, date, who, chat), then its text and what kept knows about it."""
    who = m.get("sender", "")
    head = (
        f"#{m['number']} · {m['date']}"
        + (f" · {who}" if who else "")
        + f" · {m['chat']} ({m['chat_id']} {m['message_id']})"
    )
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
        lines.append(
            "link: "
            + " · ".join(v for v in (preview.get("site"), preview.get("title")) if v)
            + (f" <{preview['url']}>" if preview.get("url") else "")
        )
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
    return (
        "\n".join(
            f"{f['index']:>3}  {f['status']:<8} {units.size(f['bytes']):>9}  {f['mime']:<22} {f['role']}"
            for f in answer["files"]
        )
        or "no files"
    )


def _tags_text(answer: dict[str, Any]) -> str:
    if "tag" in answer:
        return f"{'added' if answer.get('added') else 'removed'}: {answer['tag']}"
    return (
        "\n".join(f"{t['count']:>7,}  {t['label']}  ({t['section']}; {t['key']})" for t in answer["tags"]) or "no tags"
    )


# ---------------------------------------------------------------- the commands' declarations

CHAT = Opt("chat", "int", "the chat's id (kept chats list)", required=True)
MESSAGE = Opt("message", "int", "the message's id (as get, list and search show it)", required=True)
COMMANDS.update(
    {
        ("chats", "list"): Reading(
            "the archived chats: messages, dates, size, whether shared with AI",
            (),
            chats_list,
            _chats_text,
            rows="chats",
            pages=True,
        ),
        ("messages", "search"): Reading(
            "search every archived chat by words and by meaning; filters: #hashtag, tag:name, has:video|photo|voice|"
            'link|preview|iv, site:twitter|youtube, is:edited|deleted|forwarded|direct|imported|translated|mine|editable, from:"name", in:"chat", '
            "source:telegram|x, "
            "after:/before:YYYY-MM-DD or 1M, 7d/d, now-2h (Grafana's relative times); - in front excludes",
            (
                Opt("query", "text", "words and filters", required=True),
                Opt("chat", "int", "only this chat"),
                Opt("sort", "text", "relevance (the best match first, the default), newest or oldest"),
            ),
            messages_search,
            _messages_text,
            rows="results",
            pages=True,
        ),
        ("messages", "get"): Reading(
            "one message in full: text, link preview, text in its pictures, transcripts, tags, versions, files",
            (CHAT, MESSAGE, Opt("around", "int", "also this many messages before and after it")),
            messages_get,
            _messages_text,
        ),
        ("messages", "list"): Reading(
            "a chat's messages, newest first",
            (
                CHAT,
                Opt("from", "date", "the first day, YYYY-MM-DD"),
                Opt("to", "date", "the last day, YYYY-MM-DD, included"),
            ),
            messages_list,
            _messages_text,
            rows="messages",
            pages=True,
        ),
        ("messages", "timeline"): Reading(
            "every archived chat's messages by date, newest first (the Timeline)",
            (Opt("from", "date", "the first day, YYYY-MM-DD"), Opt("to", "date", "the last day, YYYY-MM-DD, included")),
            messages_timeline,
            _messages_text,
            rows="messages",
            pages=True,
        ),
        ("files", "list"): Reading(
            "a message's files: pictures, videos, documents", (CHAT, MESSAGE), files_list, _files_text, rows="files"
        ),
        ("files", "get"): Reading(
            "save one of a message's files",
            (
                CHAT,
                MESSAGE,
                Opt("index", "int", "which file (kept files list), 0 first"),
                Opt("save", "text", "the file to write, or a folder", required=True),
            ),
            files_get,
            _files_text,
        ),
        ("tags", "list"): Reading("a chat's tags with their counts", (CHAT,), tags_list, _tags_text, rows="tags"),
        ("tags", "add"): Reading(
            "put one of your own tags on a message",
            (CHAT, MESSAGE, Opt("tag", "text", "the tag's name", required=True)),
            _tagging(True),
            _tags_text,
        ),
        ("tags", "remove"): Reading(
            "take one of your own tags off a message",
            (CHAT, MESSAGE, Opt("tag", "text", "the tag's name", required=True)),
            _tagging(False),
            _tags_text,
        ),
    }
)
