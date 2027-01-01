"""Telegram's commands, `kept telegram ...` (D092): login, logout, keys, proxy-secret, whoami, chats, sync,
capture-links, verify-files, import (D233). Published by its manifest (`commands`, D101 step 5); cli/tree.py draws them with the
core's own groups."""

import sqlite3
import sys

from kept.core import config
from kept.core import shapes as options
from kept.core.shapes import Action
from kept.keys import vault
from kept.sources.telegram import session
from kept.sources.telegram.tdjson import TdClient


def login(argv: list[str]) -> int:
    if "--reset" in argv:
        print(
            f"This deletes the login ({config.TDLIB_DIR}) and its key in the secret store; the API keys and "
            f"the archive stay."
        )
        if input("Type 'reset' to continue: ").strip() != "reset":
            print("cancelled")
            return 1
        from kept.core import limits

        try:
            session.log_out("kept telegram login --reset")
        except limits.Busy as e:
            print(f"Not reset: {e}: wait for it, or stop it")
            return 1
    td = session.open_session(interactive=True)
    me = td.request({"@type": "getMe"})
    print(f"Logged in as {me.get('first_name', '')} {me.get('last_name', '')}".rstrip() + ".")
    session.close(td)
    return 0


def logout(argv: list[str]) -> int:
    print(
        f"This deletes the login on this PC ({config.TDLIB_DIR}) and its key in the secret store; the API keys and "
        f"the archive stay. `kept telegram login` logs in again."
    )
    if input("Type 'logout' to continue: ").strip() != "logout":
        print("cancelled")
        return 1
    from kept.core import limits

    try:
        session.log_out("kept telegram logout")
    except limits.Busy as e:
        print(f"Not logged out: {e}: wait for it, or stop it")
        return 1
    print("Logged out on this PC.")
    return 0


def keys(argv: list[str]) -> int:
    """Telegram's API keys, entered again into the secret store."""
    store = vault.store("keys")
    vault.open_store(store, session.ask_passphrase())
    current = vault.telegram_secrets(store).api_id if vault.has_telegram_keys(store) else None
    keys = session.ask_api_keys(current_id=current)
    if keys is None:
        print("cancelled")
        return 1
    vault.put_telegram_keys(store, *keys)
    print("API keys stored in the secret store.")
    return 0


def proxy_secret(argv: list[str]) -> int:
    """The Telegram proxy's password or MTProto secret, into the secret store (proxy/telegram)."""
    import getpass

    from kept.core import proxy, settings

    store = vault.store("proxy-secret")
    vault.open_store(store, session.ask_passphrase())
    print(f"Proxy for Telegram: {proxy.describe(settings.load().proxy)}")
    value = getpass.getpass("Proxy password or MTProto secret (hidden; empty removes the stored one): ").strip()
    if value:
        store.put(vault.TELEGRAM_PROXY, value, "proxy", "telegram")
    else:
        store.remove(vault.TELEGRAM_PROXY)
    print("Stored in the secret store." if value else "Removed from the secret store.")
    return 0


def whoami(argv: list[str]) -> int:
    td = session.open_session(interactive=False)
    me = td.request({"@type": "getMe"})
    print(f"{me.get('first_name', '')} {me.get('last_name', '')}".strip())
    session.close(td)
    return 0


def chats(argv: list[str]) -> int:
    from kept.sources.telegram import chats

    refresh = "--refresh" in argv
    text = " ".join(a for a in argv if a != "--refresh").lower()
    cached = None if refresh else chats.load_cache()
    if cached:
        rows, fetched_at = cached
        print(f"(cached {fetched_at} UTC; --refresh to update from Telegram)")
    else:
        td = session.open_session(interactive=False)
        try:
            rows = chats.list_chats(td)
        finally:
            session.close(td)
        chats.save_cache(rows)
    rows = [c for c in rows if not text or text in c.title.lower() or any(text in name.lower() for name in c.lists)]
    print(f"{'id':>16}  {'kind':<10}  {'lists / folders':<28}  title")
    for c in rows:
        print(f"{c.id:>16}  {c.kind:<10}  {', '.join(c.lists)[:28]:<28}  {c.title}")
    print(f"{len(rows)} chats")
    return 0


def pick_targets(td: TdClient, db: sqlite3.Connection, specs: list[str], loaded: bool) -> dict[int, str]:
    """chat id -> title for --chat specs and --loaded, every one resolved before any work starts (a typo fails
    fast)."""
    from kept.sources.telegram import chats
    from kept.store.chat_settings import loaded_chats

    targets: dict[int, str] = {}
    cached = (chats.load_cache() or ([], ""))[0]
    for spec in specs:
        chat_id = chats.resolve(td, spec)
        targets[chat_id] = next((c.title for c in cached if c.id == chat_id), str(chat_id))
    if loaded:  # every chat already archived, titles from the archive's own chat rows
        titles = {r[0]: r[1] for r in db.execute("SELECT chat_id, title FROM chats")}
        for chat_id in loaded_chats(db):
            targets.setdefault(chat_id, titles.get(chat_id, str(chat_id)))
        print(f"Refreshing {len(targets)} chat{'s' if len(targets) != 1 else ''}: " + ", ".join(targets.values()))
    return targets


def sync(argv: list[str]) -> int:
    from kept.core import dates, settings
    from kept.core.throttle import Throttle
    from kept.sources.telegram import sync
    from kept.sources.telegram.tdjson import TdError
    from kept.store import archive

    specs = options.options(argv, "--chat")
    loaded = "--loaded" in argv
    if not specs and not loaded:
        print(
            "usage: sync --chat <saved | id | @username | part of a title> [--chat ...] | --loaded "
            "[--full] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--skip N] [--limit N] [--no-media] [--no-links]"
        )
        return 2
    since, until = dates.day_start(options.option(argv, "--from")), dates.day_end(options.option(argv, "--to"))
    if since is not None and until is not None and since > until:
        print("--from is after --to")
        return 2
    skip, limit = options.int_option(argv, "--skip") or 0, options.int_option(argv, "--limit")
    rules = settings.load()
    td = session.open_session(interactive=False)
    db = archive.connect()
    failed = False
    # Telegram's session is held while Telegram is asked, not while the pictures are read (D150): a chat's offline
    # steps go on beside the next chat's turn only until it starts (stopped after their batch, run again after), and
    # the last chat's go on once the session is closed, when the queue starts the next sync.
    going, later = None, []
    try:
        targets = pick_targets(td, db, specs, loaded)
        throttle = Throttle(rules.throttle)  # one budget and pace for the whole run
        for chat_id, title in targets.items():
            if going is not None:
                going.stop()
                later.append(going)
                going = None
            handed: list = []
            try:
                result = sync.sync_chat(
                    td,
                    db,
                    chat_id,
                    title,
                    since,
                    until,
                    rules,
                    throttle,
                    with_media="--no-media" not in argv,
                    skip=skip,
                    limit=limit,
                    with_links="--no-links" not in argv,
                    full="--full" in argv,
                    leftover=handed,
                )
                going = handed[0] if handed else None
            except sync.TimedChat as e:  # Telegram deletes its messages after a while: skipped, not a failure
                print(f"{title}: skipped: {e}")
                continue
            except TdError as e:  # one chat failing does not stop the others
                print(f"{title}: failed: {e}")
                failed = True
                continue
            failed = failed or result.files_failed > 0
            if result.space_short:
                print(f"Downloads wait: {result.space_short}.")
            print(
                f"{title}: {result.messages} messages ({result.new_versions} new versions, {result.unchanged} "
                f"unchanged), {result.files_stored} files stored, {result.files_reused} reused from the archive, "
                f"{result.files_failed} failed, {result.files_gone} gone from Telegram, "
                f"{result.files_replaced} replaced by new copies, {result.protected_skipped} protected skipped, "
                f"{result.self_destructing} self-destructing kept as placeholders."
            )
    finally:
        db.close()
        session.close(td)  # Telegram's part is done: its turn ends here, not after the offline steps
    if going is not None or later:
        print("Telegram's part done; the offline steps go on without it.", flush=True)
    if going is not None:
        going.finish()
    for stopped in later:
        stopped.again()
    return 1 if failed else 0


def asked_files(argv: list[str]) -> dict[int, dict[int, set[str]]]:
    """`--file chat:message:unique id`, each: chat -> message -> the unique ids asked for. ValueError for a malformed
    one."""
    found: dict[int, dict[int, set[str]]] = {}
    for word in options.options(argv, "--file"):
        if not options.FILE_WORD.fullmatch(word):
            raise ValueError(f"{word!r} is not chat:message:file")
        chat, message, unique_id = word.split(":", 2)
        found.setdefault(int(chat), {}).setdefault(int(message), set()).add(unique_id)
    return found


def download(argv: list[str]) -> int:
    """`kept telegram download --file chat:message:file [--file ...]`: those files now (download on demand, asked on
    a card), whatever the chat's Files setting holds back; each message's card fills as its files are kept."""
    from kept.core import events, settings, units
    from kept.core.throttle import Throttle
    from kept.sources.telegram import sync
    from kept.store import archive

    try:
        asked = asked_files(argv)
    except ValueError as e:
        print(f"download: {e}")
        return 2
    if not asked:
        print("usage: download --file chat:message:file [--file ...]")
        return 2
    rules = settings.load()
    db = archive.connect()
    td = None
    stored = failed = 0
    try:
        td = session.open_session(interactive=False)
        throttle = Throttle(rules.throttle)
        for chat_id, messages in asked.items():
            title = (db.execute("SELECT title FROM chats WHERE chat_id = ?", (chat_id,)).fetchone() or [str(chat_id)])[
                0
            ]
            wanted = set().union(*messages.values())
            result = sync.SyncResult()
            sync.download_pending(td, db, chat_id, title, throttle, rules, result, asked=wanted)
            db.commit()
            stored += result.files_stored + result.files_reused
            failed += result.files_failed
            if result.space_short:
                print(f"Downloads wait: {result.space_short}.")
            for message_id in messages:  # each card asked from fills now (D262)
                events.post("kept/files/stored", chat=chat_id, message=message_id)
    finally:
        db.close()
        if td is not None:
            session.close(td)
    total = sum(len(ids) for messages in asked.values() for ids in messages.values())
    print(f"{units.count(stored, 'file')} of {total} kept, {failed} failed.")
    return 1 if failed else 0


def links(argv: list[str]) -> int:
    from kept.core import settings
    from kept.core.throttle import Throttle
    from kept.sources.telegram import sync
    from kept.store import archive

    specs, loaded = options.options(argv, "--chat"), "--loaded" in argv
    if not specs and not loaded:
        print("usage: links --chat <saved | id | @username | part of a title> [--chat ...] | --loaded [--no-media]")
        return 2
    rules = settings.load()
    td = session.open_session(interactive=False)
    db = archive.connect()
    try:
        targets = pick_targets(td, db, specs, loaded)
        throttle = Throttle(rules.throttle)
        from kept.sources.telegram import links as found_links

        asked = found_links.Asked(db, rules)  # read once for every chat (1.6 s on a big archive)
        for chat_id, title in targets.items():
            result = sync.capture_links(
                td, db, chat_id, title, rules, throttle, with_media="--no-media" not in argv, asked=asked
            )
            print(
                f"{title}: {result.files_stored} files stored, {result.files_reused} reused, "
                f"{result.files_failed} failed, {result.files_gone} gone from Telegram, "
                f"{result.files_replaced} replaced by new copies."
            )
    finally:
        db.close()
        session.close(td)
    return 0


def article_again(argv: list[str]) -> int:
    """`kept telegram article-again --capture N`: an archived Instant View (/iv/N) asked for again (Q133)."""
    from kept.core import settings
    from kept.core.throttle import Throttle
    from kept.sources.telegram import links
    from kept.store import archive

    number = argv[argv.index("--capture") + 1] if "--capture" in argv[:-1] else ""
    if not number.isdigit():
        print("usage: article-again --capture N (the number of an archived Instant View: its page is /iv/N)")
        return 2
    td = session.open_session(interactive=False)
    db = archive.connect()
    try:
        found = links.look_again(td, Throttle(settings.load().throttle), db, int(number))
        print(f"Instant View {number}: {found['said']}.")
    except ValueError as e:
        print(f"Not looked at: {e}")
        return 1
    finally:
        db.close()
        session.close(td)
    return 0


def pictures(argv: list[str]) -> int:
    """`kept telegram pictures`: every stored picture of a chat or a person downloaded again, the wrong ones replaced
    (Q171, D159). Stopped, the next run goes on where it left."""
    from kept.core import settings, units
    from kept.core.throttle import Throttle
    from kept.sources.telegram import pictures
    from kept.store import archive

    rules = settings.load()
    td = session.open_session(interactive=False)
    db = archive.connect()
    try:
        found = pictures.check(td, db, Throttle(rules.throttle), rules)
    finally:
        db.close()
        session.close(td)
    print(
        f"Pictures: {units.count(found['checked'])} checked, {units.count(found['replaced'])} replaced (they were "
        f"another file's), {units.count(found['unreachable'])} out of reach (left as they were)."
    )
    return 0


def import_export(argv: list[str]) -> int:
    """`kept telegram import EXPORT [--chat ID] [--dry-run]`: a Telegram Desktop export's messages the archive lacks
    (D233); the dry run says what it would add."""
    import json
    from pathlib import Path

    from kept.core import units
    from kept.sources.telegram import export_import, exports
    from kept.store import archive

    words = [w for i, w in enumerate(argv) if not w.startswith("--") and (i == 0 or argv[i - 1] != "--chat")]
    chat = options.option(argv, "--chat")
    if len(words) != 1 or (chat is not None and not chat.lstrip("-").isdigit()):
        print("kept telegram import EXPORT [--chat ID] [--dry-run]: a folder or .zip from Telegram Desktop's Export "
              "chat history", file=sys.stderr)  # fmt: skip
        return 2
    path, target = Path(words[0]), int(chat) if chat else None
    try:
        if "--dry-run" in argv:
            db = archive.connect_readonly()
            try:
                with exports.Export(path) as export:
                    print(json.dumps(export_import.look(db, export, target), ensure_ascii=False, indent=1))
            finally:
                db.close()
            return 0
        counts = export_import.run(path, target)
    except (exports.NotAnExport, export_import.NoChat) as e:
        print(f"Not imported: {e}", file=sys.stderr)
        return 1
    shown = {k: units.size(n) if k.startswith("bytes") else units.count(n) for k, n in counts.items()}
    print(", ".join(f"{what} {n}" for what, n in shown.items()) or "nothing in the export")
    return 0


def relink(argv: list[str]) -> int:
    """`kept telegram relink [--apply | --undo]`: the links in the user's editable messages without their trackers,
    X posts on fixupx.com (D229). Without an option a dry run: the plan, from the archive alone."""
    from kept.core import settings, units
    from kept.core.shapes import int_option
    from kept.core.throttle import Throttle
    from kept.sources.telegram import relink as relinking
    from kept.store import archive

    apply_it, undo = "--apply" in argv, "--undo" in argv
    if apply_it and undo:
        print("relink: --apply or --undo, not both")
        return 2
    try:
        limit = int_option(argv, "--limit")  # at most this many edits in this run: a test on a few (the user)
    except ValueError as e:
        print(f"relink: {e}")
        return 2
    db = archive.connect()
    try:
        if not apply_it and not undo:
            for line in relinking.summary(db, relinking.plan(db)):
                print(line)
            # the user ran "At most 10" without Apply, and nothing said it edited nothing (2026-12-27)
            if limit is not None:
                print(f"At most {limit}: only with Apply the plan or Undo. This run was a dry run: nothing edited.")
            return 0
        try:
            changes = [] if undo else relinking.load_plan()
        except FileNotFoundError as e:
            print(f"relink: {e}")
            return 1
        rules = settings.load()
        td = session.open_session(interactive=False)
        try:
            counts = relinking.apply(td, db, Throttle(rules.throttle), changes, undo=undo, limit=limit)
        finally:
            session.close(td)
    finally:
        db.close()
    done = units.count(counts["undone" if undo else "edited"], "message")
    print(
        f"Relink: {done} {'put back' if undo else 'edited (tag:relinked finds them)'}, "
        f"{units.count(counts['skipped'], 'message')} skipped (changed, no longer editable, or deleted in Telegram: "
        f"{units.count(counts['deleted'], 'message')}, now is:deleted), "
        f"{units.count(counts['failed'], 'message')} refused by Telegram (kept.log says why)."
    )
    return 0


def copies(argv: list[str]) -> int:
    """`kept telegram copies [--set NAME] [--apply] [--limit N]`: the copies of the primary chats' messages removed
    from the chats to clean (D258). Without --apply a dry run: the plan, from the archive alone."""
    from kept.core import settings, units
    from kept.core.shapes import int_option
    from kept.core.throttle import Throttle
    from kept.sources.telegram import copies as copying
    from kept.store import archive

    apply_it = "--apply" in argv
    try:
        limit = int_option(argv, "--limit")
    except ValueError as e:
        print(f"copies: {e}")
        return 2
    names = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "--set"] or None
    rules = settings.load()
    wanted = rules.copies
    unknown = [n for n in names or () if n not in {s.name for s in wanted.sets}]
    if unknown:
        print(f"copies: no set called {', '.join(unknown)} (Settings, Copies in Telegram)")
        return 2
    db = archive.connect()
    try:
        if not apply_it:
            found = copying.plan(db, wanted, names)
            for line in copying.summary(db, wanted, found, names):
                print(line)
            if limit is not None:
                print(f"At most {limit}: only with Apply. This run was a dry run: nothing removed.")
            return 0
        try:
            planned = copying.load_plan()
        except FileNotFoundError as e:
            print(f"copies: {e}")
            return 1
        if names is not None:
            planned = [c for c in planned if c.set_name in names]
        td = session.open_session(interactive=False)
        try:
            counts = copying.apply(td, db, Throttle(rules.throttle), planned, wanted, limit=limit)
        finally:
            session.close(td)
    finally:
        db.close()
    print(
        f"Copies: {units.count(counts['removed'], 'message')} removed from Telegram (is:deleted finds them in kept), "
        f"{units.count(counts['skipped'], 'message')} skipped (no longer there, not yours to delete, or their copy "
        f"gone; deleted in Telegram already: {units.count(counts['deleted'], 'message')}), "
        f"{units.count(counts['failed'], 'message')} refused by Telegram (kept.log says why)."
    )
    return 0


def verify(argv: list[str]) -> int:
    from kept.store import archive, verify

    deep, fix = "--deep" in argv, "--repair" in argv
    db = archive.connect()
    try:
        total = db.execute("SELECT count(*) FROM message_files WHERE status = 'stored'").fetchone()[0]
        found = verify.check(db, deep, elsewhere=True)  # the other disk's files too (D256)
        print(verify.report(found, total, deep))
        problems = sum(len(rows) for rows in found.values())
        if fix and problems:
            queued = verify.repair(db, found)
            db.commit()
            print(f"Queued {queued} file{'s' if queued != 1 else ''} for a fresh download: the next sync gets them.")
        elif problems:
            print("Run with --repair to download them again.")
    finally:
        db.close()
    return 0


CHATS = "--chat <saved|id|@name|title> [--chat ...] | --loaded"
GROUPS = {  # `kept telegram ...`, drawn by cli/tree.py with the core's groups
    "telegram": (
        "what talks to Telegram: the login, the chat list, syncs, link captures",
        {
            "login": Action(
                "[--reset]",
                "log in: a window asks for the API keys, then the phone, the code and the "
                "two-step password here; --reset forgets the login first (TDLib's database and its key; the API keys stay)",
                login,
            ),
            "logout": Action("", "forget the login on this PC (the API keys and the archive stay)", logout),
            "keys": Action("", "replace the stored API keys (a window; one fingerprint)", keys),
            "whoami": Action("", "open the session and print the account's name", whoami),
            "proxy-secret": Action(
                "",
                "store the proxy's password or MTProto secret (empty removes it); the proxy is "
                "set on the settings page",
                proxy_secret,
            ),
            "chats": Action(
                "[TEXT] [--refresh]",
                "your chats in Telegram (id, kind, lists and folders, title), from "
                "the local cache; TEXT filters by title or folder; --refresh asks Telegram again",
                chats,
            ),
            "sync": Action(
                f"{CHATS} [--full] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--skip N] [--limit N] "
                f"[--no-media] [--no-links]",
                "archive chats: messages and their versions, link previews, files; then text in pictures, "
                "transcripts, the search index. Incremental: the new messages and the last days again "
                "(Settings, Sync); --full reads every message again. Safe to interrupt and run again",
                sync,
            ),
            "download": Action(
                "--file CHAT:MESSAGE:FILE [--file ...]",
                "download these files of messages now, whatever the chat's Files setting holds back (a card's "
                "Download; FILE is Telegram's unique id of the file)",
                download,
            ),
            "capture-links": Action(
                f"{CHATS} [--no-media]",
                "ask Telegram about the links of archived messages not "
                "captured yet (previews, Instant View, mirrors, linked posts), without reading the "
                "history again",
                links,
            ),
            "article-again": Action(
                "--capture N",
                "ask Telegram for an archived Instant View again (/iv/N): an edited "
                "article is kept as a new version beside the old one; unchanged, nothing is kept",
                article_again,
            ),
            "pictures": Action(
                "",
                "download the pictures of chats and people again and replace the wrong ones (a "
                "picture kept before 2026-12-20 could be another file's); stopped, the next run goes on",
                pictures,
            ),
            "relink": Action(
                "[--apply | --undo] [--limit N]",
                "the links in your editable messages without share trackers, X posts on fixupx.com: without an "
                "option a dry run (the plan); --apply edits the planned messages in Telegram, --undo puts them back; "
                "--limit N: at most N of them in this run (a test), the rest on a later run",
                relink,
            ),
            "copies": Action(
                "[--set NAME] [--apply] [--limit N]",
                "the copies of a primary chat's messages in the chats to clean (Settings, Copies in Telegram): "
                "without --apply a dry run (the plan, and the copies in other chats as suggestions), only once every "
                "chat of the set is read whole; --apply removes the planned copies from Telegram, each checked first, "
                "kept in kept as is:deleted; --set NAME: that set alone (again for more); --limit N: at most N",
                copies,
            ),
            "import": Action(
                "EXPORT [--chat ID] [--dry-run]",
                "a Telegram Desktop export (Export chat history: a folder or .zip, JSON or HTML) into its chat: the "
                "messages the archive lacks, marked imported (is:imported) and, where a sync found them gone, deleted; "
                "never twice. --chat when the title names no archived chat; --dry-run says what it would add",
                import_export,
            ),
            "verify-files": Action(
                "[--deep] [--repair]",
                "check stored files against Telegram's sizes and their roles; "
                "--deep hashes every file again; --repair queues the suspicious ones for a fresh "
                "download",
                verify,
            ),
        },
    ),
}
