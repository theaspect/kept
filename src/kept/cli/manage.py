"""The commands that do what the pages do (D093: everything the UI does, the command line does too). Settings as the
settings page keeps them (the same checks, the same layers: `kept settings list|get|set|reset`); this PC's health;
a model's or an engine's Test (`kept models test`); a message's links, what a link becomes, the known mirrors and a
mirror's Test (`kept links ...`). Options, output and paging: answers.py."""

import json
import sqlite3
from typing import TYPE_CHECKING, Any

from kept.cli.answers import COMMANDS, Command, Handler, Opt, Refused, _chat

if TYPE_CHECKING:  # loaded when a command runs, as before
    from kept.cli import archive_view

# ---------------------------------------------------------------- settings


def _setting(name: str) -> dict[str, Any]:
    from kept.core import catalog

    spec = catalog.SETTINGS.get(name)
    if spec is None:
        raise Refused(f"no setting {name!r} (kept settings list)")
    return spec


def _row(db: sqlite3.Connection, name: str) -> dict[str, Any]:
    from kept.core import catalog

    spec, state = _setting(name), catalog.state(db, name)
    return {
        "name": name,
        "value": state["value"],
        "default": state["default"],
        "from": state["source"],
        "applies": catalog.APPLIES[spec["applies"]],
        "label": spec["label"],
    }


def settings_list(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.core import catalog

    section = a.get("section") or ""
    if section and section not in catalog.SECTIONS:
        raise Refused(f"no section {section!r}: {', '.join(catalog.SECTIONS)}")
    return {"settings": [_row(r.db, n) for n in catalog.SETTINGS if not section or n.startswith(section + ".")]}


def settings_get(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    spec = _setting(a["name"])
    found = {**_row(r.db, a["name"]), "help": spec.get("help", ""), "kind": spec["kind"]}
    for key in ("choices", "options", "min", "max", "unit"):
        if key in spec:
            found[key] = list(spec[key]) if key in ("choices", "options") else spec[key]
    return {"setting": found}


def _parse_value(spec: dict[str, Any], text: str) -> Any:
    """A value typed on the command line: JSON when it reads as JSON (numbers, true, lists, objects), a list from
    words split by commas for a list or an order, else the text itself."""
    try:
        return json.loads(text)
    except ValueError:
        pass
    if spec["kind"] in ("list", "order"):
        return [part.strip() for part in text.split(",") if part.strip()]
    return text


def _change(reset: bool) -> Handler:
    def change(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
        from kept.core import catalog

        spec = _setting(a["name"])
        value = None if reset else _parse_value(spec, a["value"])
        try:
            catalog.change(r.db, a["name"], value, reset=reset, how="command line")
        except catalog.Invalid as e:
            raise Refused(f"{a['name']}: {e}") from None
        from kept.store import places

        places.refresh(r.db)  # the forwards' rules (D165): every message placed again when they changed
        return {"setting": _row(r.db, a["name"])}

    return change


def _settings_text(answer: dict[str, Any]) -> str:
    rows = answer.get("settings") or [answer["setting"]]
    lines = []
    for s in rows:
        mark = (
            ""
            if s["from"] == "default"
            else f"  (from the {'settings page' if s['from'] == 'page' else 'file'};"
            f" default {json.dumps(s['default'], ensure_ascii=False)})"
        )
        lines.append(f"{s['name']} = {json.dumps(s['value'], ensure_ascii=False)}{mark}")
        if "help" in s:
            lines += [f"  {s['label']}: {s['help']}", f"  {s['applies']}"]
            if s.get("choices"):
                lines.append("  one of: " + ", ".join(str(c[0] if isinstance(c, list) else c) for c in s["choices"]))
            if s.get("options"):
                lines.append("  options: " + ", ".join(str(o[0] if isinstance(o, list) else o) for o in s["options"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- health, and a model's Test


def health(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.core import catalog

    return {
        "checks": [
            {
                "what": h["what"],
                "state": h["state"],
                "detail": h.get("detail", ""),
                **({"commands": h["commands"]} if h.get("commands") else {}),
            }
            for h in catalog.health()
        ]
    }


def _health_text(answer: dict[str, Any]) -> str:
    mark = {"ok": "✓", "warn": "⚠", "off": "·"}
    lines = []
    for c in answer["checks"]:
        lines.append(f"{mark.get(c['state'], '?')} {c['what']}: {c['detail']}")
        lines += [f"    {command}" for command in c.get("commands", [])]
    return "\n".join(lines)


def models_test(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.steps import modules

    found = next((m for m in modules.all_engines() if m.key == a["name"]), None)
    if found is None:
        engines = sorted({m.key for m in modules.all_engines()})
        raise Refused(f"no Test for {a['name']!r}: one of {', '.join(engines)} (kept health checks the rest)")
    return {
        "name": found.key,
        "title": found.title,
        "for": found.point,
        **modules.check(found.point, found.key, live=True),
    }


def _test_text(answer: dict[str, Any]) -> str:
    mark = {"ok": "✓", "warn": "⚠", "off": "·"}.get(answer.get("state"), "?")
    lines = [f"{mark} {answer.get('title', answer.get('name', ''))}: {answer.get('detail', '')}"]
    lines += [f"    {command}" for command in answer.get("commands", [])]
    for sample in answer.get("samples") or []:
        what = sample.get("what") or (sample.get("text") or "(no text)").replace("\n", " / ")
        lines.append(f"  - {sample.get('seconds', '')} s  {sample.get('url') or sample.get('mirror', '')}: {what}")
        if sample.get("description"):
            lines.append(f"      shows: {sample['description']}")
        if sample.get("caption"):
            lines.append(f"      caption: {sample['caption'][:200]}")
    return "\n".join(lines)


# ---------------------------------------------------------------- links


def links_list(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.core import settings, urls
    from kept.store import items

    chat = _chat(r, a["chat"])
    row = r.db.execute(
        "SELECT raw FROM latest_versions WHERE chat_id = ? AND message_id = ?", (chat, a["message"])
    ).fetchone()
    if row is None:
        raise Refused(f"no message {a['message']} in chat {chat}")
    rules = settings.load().links.mirrors
    found = []
    for url in dict.fromkeys(items.links_of(json.loads(row[0]))):
        clean = urls.clean_url(url)
        asked = [
            {"kind": k, "url": u, "status": s, "detail": d, "at": t}
            for k, u, s, d, t in r.db.execute(
                "SELECT kind, url, status, detail, captured_at FROM link_captures WHERE chat_id = ? AND message_id = ? AND "
                "source_url IN (?, ?) ORDER BY id",
                (chat, a["message"], url, clean),
            )
        ]
        found.append(
            {
                "url": url,
                "clean": clean,
                "mirrors": [{"rule": rule.name, "url": mirror} for rule, mirror in urls.mirrors_of(clean, rules)],
                "captured": asked,
            }
        )
    return {"chat_id": chat, "message_id": a["message"], "links": found}


def links_expand(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.core import catalog, urls

    clean = urls.clean_url(a["url"])
    return {"url": a["url"], "clean": clean, "mirrors": catalog.mirror_test(a["url"])}


def links_mirrors(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.core import catalog, settings

    rules = settings.load().links.mirrors
    in_use = {rule.mirror for rule in rules}
    known = [{**k, "in_use": k["mirror"] in in_use} for k in catalog.known_mirrors()]
    own = [
        {
            "name": rule.name,
            "mirror": rule.mirror,
            "match": rule.match,
            "site": "",
            "gives": "your own rule",
            "works": None,
            "checked": "",
            "in_use": True,
        }
        for rule in rules
        if rule.mirror not in {k["mirror"] for k in known}
    ]
    return {"mirrors": known + own}


def links_test(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.core import registry

    found = registry.service("mirror-check")(r.db, a["mirror"], a.get("url") or "")
    if found["state"] == "warn" and not found.get("samples"):
        raise Refused(found["detail"])
    return {"name": a["mirror"], "title": a["mirror"], **found}


def _links_text(answer: dict[str, Any]) -> str:
    if "links" in answer:
        lines = []
        for link in answer["links"] or []:
            lines.append(link["url"] + (f"\n  clean: {link['clean']}" if link["clean"] != link["url"] else ""))
            lines += [f"  mirror {m['rule']}: {m['url']}" for m in link["mirrors"]]
            lines += [
                f"  {c['kind']}: {c['status']}{' (' + c['detail'] + ')' if c['detail'] else ''} · {c['at'][:16]}"
                for c in link["captured"]
            ] or ["  not asked about yet"]
        return "\n".join(lines) or "no links in this message"
    if "mirrors" in answer and "clean" in answer:
        return "\n".join(
            [f"clean: {answer['clean']}"] + [f"{m['rule']}: {m['mirror']}" for m in answer["mirrors"]]
            or ["no mirror rule matches it"]
        )
    verdict = {True: "works", False: "gives nothing", None: "not tried yet"}
    return "\n".join(
        f"{'✓' if m['in_use'] else ' '} {m['name']:<14} {verdict[m['works']]:<14} "
        f"{(m['site'] + ' · ') if m['site'] else ''}{m['gives']}\n                 {m['mirror']}"
        for m in answer["mirrors"]
    )


# ---------------------------------------------------------------- the archive's status (the /status page)


def status(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """What /status.json answers (the Status page draws it, D095): the totals and each chat's numbers."""
    from kept.store import archive, status
    from kept.store.reader import Reader

    store = Reader(archive.path())
    try:
        data = status.status_data(store)
    finally:
        store.close()
    data["totals"]["line"] = status.status_line(data["totals"])
    return data


def _status_text(answer: dict[str, Any]) -> str:
    from kept.core import units

    t = answer["totals"]
    lines = [t["line"] + ("  · syncing now" if t["syncing"] else ""), ""]
    for c in answer["chats"]:
        extra = [
            f"{units.count(c['pending'])} pending" if c["pending"] else "",
            f"{units.count(c['failed'])} failed" if c["failed"] else "",
            f"{units.count(c['captures_error'])} links to retry" if c["captures_error"] else "",
        ]
        lines.append(
            f"{c['chat_id']:>16}  {units.count(c['messages'], 'message'):>16}  "
            f"{units.size(c['stored_mb'] * 1e6):>9}  {c['title']}"
            + (f"  ({', '.join(x for x in extra if x)})" if any(extra) else "")
            + ("  · syncing" if c["syncing"] else "")
        )
    return "\n".join(lines)


def errors_list(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """What the Errors page shows (D095): failed downloads and link captures, recovered ones with --all, the log."""
    from kept.store import archive, status
    from kept.store.reader import Reader

    store = Reader(archive.path())
    try:
        return status.errors_data(store, bool(a.get("all")))
    finally:
        store.close()


def errors_retry(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Downloads skipped after 3 tries, to be tried again (the Errors page's Try again): pending, their tries from
    zero; the next sync of their chats fetches them (an X import's: the next run of its steps)."""
    from kept.store import captures

    done, chats = captures.retry_skipped(r.db, chat=_known(r, a["chat"]) if a.get("chat") else None)
    r.db.commit()
    return {"retried": done, "chats": chats}


def _retry_text(answer: dict[str, Any]) -> str:
    from kept.core import units

    if not answer["retried"]:
        return "No skipped downloads to try again."
    chats = " ".join(f"--chat {c}" for c in answer["chats"])
    return (
        f"{units.count(answer['retried'], 'skipped download')} to try again: the next sync of "
        f"{units.count(len(answer['chats']), 'chat')} fetches them (now: kept jobs start sync {chats})."
    )


def _errors_text(answer: dict[str, Any]) -> str:
    from kept.core import units

    def where(m: dict[str, Any]) -> str:
        return f"{m['chat']} #{m['number']} ({m['chat_id']} {m['message_id']})"

    lines = [f"Failed downloads ({len(answer['failed'])}), tried again by the next syncs (3 days, then skipped):"]
    lines += [f"  {f['at']}  {where(f)}  {f['file']} {units.size(f['bytes'])}: {f['error']}" for f in answer["failed"]]
    lines += ["", f"Skipped after 3 tries ({len(answer['skipped'])}), tried again by kept errors retry:"]
    lines += [f"  {f['at']}  {where(f)}  {f['file']} {units.size(f['bytes'])}: {f['error']}" for f in answer["skipped"]]
    lines += ["", f"Link capture errors ({len(answer['captures'])}):"]
    lines += [f"  {c['at']}  {where(c)}  {c['kind']} {c['url']}: {c['error']}" for c in answer["captures"]]
    if answer["all"]:
        lines += ["", f"Recovered ({answer['recovered_count']}):"]
        lines += [
            f"  {r['recovered']}  {where(r)}  {r['what']} (failed {r['failed']}: {r['was']})"
            for r in answer["recovered"]
        ]
    elif answer["recovered_count"]:
        lines += ["", f"({answer['recovered_count']} recovered errors hidden: --all shows them)"]
    lines += ["", f"Recent warnings and errors in the log ({len(answer['log'])}):"]
    lines += [f"  {entry['when']} {entry['level']} {entry['text']}" for entry in answer["log"]]
    return "\n".join(lines)


# ---------------------------------------------------------------- a chat's own settings, and sharing it with AI


def _archived(r: "archive_view.Reader", chat: int) -> int:
    if r.db.execute("SELECT 1 FROM chats WHERE chat_id = ?", (chat,)).fetchone() is None:
        raise Refused(f"no chat {chat} in the archive (kept chats list)")
    return chat


def chats_settings(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Each archived chat's own settings (or one chat's), as Settings → Chats shows them (D080)."""
    from kept.store import chat_settings

    found = chat_settings.catalog_json(r.db, _archived(r, a["chat"]) if a.get("chat") is not None else None)
    return {"declared": found["declared"], "chats": found["chats"]}


def _chat_value(spec: dict[str, Any], text: str) -> Any:
    """A chat setting's value as typed: on/off for a switch, a number, or one of the choices."""
    low = text.strip().lower()
    if spec["kind"] == "bool":
        if low in ("on", "true", "yes", "1"):
            return True
        if low in ("off", "false", "no", "0"):
            return False
        raise Refused("on or off")
    if spec["kind"] == "int":
        if not low.isdigit():
            raise Refused("a whole number")
        return int(low)
    return low


def chats_set(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Change one of a chat's own settings, as its ⚙ in the chat's header does."""
    from kept.store import chat_settings

    chat = _archived(r, a["chat"])
    every = chat_settings.declared()
    spec = every.get(a["name"])
    if spec is None:
        raise Refused(f"no chat setting {a['name']!r}: {', '.join(every)}")
    try:
        chat_settings.change(r.db, chat, a["name"], _chat_value(spec, a["value"]), how="command line")
    except chat_settings.Invalid as e:
        raise Refused(f"{a['name']}: {e}") from None
    return chats_settings(r, {"chat": chat})


# ---------------------------------------------------------------- the background work's level (D132)


def background(level: str | None) -> Handler:
    def run(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
        """The level in force, or set (as the menu and the tray do: off also stops a background run going now)."""
        from kept.core import power

        if level is not None:
            from kept.runs import mend

            mend.switch(r.db, level, how="command line")
        now = power.level()
        return {
            "level": now,
            "levels": [
                {"level": name, "label": label, "on": name == now, "what": power.TIPS[name]}
                for name, label in power.LEVELS.items()
            ],
        }

    return run


def _background_text(answer: dict[str, Any]) -> str:
    return "\n".join(
        f"{'●' if row['on'] else '○'} {row['level']:<5} {row['label']}: {row['what']}" for row in answer["levels"]
    )


# ---------------------------------------------------------------- the main page's two lists (D130, D147, D151)


def chats_home(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """The main page's lists in the user's order: the ★ chats, then Hidden chats (archived, without ★)."""
    from kept.store import chat_settings

    starred, hidden = chat_settings.home_lists(r.db)
    archived = set(chat_settings.archived_order(r.db))
    titles = dict(r.db.execute("SELECT chat_id, title FROM chats").fetchall())
    return {
        "chats": [
            {
                "list": name,
                "place": place,
                "chat_id": chat,
                "title": titles.get(chat) or str(chat),
                "archived": chat in archived,
            }
            for name, chats in (("★", starred), ("hidden", hidden))
            for place, chat in enumerate(chats, 1)
        ]
    }


def _known(r: "archive_view.Reader", chat: int) -> int:
    if r.db.execute("SELECT 1 FROM chats WHERE chat_id = ?", (chat,)).fetchone() is None:
        raise Refused(f"no chat {chat} known (kept telegram chats lists them; kept chats home: the main page's)")
    return chat


def chats_star(on: bool) -> Handler:
    def run(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
        """★ on: at the bottom of the ★ list (a chat not archived yet too: its Archive button on the main page);
        off: at the top of Hidden chats, or off the main page for a chat not archived yet (D151)."""
        from kept.store import chat_settings

        chat_settings.star(r.db, _known(r, a["chat"]), on, how="command line")
        return chats_home(r, a)

    return run


def chats_remove(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Remove a chat from kept (Q217): hidden from the main page, the Timeline and search, no more work for it; its
    queued jobs cancelled and its runs stopped. Nothing is deleted: `kept chats keep` brings it back."""
    from kept.runs import jobs

    done = jobs.remove_chat(r.db, _known(r, a["chat"]), how="command line")
    return {**chats_home(r, a), "removed": a["chat"], **done}


def chats_delete(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Delete a removed chat's data (Q319, D266): the archive copied first, its files no other chat holds to the
    Recycle Bin; with --plan, only what it would delete. Refused for a chat still in kept."""
    from kept.store import erase

    chat = _known(r, a["chat"])
    if a.get("plan"):
        return erase.plan(r.db, chat)
    try:
        return erase.erase(r.db, chat)
    except ValueError as e:
        raise Refused(str(e)) from None


def _delete_text(answer: dict[str, Any]) -> str:
    from kept.store import erase

    if "rows" not in answer:
        return f"Deleting chat {answer['chat']}'s data would delete {erase.said(answer)}" + (
            "" if answer["removed"] else " (remove it from kept first: kept chats remove)"
        )
    left = answer["left"]
    return f"Chat {answer['chat']}'s data deleted: {erase.said(answer)}" + (
        f"; {len(left)} files left on disk: " + ", ".join(left[:5]) if left else ""
    )


def chats_keep(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Bring a chat removed from kept back (as Keep, without starting a sync)."""
    from kept.runs import jobs

    jobs.keep_chat(r.db, _known(r, a["chat"]), how="command line")
    r.db.commit()
    return chats_home(r, a)


def chats_move(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """A chat to a place in its list, or into the other one (as dragging it on the main page, D147): the ★ list or
    Hidden chats; a chat not archived yet moved into Hidden chats leaves the main page (D151)."""
    from kept.store import chat_settings

    chat = a["chat"]
    if a.get("hidden") and a.get("starred"):
        raise Refused("--hidden or --starred, not both")
    starred, hidden = chat_settings.home_lists(r.db)
    if chat not in starred and chat not in hidden:
        raise Refused(f"chat {chat} is not on the main page: ★ it first (kept chats star {chat})")
    into_hidden = bool(a.get("hidden")) or (not a.get("starred") and chat in hidden)
    if into_hidden and chat not in set(chat_settings.archived_order(r.db)):
        chat_settings.star(r.db, chat, False, how="command line")
        return {**chats_home(r, a), "note": f"chat {chat} left the main page: it was not archived yet"}
    order = [c for c in (hidden if into_hidden else starred) if c != chat]
    place = a.get("to") or 1
    if place < 1:
        raise Refused("--to counts from 1, the top of the list")
    order.insert(min(place, len(order) + 1) - 1, chat)
    if into_hidden != (chat in hidden):  # across: the star first, then its place (one transaction, as the page)
        chat_settings.change(r.db, chat, "favourite", not into_hidden, how="command line")
    chat_settings.reorder(r.db, order, how="command line")
    return chats_home(r, a)


def _home_text(answer: dict[str, Any]) -> str:
    lines = [answer["note"]] if answer.get("note") else []
    shown = ""
    for c in answer["chats"]:
        if c["list"] != shown:
            shown = c["list"]
            lines.append("★ chats" if shown == "★" else "Hidden chats")
        lines.append(
            f"  {c['place']:>3}. {c['chat_id']}  {c['title']}{'' if c['archived'] else '  (not archived yet)'}"
        )
    return "\n".join(lines) or "nothing on the main page"


def _chat_settings_text(answer: dict[str, Any]) -> str:
    labels = {d["name"]: d for d in answer["declared"]}
    lines = []
    for c in answer["chats"]:
        lines.append(f"{c['chat_id']}  {c['title']}  ({c['messages']:,} messages)")
        for name, value in c["values"].items():
            shown = ("on" if value else "off") if labels[name]["kind"] == "bool" else value
            unit = f" {labels[name].get('unit')}" if labels[name].get("unit") else ""
            mark = "" if value == labels[name]["default"] else "  (changed)"
            lines.append(f"    {name:<14} {shown}{unit}{mark}   {labels[name]['label']}")
    return "\n".join(lines) or "no archived chats"


# ---------------------------------------------------------------- blocks: messages kept together on the page


def _ids(text: str) -> list[int]:
    found = [part.strip() for part in str(text).split(",") if part.strip()]
    if not found or not all(part.isdigit() for part in found):
        raise Refused(f"{text!r}: message ids, split by commas (as kept messages list shows them)")
    return [int(part) for part in found]


def _block_change(action: str, **extra: Any) -> Handler:
    def change(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
        """Join messages into a block, take them out, break a group or a set of copies apart, put it back, fold or
        hide a message, or undo the last change: what the chat page's drag, scissors and buttons do (D009); recorded
        as made from the command line."""
        from kept.cli import archive_view
        from kept.store import blocks

        chat = _archived(r, a["chat"])
        wanted = "rejoin-group" if action == "rejoin" and a.get("group") else action
        request = {
            "action": wanted,
            "chat_id": chat,
            "messages": _ids(a["messages"]) if action != "undo" else [],
            **extra,
        }
        if action == "join":
            request.update(target=a["to"], place=a.get("place") or "after")
        try:
            done = archive_view.change(lambda db: blocks.apply(db, request, how="command line"))
        except ValueError as e:
            raise Refused(str(e)) from None
        return {"chat_id": chat, **done}

    return change


def _block_text(answer: dict[str, Any]) -> str:
    return f"chat {answer['chat_id']}: {answer.get('message') or ('changed' if answer.get('changed') else 'nothing changed')}"


# ---------------------------------------------------------------- the data folder, and the setup guide


def data_show(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Where the data is, each part's size, a move waiting for the next start (Settings → Data and models)."""
    from kept.store import datafolder

    found = datafolder.summary()
    return {"folder": found["folder"], "move_to": found["pending"] or "", "parts": found["parts"],
            "caches": found["caches"]}  # fmt: skip


def data_empty(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Empty a cache (kept data show lists them): made again as it is needed."""
    from kept.store import datafolder

    try:
        datafolder.empty(a["cache"])
    except ValueError as e:
        raise Refused(str(e)) from None
    except OSError as e:
        raise Refused(str(e)) from None
    return data_show(r, a)


def data_move(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Note a move of the data to another folder: it happens when kept starts next (the archive is open now)."""
    from pathlib import Path as _Path

    from kept.store import datafolder

    try:
        datafolder.request_move(_Path(a["to"]))
    except datafolder.MoveError as e:
        raise Refused(f"cannot move there: {e}") from None
    return data_show(r, a)


def data_cancel_move(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept.store import datafolder

    datafolder.cancel_move()
    return data_show(r, a)


def _data_text(answer: dict[str, Any]) -> str:
    from kept.core import units

    lines = [f"the data: {answer['folder']}"]
    lines += [f"  {p['name']:<13} {units.size(p['bytes']):>10}  {p['about']}" for p in answer["parts"]]
    if answer.get("caches"):
        lines.append("caches (kept data empty CACHE):")
        lines += [
            f"  {c['key']:<15} {units.size(c['bytes']):>10}  {c['title']}: {c['about']}" for c in answer["caches"]
        ]
    if answer["move_to"]:
        lines.append(f"moving to {answer['move_to']} when kept starts next (kept data cancel-move to stay)")
    return "\n".join(lines)


def setup_show(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """The setup guide's state: the lock, Telegram, what kept does with photos and videos, whether it is finished."""
    from kept import guide

    found = guide.state_json(r.db)
    return {
        key: found[key]
        for key in ("folder", "lock", "telegram", "level", "levels", "models_ready", "offers", "messages", "done")
    }


def setup_level(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Choose what kept does with photos and videos (light, recommended, best), as the guide does: the settings
    change, and the models it needs are named (kept models download NAME fetches each)."""
    from kept import guide

    try:
        missing = guide.choose_level(r.db, a["level"])
    except ValueError:
        raise Refused(f"no level {a['level']!r}: {', '.join(guide.LEVEL_NAMES)}") from None
    return {"level": a["level"], "download": missing}


def setup_offer(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """Turn on (or off) what a module offers beside the levels, as the guide does (D169): finding people in pictures.
    The models it needs are named (kept models download NAME fetches each)."""
    from kept import guide

    try:
        missing = guide.choose_offer(r.db, a["name"], not a.get("off"))
    except ValueError:
        offered = ", ".join(o["name"] for o in guide.state_json(r.db)["offers"]) or "nothing"
        raise Refused(f"nothing offered as {a['name']!r}: {offered}") from None
    return {"offer": a["name"], "on": not a.get("off"), "download": missing}


def setup_install(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """The guide's install step (D128): kept copied into a program folder, with its shortcuts."""
    from kept import guide

    try:
        moved = guide.do_install(
            r.db, a["folder"], bool(a.get("start_menu")), bool(a.get("desktop")), bool(a.get("startup"))
        )
    except ValueError as e:
        raise Refused(str(e)) from None
    return {"installed": str(moved) if moved is not None else "", "here": moved is None}


def setup_startup(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """kept started when you sign in to Windows, or no longer (D209): the Startup folder's shortcut."""
    from kept.core import install

    if a.get("on") and a.get("off"):
        raise Refused("--on or --off, not both")
    if not a.get("on") and not a.get("off"):
        return {"startup": install.startup_state()["on"], "changed": False}
    try:
        return {"startup": install.set_startup(bool(a.get("on"))), "changed": True}
    except install.InstallError as e:
        raise Refused(str(e)) from None


def setup_hello(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    """The guide's Windows Hello step: use kept's key found on this PC, recreate it, create one, or a passphrase."""
    from kept import guide

    try:
        guide.choose_hello(r.db, a["choice"])
    except ValueError as e:
        raise Refused(str(e)) from None
    return {"hello": a["choice"]}


def setup_done(r: "archive_view.Reader", a: dict[str, Any]) -> dict[str, Any]:
    from kept import guide

    guide.finish(r.db)
    return {"done": True}


def _setup_text(answer: dict[str, Any]) -> str:
    if "installed" in answer:
        return (
            "kept runs from that folder already."
            if answer["here"]
            else f"Installed in {answer['installed']}: start kept from there (kept.exe, or the Start menu's kept)."
        )
    if "startup" in answer:
        return (
            "kept starts when you sign in to Windows (in the tray, no browser tab)."
            if answer["startup"]
            else "kept does not start when you sign in to Windows"
            + ("." if answer["changed"] else " (--on to start it).")
        )
    if "hello" in answer:
        return f"Windows Hello: {answer['hello']} (the lock made next follows it)."
    if "offer" in answer:
        fetch = "; ".join(f"kept models download {m}" for m in answer["download"])
        return f"{answer['offer']}: {'on' if answer['on'] else 'off'}" + (
            f"\nmodels to fetch: {fetch}" if fetch else ""
        )
    if "download" in answer:
        fetch = "; ".join(f"kept models download {m}" for m in answer["download"])
        return f"level: {answer['level']}" + (f"\nmodels to fetch: {fetch}" if fetch else " (nothing to download)")
    if answer.get("done") is True and "lock" not in answer:
        return "the setup guide is finished: it is not offered again"
    t, lock = answer["telegram"], answer["lock"]
    return "\n".join(
        [
            f"lock (secret store): {'open' if lock['open'] else 'set up, locked' if lock['exists'] else 'not set up'}",
            f"Telegram: {'logged in' if t['signed_in'] else 'API keys stored' if t['keys'] else 'not connected'}",
            f"photos and videos: {answer['level'] or 'chosen by hand'}"
            + ("" if answer["models_ready"] else " (its models are not all downloaded)"),
            *(
                f"{o['title'].lower()}: {'on' if o['on'] else 'off'} (kept setup offer {o['name']}"
                f"{' --off' if o['on'] else ''})"
                for o in answer.get("offers", [])
            ),
            f"archived: {answer['messages']:,} messages",
            f"guide: {'finished' if answer['done'] else 'not finished (kept setup done)'}",
        ]
    )


# ---------------------------------------------------------------- the declarations

NAME = Opt("name", "text", "the setting, section.field (kept settings list)", required=True)
COMMANDS.update(
    {
        ("settings", "list"): Command(
            "every setting: its value, its default, where the value comes from",
            (Opt("section", "text", "only one section (links, ocr, sync...)"),),
            settings_list,
            _settings_text,
            rows="settings",
        ),
        ("settings", "get"): Command(
            "one setting: its value, default, what it does, the values it takes", (NAME,), settings_get, _settings_text
        ),
        ("settings", "set"): Command(
            'change a setting as the settings page does (checked the same way): VALUE is JSON (true, 5, ["a", "b"]) '
            "or text; a list may be words split by commas",
            (NAME, Opt("value", "text", "the new value", required=True)),
            _change(False),
            _settings_text,
            writes=True,
        ),
        ("settings", "reset"): Command(
            "put a setting back to the files' value or the default", (NAME,), _change(True), _settings_text, writes=True
        ),
        ("chats", "settings"): Command(
            "each archived chat's own settings (in all chats, sync mode, files, text in pictures, transcripts), or one "
            "chat's (Settings → Chats, the ⚙ in a chat's header)",
            (Opt("chat", "int", "only this chat"),),
            chats_settings,
            _chat_settings_text,
            rows="chats",
        ),
        ("chats", "set"): Command(
            "change one of a chat's own settings: in_all on|off, sync_mode incremental|full, files all|small|none, "
            "files_max_mb N, ocr on|off, transcripts on|off",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("name", "text", "the setting", required=True),
                Opt("value", "text", "its new value", required=True),
            ),
            chats_set,
            _chat_settings_text,
            writes=True,
            tells="kept/chat/changed",
        ),
        ("background", "show"): Command(
            "the background work's level in force, and what each level does",
            (),
            background(None),
            _background_text,
            rows="levels",
        ),
        ("background", "off"): Command(
            "pause every job: running ones stop, saving their work, and wait in the queue",
            (),
            background("off"),
            _background_text,
            rows="levels",
            writes=True,
        ),
        ("background", "low"): Command(
            "low power: reading Telegram and downloading go on; reading pictures, transcribing "
            "and the search index wait",
            (),
            background("low"),
            _background_text,
            rows="levels",
            writes=True,
        ),
        ("background", "full"): Command(
            "full power: everything runs", (), background("full"), _background_text, rows="levels", writes=True
        ),
        ("chats", "home"): Command(
            "the main page's lists in your order: the ★ chats, then Hidden chats",
            (),
            chats_home,
            _home_text,
            rows="chats",
        ),
        ("chats", "star"): Command(
            "★ a chat: it goes to the bottom of the main page's ★ list (as ★ in All chats)",
            (Opt("chat", "int", "the chat's id", required=True),),
            chats_star(True),
            _home_text,
            rows="chats",
            writes=True,
            tells="kept/chat/changed",
        ),
        ("chats", "unstar"): Command(
            "take a chat's ★ away: to the top of Hidden chats, or off the main page when it is not archived yet",
            (Opt("chat", "int", "the chat's id", required=True),),
            chats_star(False),
            _home_text,
            rows="chats",
            writes=True,
            tells="kept/chat/changed",
        ),
        ("chats", "remove"): Command(
            "remove a chat from kept: hidden everywhere, nothing synced or worked on, its jobs stopped; nothing is "
            "deleted (kept chats keep brings it back)",
            (Opt("chat", "int", "the chat's id", required=True),),
            chats_remove,
            _home_text,
            rows="chats",
            writes=True,
        ),
        ("chats", "delete"): Command(
            "delete the data of a chat removed from kept: its messages, tags, search entries and the files no other "
            "chat holds (to the Recycle Bin), the archive copied first; --plan says what it would delete",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("plan", "flag", "only say what would be deleted"),
            ),
            chats_delete,
            _delete_text,
            writes=True,
            tells="kept/chat/changed",
        ),
        ("chats", "keep"): Command(
            "bring a chat removed from kept back: shown and worked on again",
            (Opt("chat", "int", "the chat's id", required=True),),
            chats_keep,
            _home_text,
            rows="chats",
            writes=True,
            tells="kept/chat/changed",
        ),
        ("chats", "move"): Command(
            "a chat to a place on the main page, as dragging it: within its list, or into the other with --hidden or "
            "--starred",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("to", "int", "its place in the list, 1 the top (the top when not said)"),
                Opt("hidden", "flag", "into Hidden chats (its ★ goes)"),
                Opt("starred", "flag", "into the ★ list (it gets its ★ back)"),
            ),
            chats_move,
            _home_text,
            rows="chats",
            writes=True,
            tells="kept/chat/changed",
        ),
        ("messages", "join"): Command(
            "join messages into the block of another (they then show as one card), before or after it",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("messages", "text", "the messages to move, ids split by commas", required=True),
                Opt("to", "int", "the message whose block they join", required=True),
                Opt("place", "text", "before or after it (after when not said)"),
            ),
            _block_change("join"),
            _block_text,
        ),
        ("messages", "detach"): Command(
            "take messages out of their block or group",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("messages", "text", "ids split by commas", required=True),
            ),
            _block_change("detach"),
            _block_text,
        ),
        ("messages", "break"): Command(
            "break apart the group a message is in: an automatic group shows its messages one by one, a set of copies "
            "of the same post shows every copy on its own (the scissors on the group)",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("messages", "text", "a message of the group", required=True),
            ),
            _block_change("break"),
            _block_text,
        ),
        ("messages", "rejoin"): Command(
            "let messages split off a group or a set of copies join it again (the page's way back)",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("messages", "text", "ids split by commas", required=True),
                Opt("group", "flag", "everything split off together with them, the whole broken group"),
            ),
            _block_change("rejoin"),
            _block_text,
        ),
        ("messages", "collapse"): Command(
            "fold messages to one line on the chat page",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("messages", "text", "ids split by commas", required=True),
            ),
            _block_change("collapse", value=True),
            _block_text,
        ),
        ("messages", "expand"): Command(
            "unfold messages collapsed to one line",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("messages", "text", "ids split by commas", required=True),
            ),
            _block_change("collapse", value=False),
            _block_text,
        ),
        ("messages", "hide"): Command(
            "hide messages inside their group (the group says how many it hides)",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("messages", "text", "ids split by commas", required=True),
            ),
            _block_change("hide", value=True),
            _block_text,
        ),
        ("messages", "unhide"): Command(
            "show messages hidden inside their group again",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("messages", "text", "ids split by commas", required=True),
            ),
            _block_change("hide", value=False),
            _block_text,
        ),
        ("messages", "undo"): Command(
            "undo the last block change in a chat (made here, in the viewer or by an assistant)",
            (Opt("chat", "int", "the chat's id", required=True),),
            _block_change("undo"),
            _block_text,
        ),
        ("data", "show"): Command(
            "where the data is, each part's size (back up, made again, downloaded), a move waiting",
            (),
            data_show,
            _data_text,
            rows="parts",
        ),
        ("data", "move"): Command(
            "move the data to another folder: it happens when kept starts next",
            (Opt("to", "text", "the new folder, a full path (D:\\kept)", required=True),),
            data_move,
            _data_text,
        ),
        ("data", "empty"): Command(
            "empty a cache kept made to save time (kept data show lists them): made again as it is needed",
            (Opt("cache", "text", "which: its key, as kept data show lists it", required=True),),
            data_empty,
            _data_text,
            writes=True,
        ),
        ("data", "cancel-move"): Command(
            "stay where the data is: forget a move waiting for the next start", (), data_cancel_move, _data_text
        ),
        ("setup", "show"): Command(
            "the setup guide's state: the lock, Telegram, photos and videos, whether it is finished",
            (),
            setup_show,
            _setup_text,
        ),
        ("setup", "level"): Command(
            "what kept does with photos and videos: light (nothing to download), recommended, "
            "best; as the guide chooses it",
            (Opt("level", "text", "light, recommended or best", required=True),),
            setup_level,
            _setup_text,
            writes=True,
        ),
        ("setup", "offer"): Command(
            "turn on what a module offers beside the levels, as the guide does: people (finding "
            "faces in pictures, off until asked: faces are biometric data)",
            (Opt("name", "text", "what is offered: people", required=True), Opt("off", "flag", "turn it off instead")),
            setup_offer,
            _setup_text,
            writes=True,
        ),
        ("setup", "install"): Command(
            "the guide's install step: kept copied into a program folder (it then runs from there), with its shortcuts",
            (
                Opt("folder", "text", "the program folder, a full path", required=True),
                Opt("start_menu", "flag", "a Start menu shortcut"),
                Opt("desktop", "flag", "a desktop shortcut"),
                Opt("startup", "flag", "start kept when you sign in to Windows"),
            ),
            setup_install,
            _setup_text,
            writes=True,
        ),
        ("setup", "startup"): Command(
            "start kept when you sign in to Windows (in the tray, no browser tab), or no longer; with neither, says "
            "which",
            (Opt("on", "flag", "start it at sign-in"), Opt("off", "flag", "no longer")),
            setup_startup,
            _setup_text,
            writes=True,
        ),
        ("setup", "hello"): Command(
            "the guide's Windows Hello step: use (kept's key found on this PC), recreate (a new key: a store the old "
            "one made opens with its recovery key only), create, or passphrase",
            (Opt("choice", "text", "use, recreate, create or passphrase", required=True),),
            setup_hello,
            _setup_text,
            writes=True,
        ),
        ("setup", "done"): Command(
            "the guide is finished: the home page stops offering it", (), setup_done, _setup_text, writes=True
        ),
        ("status", ""): Command(
            "the archive's numbers, all and by chat: messages, files, sizes, what is pending or failed, "
            "links to retry, what is syncing (the Status page)",
            (),
            status,
            _status_text,
            rows="chats",
        ),
        ("errors", "list"): Command(
            "what failed and is retried by the next sync (downloads, link captures), the log's "
            "recent warnings; --all also what has recovered (the Errors page)",
            (Opt("all", "flag", "also the errors that have since recovered"),),
            errors_list,
            _errors_text,
            rows="failed",
        ),
        ("errors", "retry"): Command(
            "try the downloads skipped after 3 tries again: pending, their tries from zero; the next sync of their "
            "chats fetches them (the Errors page's Try again)",
            (Opt("chat", "int", "only this chat's"),),
            errors_retry,
            _retry_text,
            writes=True,
        ),
        ("health", ""): Command(
            "this PC's checks, as the settings page shows them: each module's (its programs, its models, the "
            "graphics card), Telegram's connection, the settings files",
            (),
            health,
            _health_text,
            rows="checks",
        ),
        ("models", "test"): Command(
            "an engine's Test, as on the settings page: a picture reader reads three of your pictures, a "
            "transcript source is checked",
            (Opt("name", "text", "the engine's key (an unknown one lists them all)", required=True),),
            models_test,
            _test_text,
            rows="samples",
        ),
        ("links", "list"): Command(
            "the links of a message: each clean, the mirrors that apply, what was asked and got",
            (
                Opt("chat", "int", "the chat's id", required=True),
                Opt("message", "int", "the message's id", required=True),
            ),
            links_list,
            _links_text,
            rows="links",
        ),
        ("links", "expand"): Command(
            "what a link becomes: the clean link and each mirror's address (nothing is asked)",
            (Opt("url", "text", "the link", required=True),),
            links_expand,
            _links_text,
            rows="mirrors",
        ),
        ("links", "mirrors"): Command(
            "the known mirrors and your own: what each gives, whether it works, which are in use",
            (),
            links_mirrors,
            _links_text,
            rows="mirrors",
        ),
        ("links", "test"): Command(
            "a mirror's Test: Telegram is asked for its preview of three of your links (or of --url), through your session",
            (
                Opt("mirror", "text", "the mirror's name (kept links mirrors)", required=True),
                Opt("url", "text", "a link to try instead of three from the archive"),
            ),
            links_test,
            _test_text,
            rows="samples",
        ),
    }
)
